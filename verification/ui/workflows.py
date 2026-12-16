"""Editor, modal, filesystem and persistence integration checks."""

import io
from pathlib import Path
import time
import zipfile

import numpy as np

from PIL import Image

from strata.project import archivecodec

from .driver import require


def workflows(d):
    a, e = d.app, d.app.engine
    for cid, name, cancel in [
        ("file.reimport_mesh", "Mesh Revision", "Cancel mesh revision"),
        ("file.resources", "Project Resources", "Close##resources"),
        ("file.recover", "Recover Project", "Close##recovery"),
        ("file.close", "Close Project", "Cancel"),
    ]:
        with d.case(cid):
            d.command(cid)
            d.window(name)
            d.screenshot(name)
            d.click(cancel, name)
            require(name not in d.windows and e.comp is not None, name)
    with d.case("bake"):
        d.key("Ctrl+Shift+B")
        d.frames(3)
        d.window("Bake Mesh Maps")
        original = a.bake_settings.ground_plane
        d.click("Ground plane (AO)", "Bake Mesh Maps")
        require(a.bake_settings.ground_plane != original, "AO ground plane")
        d.click("AO spread", "Bake Mesh Maps", 0.1)
        require(a.bake_settings.ao_spread < 40, "AO spread")
        d.screenshot("bake")
        d.click("Bake", "Bake Mesh Maps")
        d.frames(5)
        require(
            e.ts.bake_settings.ground_plane != original, "Bake settings not committed"
        )
    for cid, name, editor in [
        ("assets.import_coverage", "Painter import coverage", a.import_ui),
        ("layer.authored", "Paths, ribbons and text", a.authored_ui),
        ("file.delivery", "Mesh and material delivery", a.delivery_ui),
        ("layer.channels", "Channels and shaders", a.channels_ui),
    ]:
        with d.case(cid, True):
            d.command(cid)
            d.window(name)
            if editor is a.authored_ui:
                for shape in ("path", "ribbon", "region"):
                    d.click("New " + shape, name)
                    require(editor.capturing == shape, "Wrong object")
                    d.click("Cancel path capture", name)
                    require(
                        editor.capturing is None and not editor.points,
                        "Capture still active",
                    )
            elif editor is a.channels_ui:
                d.click("Create scalar channel", name)
                require(editor.selected in e.user_channels, "Channel missing")
            elif editor is a.delivery_ui:
                for i, ext in enumerate(("zip", "glb")):
                    dest = d.out / ("delivery." + ext)
                    editor.path = str(dest)
                    if i:
                        d.select_next("Delivery format", name)
                    require(editor.format == i, "Wrong delivery format")
                    d.frames(3)
                    d.click("Export delivery", name)
                    d.frames(3)
                    require(dest.is_file(), "Missing " + ext)
                    if i:
                        require(dest.read_bytes()[:4] == b"glTF", "Invalid GLB")
                    else:
                        with zipfile.ZipFile(dest) as bundle:
                            require(
                                bundle.namelist() and bundle.testzip() is None,
                                "Invalid ZIP",
                            )
        editor.open = False
        d.frames(2)
    exports(d)
    persistence(d)
    with d.case("tiles", True):
        d.command("view.material_tiles")
        d.window("Material tiles")
        d.click("Enable material tiles", "Material tiles")
        require(e.ts.tiles is not None, a.tiles_ui.error or "Tiles unavailable")
        d.click("Isolate tile", "Material tiles")
        require(a.tiles_ui.isolate, "Tile isolation")
        d.click("Fit tile grid", "Material tiles")
        require(a.tiles_ui.zoom == 1.0, "Tile zoom")
    a.tiles_ui.open = False
    d.frames(3)


