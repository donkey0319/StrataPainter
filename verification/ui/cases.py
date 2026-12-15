"""Workspace, command routing, input and rendered painting scenarios."""

import random

import glfw
from PIL import ImageChops
from imgui_bundle import imgui as ui

from strata.app.common import DOCKED, FLOATING, FILL_MODES
from strata.render.renderer import DISPLAY_MODES
from strata.ui.theme import ICON
from .driver import require


def run(d, args):
    a, e = d.app, d.app.engine
    with d.case("welcome", True):
        d.window("##welcome")
        d.states()
        require(not a.reg["file.save"].state()[0], "Save without a document")
    with d.case("new-project", True):
        d.click("+  New project  (Ctrl+N)")
        d.window("New Project")
        for index in range(1, 6):
            d.select_next("Source units", "New Project")
            require(a.new_unit == index, "Source unit selection")
        a.new_unit = 1
        d.click("Prepare missing UVs (Blender)")
        require(a.new_auto_uv, "UV preparation did not enable")
        d.point("Unwrap method")
        d.click("Prepare missing UVs (Blender)")
        require(not a.new_auto_uv, "UV preparation did not disable")
        d.click("Cancel", "New Project")
        require(e.comp is None, "Cancel created a project")
        d.key("Ctrl+N")
        d.frames(3)
        d.click("OK", "New Project")
        d.frames(6)
        require(e.comp is not None and e.ts.res == 512, "Fixture creation failed")
    if e.comp is None:
        a._new_project("Rounded Cube", 256)
        d.frames(6)
    with d.case("registry"):
        d.states()
        for cid, c in a.reg.cmds.items():
            require(
                len(a.reg.bindings(cid)) == len(c.keys), f"Invalid binding for {cid}"
            )
        require(a.reg["file.save"].state()[0], "Save disabled with document")
    for menu in ("File", "Edit", "Mode", "Layer", "Viewport", "Window", "Help"):
        with d.case("menu-" + menu, True):
            d.click(menu, "##MainMenuBar")
            require(any("Menu_" in win for _, win, _ in d.items), "No menu entries")
        d.key("Escape")
    for name in DOCKED + FLOATING:
        with d.case("panel-" + name, True):
            cid = "win." + name
            if a.show[name]:
                d.command(cid)
            require(name not in d.windows and not a.show[name], "Panel remained open")
            d.command(cid)
            ui.set_window_focus(name)
            d.frames(4)
            d.window(name)
            require(a.reg[cid].checked(), "Window checkmark missing")
        if name in FLOATING and a.show[name]:
            d.command("win." + name)
    d.command("win.reset")
    d.frames(5)
    with d.case("palette"):
        d.key("Ctrl+K")
        d.frames(3)
        require(a.palette.is_open, "Palette did not open")
        d.io.add_input_characters_utf8("Add paint layer")
        d.frames(3)
        count = len(e.all_layers())
        d.key("Enter")
        require(
            len(e.all_layers()) == count + 1 and e.layer.kind == "paint",
            "Palette action failed",
        )
    with d.case("asset-tabs"):
        for label, kind in zip(
            ("Masks", "Materials", "Generators", "Native", "Substance", "Smart"),
            ("recipe", "mat", "gen", "native", "substance", "smart"),
        ):
            d.click(label, "Assets")
            require(a.asset_tab == kind, label)
    views(d)
    layers(d)
    from .workflows import workflows, close_project

    workflows(d)
    if args.stress:
        rng = random.Random(args.seed)
        with d.case(f"stress-{args.seed}"):
            for step in range(args.stress):
                cid = rng.choice(
                    [
                        "view.split",
                        "view.3d",
                        "view.2d",
                        "tool.paint",
                        "tool.erase",
                        "tool.smudge",
                        "view.ortho",
                        "view.persp",
                        "mode.paint",
                        "mode.bake",
                    ]
                )
                d.key(a.reg.shortcut(cid))
                require(a.reg[cid].checked(), f"{cid} at step {step}")
    if args.matrix:
        matrix(d)
        glfw.set_window_size(a.window, 1600, 960)
        a._set_ui_scale(1.0, save=False)
        d.command("win.reset")
    close_project(d)


