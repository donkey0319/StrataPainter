"""Multi-set bake inputs, tile diagnostics and authored ribbon controls."""

import os
from pathlib import Path

from imgui_bundle import imgui as ui
from strata.ui.theme import ICON

from .driver import require


def advanced(d, mesh, image, pick):
    a, e = d.app, d.app.engine
    a._new_project("Sphere + Torus (2 texture sets)", 128)
    d.command("win.reset")
    d.frames(5)
    with d.case("texture-set-context"):
        target = e.sets[1]
        label = f"{ICON.box}  {target.name}##ts1"
        for action in (
            "Isolate this texture set",
            "Hide all texture sets",
            "Show all texture sets",
        ):
            d.drag(d.point(label, "Texture Set List"), button=1)
            d.click(action)
            if action.startswith("Isolate"):
                require(a.isolate and e.ts is target, "Context isolation")
            else:
                require(
                    not a.isolate
                    and all(ts.visible == action.startswith("Show") for ts in e.sets),
                    action,
                )
    with d.case("bake-all-dialog"):
        d.command("file.bake")
        d.click("Bake every texture set", "Bake Mesh Maps")
        require(not a.bake_all, "Single set mode")
        d.click("Bake every texture set", "Bake Mesh Maps")
        require(a.bake_all, "All sets mode")
        d.click("Cancel", "Bake Mesh Maps")
    d.command("mode.bake")
    ui.set_window_focus("Properties")
    d.frames(5)
    with d.case("bake-sources"):
        pick.return_value.result.return_value = [str(mesh)]
        d.press("Apply these settings to all sets")
        require(a.bake_ui.same_settings, "Shared settings")
        d.press("Bake every texture set")
        require(not a.bake_all, "Set scope")
        d.reveal("High/low pairing")
        d.select_next("High/low pairing")
        require(a.bake_settings.pairing == "name", "Name pairing")
        for label in ("Low name suffix", "High name suffix"):
            d.reveal(label)
        d.press("Choose projection cage...")
        require(a.bake_settings.cage_path == str(mesh), "Cage selection")
        d.press("Clear projection cage")
        require(not a.bake_settings.cage_path, "Cage removal")
        d.press("Add high-poly source...")
        require(str(mesh) in a.bake_settings.high_poly, "High-poly file")
        d.press("Remove", "##bake_workspace")
        require(not a.bake_settings.high_poly, "Source removal")
    a.bake_all = True
    a.bake_ui.same_settings = False
    a._new_project("Rounded Cube", 128)
    d.command("mode.bake")
    d.frames(5)
    original = e.brush.enabled[:]
    for kind, index in (("ray", 4), ("distance", 3)):
        with d.case("bake-" + kind):
            d.press("Bind " + kind + " correction")
            require(
                getattr(e.ts.bake_settings, kind + "_correction_pid") == e.layer.pid,
                a.status,
            )
            d.press("Paint " + kind + " correction")
            d.screenshot("paint-" + kind)
            require(e.brush.enabled[index] and sum(e.brush.enabled) == 1, kind)
            d.press("Clear " + kind + " correction")
            require(not getattr(e.ts.bake_settings, kind + "_correction_pid"), kind)
    e.brush.enabled = original
    with d.case("external-map"):
        pick.return_value.result.return_value = [str(image)]
        d.press("Assign external mesh map...")
        require("ao" in e.ts.bake_settings.external_maps, a.status)
        d.press("Clear external map and rebake")
        d.frames(4)
        require("ao" not in e.ts.bake_settings.external_maps, "AO retained")
    d.command("mode.paint")
    with d.case("tile-sequence", True):
        d.command("layer.add_fill")
        d.command("view.material_tiles")
        d.click("Enable material tiles")
        require(e.ts.tiles is not None, a.tiles_ui.error)
        d.click("Tile image path")
        d.io.add_input_characters_utf8(str(image))
        d.frames(2)
        d.click("Assign tile image")
        require("C" in e.ts.tiles.sequences.get(e.layer.pid, {}), a.tiles_ui.error)
        d.click("Remove channel sequence")
        require(
            "C" not in e.ts.tiles.sequences.get(e.layer.pid, {}), "Sequence remained"
        )
    a.tiles_ui.open = False
    d.frames(3)
    with d.case("projection-diagnostics", True):
        d.command("mode.bake")
        d.reveal("Bake supersampling")
        d.select_next("Bake supersampling")
        d.press("Bake mesh maps")
        d.frames(5)
        require(e.ts.bake_settings.supersampling == 2, a.status)
        d.reveal("Projection diagnostic tile")
        require(a.bake_ui.diagnostic_tile == 0, "Wrong tile")
    d.command("mode.paint")
    ribbon(d, image, pick)


def ribbon(d, image, pick):
    a, e = d.app, d.app.engine
    a._new_project("Rounded Cube", 128)
    layer = e.add_authored_path([(0.40, 0.66), (0.55, 0.67), (0.50, 0.83)], "ribbon")
    a.authored_ui.font = str(
        Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / "arial.ttf"
    )
    d.command("layer.authored")
    with d.case("ribbon-caption", True):
        d.press("Use selected font on ribbon")
        require(layer.authored.get("font"), a.status)
        d.press("Caption")
        d.io.add_input_characters_utf8("Test")
        d.frames(3)
        require("Test" in layer.authored["text"], "Caption edit")
        d.press("Stretch to ribbon")
        require(not layer.authored["stretch"], "Stretch toggle")
        d.reveal("Caption alignment")
        d.select_next("Caption alignment")
        require(layer.authored["align"] == "center", "Caption alignment")
        d.press("Remove caption")
        require(not layer.authored.get("font"), "Caption removal")
    with d.case("ribbon-artwork"):
        pick.return_value.result.return_value = [str(image)]
        for key in ("start_image", "end_image", "corner_image"):
            d.press(key.replace("_", " ").title() + "...")
            require(layer.authored.get(key) == str(image), a.status)
            d.press("Clear##" + key)
            require(not layer.authored.get(key), "Ribbon image remained")
    a.authored_ui.open = False
    d.frames(3)
