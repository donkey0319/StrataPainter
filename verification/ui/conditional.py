"""Exercise panels that depend on populated projects, provider states and optional resources."""

import json
from queue import SimpleQueue
from types import SimpleNamespace
from unittest.mock import Mock, patch

from imgui_bundle import imgui as ui, portable_file_dialogs as pfd
from PIL import Image

from strata.geometry.mesh import BUILTIN_MESHES
from strata.ui.theme import ICON
from .driver import require
from .workflows import wait_save


def conditional(d):
    a = d.app
    a._new_project("Rounded Cube", 128)
    d.frames(8)
    image = d.out / "conditional.png"
    Image.new("RGB", (128, 128), (205, 100, 50)).save(image)
    mesh = d.out / "fixture.obj"
    a.project_ui.export_mesh("normalized", str(mesh))
    require(mesh.is_file(), "Missing OBJ fixture")
    with patch.object(pfd, "open_file") as pick, patch.object(pfd, "save_file") as save:
        pick.return_value.result.return_value = []
        save.return_value.result.return_value = ""
        assistant(d)
        files(d, mesh, pick, save)
        shelf(d)
        from .properties import properties

        properties(d, image, pick)
        recovery(d)
        from .advanced import advanced

        advanced(d, mesh, image, pick)


def assistant(d):
    a = d.app
    ui.set_window_focus("AI Assistant")
    d.frames(5)
    tab = a.assistant_ui.active
    with d.case("assistant-tab"):
        for button, expected in (
            ("Rename", "Materials"),
            ("Cancel", "Materials"),
            ("Reset", ""),
        ):
            d.drag(d.point(d.matching("###" + tab.key)), button=1)
            d.window("Rename agent tab")
            d.io.add_input_characters_utf8(
                "Materials" if button == "Rename" else "Changed"
            )
            d.frames(2)
            d.click(button)
            require(tab.title == expected, button)
    with d.case("assistant-login"):
        account = tab.account
        try:
            account.job = (Mock(), SimpleQueue())
            account.state = "opening"
            d.frames(3)
            d.click("Cancel", "AI Assistant")
            require(account.state != "opening", "Login not cancelled")
            for state, label in (
                ("missing", "Check again"),
                ("required", "Sign in to " + tab.provider),
            ):
                account.state = state
                d.frames(3)
                if state == "missing":
                    d.point("Install guide")
                d.click(label, "AI Assistant")
                require(account.state == "ready", label)
        finally:
            account.job = None
            account.state = "ready"
    with d.case("assistant-answer"):
        run = Mock(events=SimpleQueue())
        request = dict(
            request_id="fixture",
            answers={},
            questions=[
                dict(
                    id="color",
                    question="Which color?",
                    options=[dict(label="Red"), dict(label="Blue")],
                )
            ],
        )
        try:
            tab.run = run
            tab.questions = [request]
            d.frames(4)
            d.press("Blue")
            require(request["answers"] == {"color": "Blue"}, "Radio selection")
            d.press("Reply to agent")
            require(
                run.answer.call_args.args == ("fixture", {"color": "Blue"}),
                "Answer routing",
            )
            d.click("Stop", "AI Assistant")
            require(run.stop.called, "Agent not stopped")
        finally:
            tab.questions = []
            tab.run = None


