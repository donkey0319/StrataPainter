"""ImGui platform (GLFW input) and renderer (ModernGL) backend for the main window.

Replaces imgui_bundle's pure-Python GlfwRenderer, whose PyOpenGL renderer cost about
half a second of start-up import and a few milliseconds of wrapper overhead per
frame. Input handling matches that backend; drawing goes through the window's
ModernGL context. Texture ids in draw commands are raw GL names (`tex.glo`).

GL state contract: draws into the bound framebuffer, and on return leaves blending
and the scissor disabled, the same net state the rest of Strata expects between
passes (every pass sets the blend, depth and cull state it needs).
"""
from __future__ import annotations

import ctypes

import glfw
import moderngl
import numpy as np
from imgui_bundle import imgui

VERTEX_SHADER = """
#version 330
uniform mat4 ProjMtx;
in vec2 Position;
in vec2 UV;
in vec4 Color;
out vec2 Frag_UV;
out vec4 Frag_Color;
void main() {
    Frag_UV = UV;
    Frag_Color = Color;
    gl_Position = ProjMtx * vec4(Position.xy, 0, 1);
}
"""

FRAGMENT_SHADER = """
#version 330
uniform sampler2D Texture;
in vec2 Frag_UV;
in vec4 Frag_Color;
out vec4 Out_Color;
void main() {
    Out_Color = Frag_Color * texture(Texture, Frag_UV.st);
}
"""

# GLFW key name -> imgui.Key name (same table as imgui_bundle's glfw backend).
_KEYS = (
    "TAB:tab BACKSPACE:backspace ENTER:enter ESCAPE:escape INSERT:insert DELETE:delete SPACE:space "
    "MENU:menu F1:f1 F2:f2 F3:f3 F4:f4 F5:f5 F6:f6 F7:f7 F8:f8 F9:f9 F10:f10 F11:f11 F12:f12 "
    "LEFT:left_arrow RIGHT:right_arrow UP:up_arrow DOWN:down_arrow PAGE_UP:page_up PAGE_DOWN:page_down "
    "HOME:home END:end 0:_0 1:_1 2:_2 3:_3 4:_4 5:_5 6:_6 7:_7 8:_8 9:_9 "
    "KP_ENTER:keypad_enter KP_0:keypad0 KP_1:keypad1 KP_2:keypad2 KP_3:keypad3 KP_4:keypad4 "
    "KP_5:keypad5 KP_6:keypad6 KP_7:keypad7 KP_8:keypad8 KP_9:keypad9 KP_DECIMAL:keypad_decimal "
    "KP_DIVIDE:keypad_divide KP_MULTIPLY:keypad_multiply KP_SUBTRACT:keypad_subtract KP_ADD:keypad_add "
    "KP_EQUAL:keypad_equal A:a B:b C:c D:d E:e F:f G:g H:h I:i J:j K:k L:l M:m N:n O:o P:p Q:q R:r "
    "S:s T:t U:u V:v W:w X:x Y:y Z:z LEFT_CONTROL:left_ctrl RIGHT_CONTROL:right_ctrl "
    "LEFT_SHIFT:left_shift RIGHT_SHIFT:right_shift LEFT_ALT:left_alt RIGHT_ALT:right_alt "
    "LEFT_SUPER:left_super RIGHT_SUPER:right_super APOSTROPHE:apostrophe COMMA:comma MINUS:minus "
    "PERIOD:period SLASH:slash SEMICOLON:semicolon EQUAL:equal LEFT_BRACKET:left_bracket "
    "BACKSLASH:backslash RIGHT_BRACKET:right_bracket GRAVE_ACCENT:grave_accent CAPS_LOCK:caps_lock "
    "SCROLL_LOCK:scroll_lock NUM_LOCK:num_lock PRINT_SCREEN:print_screen PAUSE:pause"
)


def _key_map():
    keys = {}
    for pair in _KEYS.split():
        glfw_name, imgui_name = pair.split(":")
        code, key = getattr(glfw, "KEY_" + glfw_name, None), getattr(imgui.Key, imgui_name, None)
        if code is not None and key is not None:
            keys[code] = key
    return keys


