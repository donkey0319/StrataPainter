"""Exercise generated choices, effect controls, utility panels and file adapters."""

from unittest.mock import Mock, patch
from types import SimpleNamespace
from PIL import Image
from imgui_bundle import imgui as ui

from strata.app import project_actions, substance_assets
from strata.material.presets import MATERIALS, SMART_MATERIALS
from strata.stack.layers import CONTENT_EFFECTS, MASK_EFFECTS, GENERATORS
from strata.stack.channels import CHANNEL_DESCRIPTORS
from strata.ui.theme import ICON
from .driver import require
from .workflows import wait_save


def catalog(d):
    a, e = d.app, d.app.engine
    a.new_unit = 1
    a._new_project("Rounded Cube", 128)
    d.frames(8)
    d.states()
    for cid, command in a.reg.cmds.items():
        if not command.state()[0]:
            with d.case("disabled-" + cid):
                require(not a.reg.run(cid), "Disabled action executed")
                require(command.state()[1], f"No disabled reason for {cid}")
                require(not d.desktop.schema(cid)["enabled"], f"{cid} CLI state")
                try:
                    d.desktop.execute(cid, {})
                except ValueError as error:
                    require(str(error) == command.state()[1], f"{cid} CLI reason")
                else:
                    raise AssertionError(f"Disabled CLI action executed: {cid}")
    utilities(d)
    dialogs(d)
    d.command("layer.add_fill")
    for name, (rgb, rough, metal) in MATERIALS.items():
        with d.case("material-" + name):
            d.command("mat." + name)
            require(
                (list(e.layer.color), e.layer.rough, e.layer.metal)
                == (list(rgb), rough, metal),
                name,
            )
            d.command("matfill." + name)
            require(e.layer.name == name and e.layer.kind == "fill", name)
            d.command("edit.undo")
    for i, name in enumerate(GENERATORS[1:], 1):
        with d.case("generator-" + name):
            d.command(f"gen.{i}")
            require(e.layer.gen.kind == i, name)
    for name in SMART_MATERIALS:
        with d.case("smart-" + name):
            before = len(e.all_layers())
            d.command("smart." + name)
            require(len(e.all_layers()) > before, a.status)
            d.command("edit.undo")
            require(len(e.all_layers()) == before, "Smart material undo")
    effects(d)
    additional(d)
    from .editors import editors

    editors(d)


def utilities(d):
    a = d.app
    with d.case("assistant-settings", True):
        ui.set_window_focus("AI Assistant")
        d.frames(4)
        tab = a.assistant_ui.active
        d.click(ICON.gear + "  Settings", "AI Assistant")
        old = tab.tools.allow_output
        for expected in (not old, old):
            d.click("Allow saving and export")
            require(tab.tools.allow_output == expected, "Permission checkbox")
        d.drag((8, 8))
        require("settings" not in d.windows, "Settings popup stuck")
        d.click(ICON.eye + "  Inspect view")
        require(d.send.call_count == 1, "Inspect view did not reach simulated provider")
        d.click("Connect external")
        require(d.connect.call_count == 1, "External connection was not requested")
        d.click("+ Agent")
        d.click("Claude Code")
        require(len(a.assistant_ui.tabs) == 2, "Agent tab missing")
    with d.case("shortcuts"):
        d.command("help.shortcuts")
        d.click("##kf")
        d.io.add_input_characters_utf8("new project")
        d.frames(3)
        require(a.keys_filter == "new project", "Shortcut filter")
        d.click("Ctrl+N##file.new")
        d.key("F12")
        require(a.reg.shortcut("file.new") == "F12", "Rebind")
        d.click("Reset##file.new")
        require(a.reg.shortcut("file.new") == "Ctrl+N", "Reset binding")
    if a.show["Shortcuts"]:
        d.command("win.Shortcuts")
    with d.case("log-clear"):
        a.msg("UI log marker")
        d.command("win.Log")
        d.click("Clear", "Log")
        require(not a.log, "Log still populated")
    if a.show["Log"]:
        d.command("win.Log")
    with d.case("settings"):
        d.command("edit.settings")
        d.window("Settings")
        d.press("Project protection", "Settings")
        d.press("Memory and history", "Settings")
        d.press("Reset layout", "Settings")
        require(
            all(a.show[k] for k in ("Properties", "Layer Stack", "Assets")),
            "Panel reset",
        )
    if a.show["Settings"]:
        d.command("win.Settings")
    with d.case("asset-search"):
        d.click("##asearch")
        d.io.add_input_characters_utf8("No match Ω")
        d.frames(3)
        require(a.asset_query == "No match Ω", "Unicode search")
        d.key("Ctrl+A")
        d.key("Backspace")
        require(a.asset_query == "", "Clear search")
        d.key("Escape")
        d.command("assets.sp_tab")
        require(a.asset_tab == "substance", "Substance tab")
        d.click("Smart", "Assets")
    with d.case("quick-properties", True):
        x, y, w, h = a.vp_rect
        d.drag((x + w / 2, y + h / 2), button=1)
        d.window("##quick_brush")
        d.key("Escape")
        require("##quick_brush" not in d.windows, "Brush popup stuck")
    for cid in (
        "view.next_channel",
        "view.prev_channel",
        "view.next_map",
        "view.prev_map",
    ):
        with d.case(cid):
            old = a.engine.renderer.mode
            d.key(a.reg.shortcut(cid))
            require(a.engine.renderer.mode != old, "Display did not cycle")
    d.key("M")
    for cid in ("tool.target", "view.uv_wire", "quick.use"):
        with d.case(cid):
            old = a.reg[cid].checked()
            for expected in (not old, old):
                d.command(cid)
                require(a.reg[cid].checked() == expected, cid)
    with d.case("toolbar-size"):
        old = a.bsize.value
        d.key("]")
        require(a.bsize.value > old, "Size increase")
        d.key("[")
        require(abs(a.bsize.value - old) < 0.001, "Size decrease")