def views(d):
    a, e = d.app, d.app.engine
    a.fill_mode = 0
    for icon, tool in [
        (ICON.erase, "erase"),
        (ICON.image, "projection"),
        (ICON.polyfill, "fill"),
        (ICON.smudge, "smudge"),
        (ICON.clone, "clone"),
        (ICON.paint, "paint"),
    ]:
        with d.case("strip-" + tool):
            d.click(icon, "##tools")
            require(a.reg["tool." + tool].checked(), tool)
            if tool == "fill":
                for index in range(1, len(FILL_MODES)):
                    d.select_next("##tb_fill")
                    require(a.fill_mode == index, FILL_MODES[index])
    for cid in (
        "view.3d",
        "view.2d",
        "view.split",
        "view.swap",
        "view.swap",
        "view.ortho",
        "view.persp",
        "mode.bake",
        "mode.paint",
        "tool.erase",
        "tool.projection",
        "tool.fill",
        "tool.smudge",
        "tool.clone",
        "tool.clone_abs",
        "tool.paint",
    ):
        expected = not a.view_swap if cid == "view.swap" else True
        with d.case("key-" + cid + str(int(expected))):
            d.key(a.reg.shortcut(cid))
            require(a.reg[cid].checked() == expected, f"{cid} not selected")
            if cid == "tool.fill":
                d.point("##tb_fill")
                require(0 <= a.fill_mode < len(FILL_MODES), "Invalid fill mode")
    for cid in (
        "tool.lazy",
        "tool.symmetry",
        "quick.edit",
        "view.hide_ui",
        "view.pause",
    ):
        with d.case("toggle-" + cid):
            c = a.reg[cid]
            old = c.checked()
            for expected in (not old, old):
                d.key(a.reg.shortcut(cid))
                require(c.checked() == expected, cid)
    d.key("Y")
    d.key("M")
    for i, label in enumerate(DISPLAY_MODES):
        with d.case(f"display-{i}"):
            d.command(f"view.mode{i}")
            require(e.renderer.mode == i, label)
    for index in (1,):
        with d.case(f"display-mouse-{index}"):
            d.key("M")
            d.select_display(index)
            require(e.renderer.mode == index, DISPLAY_MODES[index])
    d.key("M")
    with d.case("divider"):
        x, y, bottom = a._split_hit[:3]
        old = a.split_frac
        d.drag((x, (y + bottom) / 2), (x + 40, (y + bottom) / 2))
        require(a.split_frac > old, "Divider did not move")
    d.command("layer.add_paint")
    e.brush.color = [1.0, 0.0, 0.0]
    for name, rect in (("3d", a.vp_rect), ("uv", a.uv_rect)):
        with d.case("stroke-" + name, True):
            x, y, w, h = rect
            center = (x + w // 2, y + h // 2)
            if name == "uv":
                # The center of the UV canvas can be empty space between islands.
                hit = e.pick_info(a.vp_rect[2] // 2, a.vp_rect[3] // 2)
                require(hit is not None, "Fixture has no visible surface")
                u, v = a._uv_input()[1].pixel(hit["uv"])
                center = (x + float(u), y + h - float(v))
                e.brush.color = [0.0, 1.0, 0.0]
            d.move(0, 0)
            before = d.screenshot("before-" + name)
            count = len(e.undo_stack)
            d.drag(center, (center[0] + 35, center[1] + 20))
            d.move(0, 0)
            d.frames(2)
            after = d.screenshot("after-" + name)
            require(len(e.undo_stack) == count + 1, "Stroke must add one edit")
            for vx, vy, vw, vh in (a.vp_rect, a.uv_rect):
                box = (vx + 5, vy + 70, vx + vw - 5, vy + vh - 45)
                require(
                    ImageChops.difference(before.crop(box), after.crop(box)).getbbox(),
                    f"No change in viewport {box}",
                )
            d.key("Ctrl+Z")
            require(len(e.undo_stack) == count, "Undo stroke")
            d.key("Ctrl+Y")
            require(len(e.undo_stack) == count + 1, "Redo stroke")


def layers(d):
    a, e = d.app, d.app.engine
    with d.case("layer-menu"):
        count = len(e.all_layers())
        d.click("Layer", "##MainMenuBar")
        d.click("Add fill layer")
        require(
            len(e.all_layers()) == count + 1 and e.layer.kind == "fill",
            "Fill not inserted",
        )
    with d.case("layer-mask", True):
        for color in ("white", "black"):
            d.command("layer.mask_" + color)
            require(e.layer.has_mask, color)
            for enabled in (False, True):
                d.command("layer.mask_toggle")
                require(e.layer.mask_enabled == enabled, "Mask bypass")
            d.command("layer.mask_remove")
            require(not e.layer.has_mask, "Remove mask")
    with d.case("layer-clipboard"):
        count = len(e.all_layers())
        for key, delta in (
            ("Ctrl+D", 1),
            ("Ctrl+C", 1),
            ("Ctrl+V", 2),
            ("Delete", 1),
            ("Ctrl+X", 0),
            ("Ctrl+V", 1),
        ):
            d.key(key)
            require(len(e.all_layers()) == count + delta, key)
        d.key("Ctrl+G")
        require(any(lay.is_group for lay in e.all_layers()), "Missing folder")
        d.command("layer.ungroup")
        require(len(e.all_layers()) == count + 1, "Ungroup lost content")


def matrix(d):
    a = d.app
    d.command("mode.paint")
    d.command("view.split")
    for w, h, scales in [
        (1280, 720, [75, 100]),
        (1366, 768, [100, 125]),
        (1920, 1080, [100, 125, 150, 200]),
        (2560, 1440, [100, 150, 200]),
        (3840, 2160, [150, 200]),
    ]:
        for pct in scales:
            with d.case(f"layout-{w}-{h}-{pct}", True):
                glfw.set_window_size(a.window, w, h)
                a._set_ui_scale(pct / 100, save=False)
                d.command("win.reset")
                d.frames(5)
                require(
                    glfw.get_window_size(a.window) == (w, h), "Window size unavailable"
                )
                for rect in (a.vp_rect, a.uv_rect):
                    require(min(rect[2:]) > 40, f"Collapsed viewport {rect}")
                d.key("Ctrl+E")
                d.frames(3)
                d.window("Export Textures")
                for label in ("Export", "Save settings", "Cancel"):
                    x, y = d.point(label, "Export Textures")
                    require(0 < x < w and 0 < y < h, f"{label} off screen")
            d.key("Escape")