class GlfwRenderer:
    """`process_inputs()`, `render(draw_data)` and `shutdown()` for one GLFW window."""

    def __init__(self, window, ctx: moderngl.Context, attach_callbacks: bool = True) -> None:
        if not imgui.get_current_context():
            raise RuntimeError("No valid ImGui context; call imgui.create_context() first.")
        self.window, self.ctx = window, ctx
        self.io = imgui.get_io()
        self.io.delta_time = 1.0 / 60.0
        self.key_map = _key_map()
        self._modifiers = {
            imgui.Key.left_ctrl: imgui.Key.mod_ctrl, imgui.Key.right_ctrl: imgui.Key.mod_ctrl,
            imgui.Key.left_shift: imgui.Key.mod_shift, imgui.Key.right_shift: imgui.Key.mod_shift,
            imgui.Key.left_alt: imgui.Key.mod_alt, imgui.Key.right_alt: imgui.Key.mod_alt,
            imgui.Key.left_super: imgui.Key.mod_super, imgui.Key.right_super: imgui.Key.mod_super,
        }
        self._gui_time = None
        if attach_callbacks:
            glfw.set_key_callback(window, self.keyboard_callback)
            glfw.set_cursor_pos_callback(window, self.mouse_callback)
            glfw.set_mouse_button_callback(window, self.mouse_button_callback)
            glfw.set_window_size_callback(window, self.resize_callback)
            glfw.set_char_callback(window, self.char_callback)
            glfw.set_scroll_callback(window, self.scroll_callback)
        self.io.display_size = imgui.ImVec2(*glfw.get_framebuffer_size(window))

        def get_clipboard_text(_ctx) -> str:
            text = glfw.get_clipboard_string(window)
            return text.decode() if text else ""

        def set_clipboard_text(_ctx, text: str) -> None:
            glfw.set_clipboard_string(window, text)

        platform = imgui.get_platform_io()
        platform.platform_get_clipboard_text_fn = get_clipboard_text
        platform.platform_set_clipboard_text_fn = set_clipboard_text

        self.program = ctx.program(vertex_shader=VERTEX_SHADER, fragment_shader=FRAGMENT_SHADER)
        self.program["Texture"].value = 0
        self._capacity = [1 << 16, 1 << 15]
        self.vbo = ctx.buffer(reserve=self._capacity[0], dynamic=True)
        self.ibo = ctx.buffer(reserve=self._capacity[1], dynamic=True)
        self.vao = ctx.vertex_array(self.program, [(self.vbo, "2f 2f 4f1", "Position", "UV", "Color")],
                                    index_buffer=self.ibo, index_element_size=imgui.INDEX_SIZE)
        self._textures = {}     # GL name -> ModernGL texture this backend owns (font atlas)
        self._external = {}     # GL name -> ModernGL wrapper used only to bind a caller's texture
        self.io.backend_flags |= imgui.BackendFlags_.renderer_has_textures
        size = int(ctx.info.get("GL_MAX_TEXTURE_SIZE", 4096))
        platform.renderer_texture_max_width = size
        platform.renderer_texture_max_height = size

    # -- input ---------------------------------------------------------------
    def keyboard_callback(self, window, glfw_key, scancode, action, mods) -> None:
        key = self.key_map.get(glfw_key)
        if key is None:
            return
        down = action != glfw.RELEASE
        self.io.add_key_event(key, down)
        modifier = self._modifiers.get(key)
        if modifier is not None:
            self.io.add_key_event(modifier, down)

    def char_callback(self, window, char) -> None:
        if 0 < char < 0x10000:
            self.io.add_input_character(char)

    def resize_callback(self, window, width, height) -> None:
        self.io.display_size = imgui.ImVec2(width, height)

    def mouse_callback(self, *args, **kwargs) -> None:
        if glfw.get_window_attrib(self.window, glfw.FOCUSED):
            x, y = glfw.get_cursor_pos(self.window)
            self.io.add_mouse_pos_event(x, y)
        else:
            self.io.add_mouse_pos_event(-1, -1)

    def mouse_button_callback(self, window, button, action, mods) -> None:
        self.io.add_mouse_button_event(button, action == glfw.PRESS)

    def scroll_callback(self, window, x_offset, y_offset) -> None:
        self.io.add_mouse_wheel_event(x_offset, y_offset)

    def process_inputs(self) -> None:
        io = self.io
        w, h = glfw.get_window_size(self.window)
        fw, fh = glfw.get_framebuffer_size(self.window)
        io.display_size = imgui.ImVec2(w, h)
        io.display_framebuffer_scale = imgui.ImVec2(fw / w if w else 1.0, fh / h if h else 1.0)
        now = glfw.get_time()
        io.delta_time = (now - self._gui_time) if self._gui_time else 1.0 / 60.0
        if io.delta_time <= 0.0:
            io.delta_time = 1.0 / 1000.0
        self._gui_time = now

    # -- textures (ImGuiBackendFlags_RendererHasTextures) ---------------------
    def _update_texture(self, tex) -> None:
        status = tex.status
        if status == imgui.ImTextureStatus.want_create:
            pixels = np.asarray(tex.get_pixels_array(), np.uint8)
            texture = self.ctx.texture((tex.width, tex.height), 4, pixels.tobytes())
            texture.filter = (moderngl.LINEAR, moderngl.LINEAR)
            texture.repeat_x = texture.repeat_y = False
            self._textures[texture.glo] = texture
            tex.set_tex_id(texture.glo)
            tex.status = imgui.ImTextureStatus.ok
        elif status == imgui.ImTextureStatus.want_updates:
            texture = self._textures.get(tex.tex_id)
            if texture is not None:
                pixels = np.asarray(tex.get_pixels_array(), np.uint8).reshape(tex.height, tex.width, 4)
                for r in tex.updates:
                    block = np.ascontiguousarray(pixels[r.y:r.y + r.h, r.x:r.x + r.w])
                    texture.write(block.tobytes(), viewport=(r.x, r.y, r.w, r.h))
            tex.status = imgui.ImTextureStatus.ok
        elif status == imgui.ImTextureStatus.want_destroy:
            texture = self._textures.pop(tex.tex_id, None)
            if texture is not None:
                texture.release()
            tex.set_tex_id(0)
            tex.status = imgui.ImTextureStatus.destroyed

    def _bind(self, name: int) -> None:
        texture = self._textures.get(name)
        if texture is None:
            texture = self._external.get(name)
            if texture is None:
                if len(self._external) > 1024:
                    self._external.clear()
                # The size is irrelevant for binding; the wrapper never changes the texture.
                texture = self._external[name] = self.ctx.external_texture(name, (1, 1), 4, 0, "f1")
        texture.use(0)

    # -- drawing ---------------------------------------------------------------
    def render(self, draw_data) -> None:
        io = self.io
        for tex in imgui.get_platform_io().textures:
            if tex.status != imgui.ImTextureStatus.ok:
                self._update_texture(tex)
        width, height = io.display_size
        sx, sy = io.display_framebuffer_scale
        fb_width, fb_height = int(width * sx), int(height * sy)
        if fb_width <= 0 or fb_height <= 0:
            return
        draw_data.scale_clip_rects(io.display_framebuffer_scale)
        ctx = self.ctx
        ctx.enable(moderngl.BLEND)
        ctx.blend_equation = moderngl.FUNC_ADD
        ctx.blend_func = moderngl.SRC_ALPHA, moderngl.ONE_MINUS_SRC_ALPHA
        ctx.disable(moderngl.CULL_FACE | moderngl.DEPTH_TEST)
        ctx.viewport = (0, 0, fb_width, fb_height)
        self.program["ProjMtx"].write(np.array(
            (2.0 / width, 0, 0, 0, 0, -2.0 / height, 0, 0, 0, 0, -1.0, 0, -1.0, 1.0, 0, 1.0), np.float32))
        vertex_size, index_size = imgui.VERTEX_SIZE, imgui.INDEX_SIZE
        try:
            for commands in draw_data.cmd_lists:
                vertex_bytes = commands.vtx_buffer.size() * vertex_size
                index_bytes = commands.idx_buffer.size() * index_size
                if not vertex_bytes or not index_bytes:
                    continue
                self._upload(0, self.vbo, ctypes.string_at(commands.vtx_buffer.data_address(), vertex_bytes))
                self._upload(1, self.ibo, ctypes.string_at(commands.idx_buffer.data_address(), index_bytes))
                for command in commands.cmd_buffer:
                    count = command.elem_count
                    x0, y0, x1, y1 = command.clip_rect
                    w, h = int(x1 - x0), int(y1 - y0)
                    if count <= 0 or w <= 0 or h <= 0:
                        continue
                    ctx.scissor = (int(x0), int(fb_height - y1), w, h)
                    self._bind(command.tex_ref.get_tex_id())
                    self.vao.render(moderngl.TRIANGLES, vertices=count, first=command.idx_offset)
        finally:
            ctx.scissor = None
            ctx.disable(moderngl.BLEND)

    def _upload(self, slot, buffer, data: bytes) -> None:
        if len(data) > self._capacity[slot]:
            capacity = self._capacity[slot]
            while capacity < len(data):
                capacity *= 2
            buffer.orphan(capacity)
            self._capacity[slot] = capacity
        buffer.write(data)

    def shutdown(self) -> None:
        for tex in imgui.get_platform_io().textures:
            if tex.ref_count == 1:
                tex.status = imgui.ImTextureStatus.want_destroy
                self._update_texture(tex)
        self.io.backend_flags &= ~imgui.BackendFlags_.renderer_has_textures
        for texture in self._textures.values():
            texture.release()
        self._textures.clear()
        self._external.clear()
        for item in (self.vao, self.vbo, self.ibo, self.program):
            item.release()