def dialogs(d):
    a = d.app
    picker = Mock()
    picker.open_file.return_value.result.return_value = []
    picker.select_folder.return_value.result.return_value = ""
    with (
        patch.object(project_actions, "pfd", picker),
        patch.object(substance_assets, "pfd", picker),
        patch.object(a.project_ui, "file_dialogs", picker),
    ):
        for cid in (
            "file.open",
            "file.import_spp",
            "file.import_preset",
            "assets.sp_folder",
        ):
            with d.case("cancel-" + cid):
                mesh = a.engine.mesh
                picker.reset_mock()
                d.command(cid)
                require(
                    (picker.open_file.called or picker.select_folder.called)
                    and a.engine.mesh is mesh,
                    cid,
                )
        for coordinates in ("normalized", "source", "meters"):
            with d.case("mesh-" + coordinates):
                path = d.out / (coordinates + ".obj")
                picker.save_file.return_value.result.return_value = str(path)
                d.command("file.export_mesh_" + coordinates)
                require(
                    path.exists() and "\nf " in path.read_text(encoding="utf-8"),
                    "Missing OBJ faces",
                )
        for cid in ("file.save_as", "file.save_portable"):
            with d.case(cid):
                path = d.out / (cid + ".strata")
                picker.save_file.return_value.result.return_value = str(path)
                d.command(cid)
                wait_save(d)
                require(path.is_file() and path.stat().st_size, cid)
        with d.case("open-picker"):
            old = a.engine.mesh
            picker.open_file.return_value.result.return_value = [str(path)]
            d.command("file.open")
            require(a.engine.mesh is not old, "Project not reopened")


def effects(d):
    a, e = d.app, d.app.engine
    d.command("layer.add_paint")
    ui.set_window_focus("Properties")
    d.frames(4)
    for mask, kinds in [(False, CONTENT_EFFECTS), (True, MASK_EFFECTS)]:
        title = "Mask effects" if mask else "Content effects"
        a.prop_filter = title
        for index, kind in enumerate(kinds):
            with d.case(title + "-" + kind):
                a.effects_ui.add_kind[mask] = index
                d.frames(3)
                d.click("Add##" + title)
                stack = e.layer.mask_effects if mask else e.layer.effects
                require(stack and stack[-1].kind == kind, "Wrong effect")
                d.click("##enabled", "Properties")
                require(not stack[-1].enabled, "Effect still enabled")
                d.click("Delete", "Properties")
                require(
                    not (e.layer.mask_effects if mask else e.layer.effects),
                    "Effect remained",
                )
            if e.layer.mask_effects or e.layer.effects:
                d.command("layer.add_paint")
    a.prop_filter = ""