def files(d, mesh, pick, save):
    a, e = d.app, d.app.engine
    with d.case("mesh-browse"):
        a.new_mesh_idx = len(BUILTIN_MESHES)
        pick.return_value.result.return_value = [str(mesh)]
        d.command("file.new")
        d.click("Browse", "New Project")
        require(a.new_path == str(mesh), "Mesh path")
        d.click("Inspect UV availability")
        require("valid" in a.new_uv_info, a.new_uv_info)
        d.click("Cancel", "New Project")
    a.new_mesh_idx, a.new_path = 0, ""
    with d.case("revision-uv"):
        d.command("file.reimport_mesh")
        d.click("Prepare missing revision UVs (Blender)")
        d.click("Revision UV tile budget", fraction=0.25)
        require(a.project_ui.mesh_revision.uv_tiles > 1, "Revision tile count")
        d.click("Prepare missing revision UVs (Blender)")
        d.click("Cancel mesh revision")
    with d.case("export-choices"):
        d.command("file.export")
        d.select_next("Padding", "##export-options")
        d.press("Dilation (px)", "##export-options", 0.35)
        require(a.export_dilation != 16, "Custom dilation")
        d.press("Texture sets", "##export-options")
        row = d.matching("##export-set0")
        for expected in (False, True):
            d.press(row)
            require(a.export_sets[0] == expected, "Export set toggle")
        d.press("Output maps")
        label = d.matching("##export-map0")
        key = label.split("##")[0]
        for expected in (False, True):
            d.press(label)
            require(a.export_overrides[key]["enabled"] == expected, "Output toggle")
        for name in ("Format", "Depth"):
            item = name + "##export-map-" + ("fmt0" if name == "Format" else "depth0")
            d.reveal(item)
            d.select_next(item)
            require(a.export_overrides[key][name.lower()], name)
        d.press("Output maps")
        d.press("Texture sets", "##export-options")
        d.press("Template editor")
        d.press("Apply template")
        require(a.export_custom_template, a.status)
        path = d.out / "choices.json"
        save.return_value.result.return_value = str(path)
        d.press("Save JSON...")
        require(path.is_file(), a.status)
        pick.return_value.result.return_value = [str(path)]
        a.export_custom_template = None
        d.press("Load JSON...")
        require(a.export_custom_template and a.export_custom_template["maps"], a.status)
        d.click("Cancel", "Export Textures")
    a.export_padding, a.export_overrides, a.export_custom_template = (
        "infinite",
        {},
        None,
    )
    with d.case("coverage-json"):
        e.import_reports = [{"source": {"path": "fixture.spp"}, "coverage": []}]
        path = d.out / "coverage.json"
        save.return_value.result.return_value = str(path)
        d.command("assets.import_coverage")
        d.click("fixture.spp")
        d.press("Save import coverage JSON...")
        require(
            path.is_file()
            and "fixture.spp"
            in json.dumps(json.loads(path.read_text(encoding="utf8"))),
            a.status,
        )
    e.import_reports = []
    a.import_ui.open = False
    d.frames(3)


def shelf(d):
    a = d.app
    with d.case("extension-menu"):
        called = []
        cid = "extension.fixture"
        a.reg.add(cid, "Test extension", "Fixture", lambda: called.append(True))
        try:
            d.frames(3)
            d.click("Fixture")
            d.click("Test extension")
            require(called == [True], "Extension dispatch")
        finally:
            a.reg.order.remove(cid)
            del a.reg.cmds[cid]
    with d.case("substance-tile"):
        path = str(d.out / "sample.spsm")
        a.sp_items = [
            SimpleNamespace(
                kind="smart_material",
                name="Sample",
                category="Fixture",
                source="Local",
                path=path,
            )
        ]
        a.sp_thumbs[path] = None
        d.command("assets.sp_tab")
        d.click("##tile", "##spgrid")
        require(a.asset_sel == ("sp", 0), "Substance selection")
    a.sp_items = []
    with d.case("native-shelf"):
        a.native_ui.kind = 3
        d.click("Native", "Assets")
        d.click("Save current as native asset")
        require(a.native_ui.entries, a.status)
        name = a.native_ui.entries[0][0]
        d.press(name, "##native_assets")
        d.click("Smart", "Assets")
    with d.case("asset-folder"):
        folder = str(d.out / "shelf")
        a.settings["substance_folders"] = [folder]
        a.sp_folders = [folder]
        d.command("edit.settings")
        d.press("Remove", "Settings")
        require(folder not in a.settings["substance_folders"], "Asset folder remained")
    if a.show["Settings"]:
        d.command("win.Settings")


def recovery(d):
    a, e = d.app, d.app.engine
    with d.case("recovery-confirm"):
        d.command("layer.add_paint")
        before = [l.pid for l in e.all_layers()]
        d.command("file.autosave")
        wait_save(d)
        d.command("layer.add_fill")
        d.command("file.recover")
        for button in ("Keep current project", "Replace current project"):
            d.click(d.matching("##recovery0"))
            d.click(button, "Recover Project")
            if button.startswith("Keep"):
                require(
                    len(e.all_layers()) == len(before) + 1,
                    "Recovery replaced on cancel",
                )
        require(
            [l.pid for l in e.all_layers()] == before and e.modified,
            "Recovery lost edits",
        )
