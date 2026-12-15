"""App constants, window names, BrushSize and small ImGui helpers shared by the app mixins."""
from __future__ import annotations

import os
import numpy as np
from imgui_bundle import imgui
try:
    from imgui_bundle import portable_file_dialogs as pfd
except Exception:  # pragma: no cover
    pfd = None


APP = "Strata"


RESOLUTIONS = [512, 1024, 2048, 4096]


MESH_EXTS = ["*.obj", "*.fbx", "*.gltf", "*.glb"]


CONFIG_DIR = os.path.join(os.path.expanduser("~"), ".strata")


LAYOUT_VERSION = 1


# panel names match Painter's
W_ASSETS, W_TSL, W_LAYERS, W_TSS, W_PROPS = "Assets", "Texture Set List", "Layer Stack", "Texture Set Settings", "Properties"


W_DISPLAY, W_HISTORY, W_LOG, W_KEYS, W_SETTINGS = "Display Settings", "History", "Log", "Shortcuts", "Settings"


W_AI = "AI Assistant"


DOCKED = [W_ASSETS, W_TSL, W_LAYERS, W_TSS, W_PROPS, W_AI]


FLOATING = [W_DISPLAY, W_HISTORY, W_LOG, W_KEYS, W_SETTINGS]


VIEW_3D, VIEW_SPLIT, VIEW_2D = 0, 1, 2


TOOL_FILL = 4                         # polygon fill is a UI tool; the engine's brush tools are 0-3


CHANNEL_MODES = [1, 2, 3, 4, 5, 10, 11]          # C / Shift+C: material channels


MESHMAP_MODES = [7, 8, 12, 13, 14, 15]           # B / Shift+B: baked mesh maps


FILL_MODES = ["Triangle", "Polygon", "UV island", "Mesh part", "Texture set"]


NA = "Not available yet"              # category for Painter shortcuts whose feature Strata lacks


CONTENT_FIELDS = ("color", "rough", "metal", "height", "normal", "emissive", "opac", "enabled",
                  "variation", "bump", "var_scale", "seed", "maps", "proj")


BLEND_SHORT = {"Normal": "Norm", "Multiply": "Mult", "Screen": "Scrn", "Overlay": "Ovrl", "Add": "Add"}


GEN_INFO = {
    1: "Wear along convex edges, driven by the baked curvature.",
    2: "Dirt that collects in cavities (ambient occlusion + concavity).",
    3: "The baked ambient occlusion, as a mask.",
    4: "Dust settling on upward-facing surfaces.",
    5: "Gradient along the mesh height (bottom to top).",
    6: "Procedural noise breakup.",
}


MOUSE_HELP = [
    ("Paint", "Left mouse"),
    ("Straight line from the last stroke", "Shift + Left click"),
    ("Straight line, snapped to 15 degree steps", "Ctrl + Shift + Left click"),
    ("Orbit", "Alt + Left drag   (or Right drag)"),
    ("Snap to axis views (front, side, top...)", "Alt + Shift + Left drag, or click the axis gizmo"),
    ("Resize the 3D and 2D views", "Drag the divider between them"),
    ("Pan", "Alt + Middle drag,  Ctrl + Alt + Left drag,  or Middle drag"),
    ("Zoom", "Alt + Right drag,  wheel,  or Alt + wheel"),
    ("Brush size / hardness", "Ctrl + Right drag  (horizontal / vertical)"),
    ("Brush flow / angle", "Ctrl + Left drag  (horizontal / vertical)"),
    ("Brush size (wheel)", "Ctrl + wheel"),
    ("Rotate light", "Shift + Right drag"),
    ("Stencil / projection image", "S + Left drag rotate (Shift snaps), S + Middle move, S + Right scale"),
    ("Clone source", "V + Left click"),
    ("Pick the texture set under the cursor", "Ctrl + Alt + Right click"),
    ("Quick brush settings", "Right click (no drag)"),
    ("Show a layer's mask in the viewport", "Alt + click its mask thumbnail"),
    ("Disable / enable a layer's mask", "Shift + click its mask thumbnail"),
    ("Paint a mask", "Click the layer's mask thumbnail"),
    ("Select several layers", "Ctrl + click, Shift + click"),
    ("2D view", "Alt+Left rotate (Shift snaps), Alt+Middle pan, Alt+Right zoom, wheel zoom"),
    ("Open a file", "Drag .obj / .fbx / .gltf / .strata / .spp onto the window"),
    ("Use a Painter smart material", "Drag a .spsm onto the window, or use Assets > Substance"),
    ("Add a material / smart material", "Double-click it in Assets, or drag it onto the Layer Stack"),
]


def _tip(text):
    """Tooltip for the last item (shows on disabled items too). '%' is escaped for the printf API."""
    if text:
        imgui.set_item_tooltip(text.replace("%", "%%"))


def _esc_closes():
    """Keyboard navigation is off (Tab is a Painter shortcut), so popups handle Esc themselves."""
    if imgui.is_key_pressed(imgui.Key.escape):
        imgui.close_current_popup()


def _ellipsize(text, width):
    if imgui.calc_text_size(text).x <= width:
        return text
    while text and imgui.calc_text_size(text + "...").x > width:
        text = text[:-1]
    return text + "..."


# brush size spaces, in the engine's order (Brush.size_space): label, slider range, format
SIZE_SPACE_UI = [("Screen", "pixels: the circle keeps its size on screen when you zoom", 2.0, 800.0, "%.0f px"),
                 ("World", "a fraction of the mesh: the circle keeps its size on the mesh when you zoom", 0.1, 100.0, "%.1f %%"),
                 ("UV", "a fraction of the texture: same texel coverage everywhere", 0.1, 100.0, "%.1f %%")]


class BrushSize:
    """The brush size in whichever space the brush uses, as one value the UI can edit:
    screen pixels, or percent of the mesh size (world) or of the UV square."""

    def __init__(self, get_brush):
        self._get = get_brush            # the engine may swap its Brush (presets, projects)

    @property
    def b(self):
        return self._get()

    @property
    def spec(self):
        return SIZE_SPACE_UI[int(self.b.size_space) if 0 <= int(self.b.size_space) < 3 else 0]

    @property
    def value(self):
        sp = int(self.b.size_space)
        return self.b.size_obj * 100 if sp == 1 else self.b.size_uv * 100 if sp == 2 else self.b.size_px

    @value.setter
    def value(self, v):
        _, _, lo, hi, _ = self.spec
        v = float(np.clip(v, lo, hi))
        sp = int(self.b.size_space)
        if sp == 1:
            self.b.size_obj = v / 100
        elif sp == 2:
            self.b.size_uv = v / 100
        else:
            self.b.size_px = v

    def scale(self, k):
        self.value = self.value * k

    def text(self):
        return self.spec[4] % self.value