def additional(d):
    a, e = d.app, d.app.engine
    with d.case("import-cancel"):
        mesh = e.mesh
        a.spp_info = SimpleNamespace(
            path="preview.spp",
            version="fixture",
            texture_sets=[
                SimpleNamespace(
                    name=name, index=i, resolution=128, layer_count=1, stroke_count=0
                )
                for i, name in enumerate(("Body", "Trim"))
            ],
        )
        a.open_spp = True
        d.frames(4)
        d.window("Import Substance Painter Project")
        d.click("Cancel", "Import Substance Painter Project")
        require(e.mesh is mesh, "Import cancellation")
    with d.case("import-selection"):
        a.open_spp = True
        d.frames(4)
        d.screenshot("before-import-selection")
        d.click("Trim##ts1")
        require(a.spp_set == 1, "Initial imported set")
        require(
            "Import Substance Painter Project" in d.windows,
            "Selection dismissed the import dialog",
        )
        d.click("Cancel", "Import Substance Painter Project")
    with d.case("import-report"):
        a.report = ("Preview", "Synthetic report", ["Missing map"], ["Paint"])
        a.open_report = True
        d.frames(4)
        d.window("Import Report")
        d.click("Close", "Import Report")
        require("Import Report" not in d.windows, "Report stuck")
    with d.case("asset-rescan"):
        with patch.object(a, "_scan_substance") as scan:
            d.command("assets.sp_rescan")
            require(scan.call_count == 1, "Scan not dispatched")
    with d.case("layer-order"):
        d.command("layer.add_paint")
        top = e.layer
        d.command("layer.select_down")
        require(e.layer is not top, "Select down")
        d.command("layer.select_up")
        require(e.layer is top, "Select up")
        index = e.find(top)[1]
        for step, offset in (("down", -1), ("up", 0)):
            d.command("layer." + step)
            require(e.find(top)[1] == index + offset, step)
        d.command("layer.add_group")
        require(e.layer.is_group, "Folder missing")
        d.command("edit.undo")
    image = d.out / "sample.png"
    Image.new("RGB", (16, 16), (50, 90, 180)).save(image)
    with d.case("projection-and-stencil"):
        d.command("matfill.Steel")
        d.key("Ctrl+Shift+C")
        d.command("matfill.Gold")
        d.key("Ctrl+Shift+V")
        require(
            list(e.layer.color) == list(MATERIALS["Steel"][0]), "Paste fill content"
        )
        e.assign_fill_map(e.layer, CHANNEL_DESCRIPTORS[0].key, str(image))
        for key, tool in (
            ("W", "translate"),
            ("E", "rotate"),
            ("R", "scale"),
            ("Q", None),
        ):
            d.key(key)
            require(a.material_ui.transform_tool == tool, key)
        e.brush.stencil, e.brush.stencil_enabled = str(image), True
        d.key("N")
        require(not e.brush.stencil_enabled, "Stencil bypass")
        e.brush.stencil = None
    with d.case("mask-and-stroke"):
        d.command("layer.add_paint")
        before = e.brush.mode
        for expected in (1 - before, before):
            d.command("tool.toggle_erase")
            require(e.brush.mode == expected, "Eraser toggle")
        value = e.brush.mask_value
        d.key("X")
        require(e.brush.mask_value == 1 - value, "Mask value")
        d.key("I")
        require(
            e.gpu.read(e.ensure_quick_mask(1.0)).max() == 0, "Quick mask not inverted"
        )
        d.key("Y")
        d.key("F")
        x, y, w, h = a.vp_rect
        point = (x + w / 2, y + h / 2)
        d.move(*point)
        d.key("P")
        require("Picked" in a.status, a.status)
        d.drag(point, (point[0] + 15, point[1]))
        d.key("A")
        require(a._resume, "Stroke not armed")
        d.drag(point)
        require(not a._resume, "Resume not consumed")
        pixels = {k: e.gpu.read(t).copy() for k, t in e.layer.tex.items()}
        require(any(data.any() for data in pixels.values()), "No painted texture")
        d.command("layer.clear")
        require(
            not any(e.gpu.read(t).any() for t in e.layer.tex.values()),
            "Clear left pixels",
        )
        d.command("edit.undo")
        require(
            all((pixels[k] == e.gpu.read(t)).all() for k, t in e.layer.tex.items()),
            "Undo lost paint",
        )
    with d.case("texture-sets", True):
        a._new_project("Sphere + Torus (2 texture sets)", 128)
        d.frames(6)
        require(len(e.sets) == 2, "Set fixture")
        for i in (1, 0):
            d.click(f"{ICON.box}  {e.sets[i].name}##ts{i}", "Texture Set List")
            require(e.active == i, "Active set")
            for icon, expected in ((ICON.eye, False), (ICON.eye_off, True)):
                d.click(icon + f"##ts_visibility_{i}")
                require(e.ts.visible == expected, "Set visibility")
            d.key("Alt+Q")
            require(a.isolate == (i == 1), "Set isolation")
        for cid in ("view.frame_uv_tiles", "view.reset_2d"):
            a.uv.rotation = 0.5
            d.command(cid)
            require(a.uv.rotation == 0, cid)