def exports(d):
    a = d.app
    name = "Export Textures"
    with d.case("export"):
        d.key("Ctrl+E")
        d.frames(3)
        d.window(name)
        d.screenshot("export-settings")
        d.click("Output templates", name)
        require(a.export_ui.draft is not None, "Template editor absent")
        maps = a.export_ui.draft["maps"]
        count = len(maps)
        for button, delta in (
            ("Add output", 1),
            ("Duplicate output", 2),
            ("Remove output", 1),
            ("Remove output", 0),
        ):
            d.click(button)
            require(len(maps) == count + delta, button)
        d.screenshot("template")
        d.click("List of exports", name)
        d.click("Export settings", name)
        d.click("Save settings", name)
        require(a.engine.export_settings, "Settings missing")
        manifest = a._export_manifest()
        expected = {Path(entry.path).resolve() for entry in manifest.entries}
        require(
            expected and all(path.is_relative_to(d.out) for path in expected),
            "Unsafe destination",
        )
        require(
            not any(path.exists() for path in expected), "Save settings exported files"
        )
        d.click("Export", name)
        require(expected == set((d.out / "maps").glob("*")), str(a.export_results))
        for entry in manifest.entries:
            with Image.open(entry.path) as image:
                require(image.size == (entry.resolution,) * 2, entry.path)
                image.verify()
        d.screenshot("export-results")
        d.click("Cancel", name)
        require(name not in d.windows, "Export stayed open")


def wait_save(d):
    deadline = time.monotonic() + 30
    while d.app._save_job is not None:
        require(time.monotonic() < deadline, "Save timed out")
        d.frames()
    d.frames(2)


def persistence(d):
    a, e = d.app, d.app.engine
    with d.case("protect-edits"):
        d.command("layer.add_paint")
        count = len(e.all_layers())
        d.command("file.quit")
        d.window("Unsaved Changes")
        d.click("Cancel", "Unsaved Changes")
        require(e.modified and len(e.all_layers()) == count, "Quit cancel lost edits")
        d.key("Ctrl+N")
        d.frames(3)
        d.click("OK", "New Project")
        d.window("Replace Project")
        d.click("Cancel", "Replace Project")
        require(e.modified and len(e.all_layers()) == count, "Replacement lost edits")
    with d.case("save-reopen"):
        path = d.out / "roundtrip.strata"
        a.project_path = str(path)
        layers = [(lay.pid, lay.name) for lay in e.all_layers()]
        settings = e.export_settings
        d.key("Ctrl+S")
        wait_save(d)
        require(path.is_file() and not e.modified, "Background save")
        with zipfile.ZipFile(path) as archive:
            packed = archive.read("data.npz")
        with np.load(io.BytesIO(packed), allow_pickle=False) as legacy:
            fast = archivecodec.decode_npz(packed, retain=False)
            require(
                list(fast) == legacy.files
                and all(np.array_equal(fast[k], legacy[k]) and fast[k].dtype == legacy[k].dtype for k in fast),
                "Saved project data is not a standard npz",
            )
        previous = e.mesh
        a._on_drop(a.window, [str(path)])
        d.frames(6)
        require(
            e.mesh is not previous
            and layers == [(lay.pid, lay.name) for lay in e.all_layers()],
            "Layer identity changed",
        )
        require(e.export_settings == settings, "Export settings changed")
    with d.case("autosave"):
        d.command("layer.add_paint")
        d.command("file.autosave")
        wait_save(d)
        d.command("file.recover")
        d.window("Recover Project")
        require(a.project_ui.records, "Snapshot absent")
        d.click("Close##recovery")
    with d.case("save-error"):
        original = a.project_path
        try:
            a.project_path = str(d.out / "roundtrip.strata" / "invalid.strata")
            d.key("Ctrl+S")
            wait_save(d)
            d.window("Project Save Failed")
            require(
                "not a folder" in a._save_failure[1], "Unclear save error message"
            )
            d.click("OK", "Project Save Failed")
            require(
                e.modified and a._save_failure is None, "Lost work after save error"
            )
        finally:
            a.project_path = original


def close_project(d):
    with d.case("close-project"):
        d.key("Ctrl+F4")
        d.frames(3)
        d.window("Close Project")
        d.screenshot("before-close")
        d.click("Close", "Close Project")
        require(d.app.engine.comp is None, "Close failed")
        d.window("##welcome")
