"""Exercise dependent brush, material, channel and effect editors."""

from unittest.mock import patch

from imgui_bundle import imgui as ui

from strata.material.presets import SMART_MASKS
from strata.stack.layers import CONTENT_EFFECTS
from .driver import require


def focus(d, query):
    d.app.prop_filter = query
    ui.set_window_focus("Properties")
    d.frames(5)


def properties(d, image, pick):
    a, e = d.app, d.app.engine
    a._new_project("Rounded Cube", 128)
    d.command("win.reset")
    d.frames(5)
    with d.case("history-jump"):
        d.command("layer.add_paint")
        d.command("layer.add_fill")
        d.command("win.History")
        d.click(d.matching("##u0", "History"))
        require(len(e.undo_stack) == 1, "History backward")
        d.click(d.matching("##r0", "History"))
        require(len(e.undo_stack) == 2, "History forward")
    if a.show["History"]:
        d.command("win.History")
    with d.case("environment-reset"):
        e.set_environment(str(image))
        d.command("win.Display Settings")
        d.press("Use studio environment")
        require(not e.renderer.env_path, "Studio reset")
    if a.show["Display Settings"]:
        d.command("win.Display Settings")
    with d.case("blending"):
        focus(d, "Channel blending")
        d.select_next("##blend_C")
        require(e.layer.chan_blend[0] == 0, "Channel blend inheritance")
        d.click("##opacity_C", fraction=0.35)
        require(0.2 < e.layer.chan_opacity[0] < 0.5, "Channel opacity")
    with d.case("bitmap-selection"):
        a.material_ui.import_resources([str(image)])
        focus(d, "Bitmap maps")
        d.press("##resource_C")
        d.click(d.matching("##resource_C_"))
        require(e.layer.maps.get("C") == str(image), a.status)
        # Only the panel sees managed mode. No OCIO conversion is claimed.
        draw = a.material_ui.bitmap_slots

        def managed(layer):
            with patch.object(e.color, "managed", True):
                draw(layer)

        with (
            patch.object(a.material_ui, "bitmap_slots", managed),
            patch.object(e, "set_resource_color_space") as assign,
        ):
            d.frames(3)
            d.reveal("Color interpretation##C")
            d.select_next("Color interpretation##C")
            require(
                assign.call_args and assign.call_args.args == (str(image), "srgb"),
                "Interpretation dispatch",
            )
    with d.case("resource-record"):
        e.save(str(d.out / "resources.strata"))
        d.command("file.resources")
        d.click(d.matching("##resource0"))
        require(a.project_ui.selected_resource == 0, "Resource selection")
        d.click("Close##resources")
    d.command("layer.add_paint")
    b = e.brush
    with d.case("radial"):
        b.symmetry = 2
        focus(d, "Brush")
        d.press("##radial", fraction=0.7)
        require(b.radial_count > 15, "Radial copies")
    b.symmetry = 0
    with d.case("stencil-image"):
        focus(d, "Stencil")
        pick.return_value.result.return_value = [str(image)]
        d.press("Load...", "Properties")
        require(b.stencil == str(image), a.status)
        d.press("##ign")
        require(not b.stencil_enabled, "Stencil bypass")
        d.press("Clear##st")
        require(not b.stencil, "Clear stencil")
    with d.case("brush-map-clear"):
        b.maps = {"C": str(image)}
        focus(d, "Material (brush)")
        d.reveal("Replace...", "Properties")
        d.drag(d.point("Replace...", "Properties"), button=1)
        d.click("Clear map")
        require("C" not in b.maps, "Brush map still assigned")
    b.maps = {}
    effects(d)
    a.prop_filter = ""


def effects(d):
    a, e = d.app, d.app.engine
    with d.case("effect-context"):
        a._new_project("Rounded Cube", 128)
        d.frames(6)
        d.drag(d.point("##row", "Layer Stack"), button=1)
        d.move(*d.point("Add effect"))
        d.frames(24)
        kind = CONTENT_EFFECTS[0]
        d.click(kind.replace("_", " ").title())
        require(e.layer.effects and e.layer.effects[0].kind == kind, "Add from submenu")
        d.drag(d.point(d.matching("##effect_row")), button=1)
        d.click("Duplicate")
        require(len(e.layer.effects) == 2, "Duplicate effect")
        d.drag(d.point("##row", "Layer Stack"), button=1)
        d.move(*d.point("Mask generator"))
        d.frames(24)
        d.click("None")
        require(e.layer.gen.kind == 0, "Disable generator")
    with d.case("recipe-search"):
        focus(d, "Mask effects")
        d.press("##recipe")
        name = next(iter(SMART_MASKS))
        d.click("Search")
        d.io.add_input_characters_utf8(name)
        d.frames(4)
        d.click(name)
        require(e.layer.mask_effects, "Recipe not applied")
    with d.case("graph-stops"):
        d.command("layer.add_paint")
        graph = editor(d, "graph", False)
        nodes = graph.params["graph"]["nodes"]
        for node in nodes:
            title = node["id"] + " (" + node["op"] + ")"
            d.press(title, fraction=0.15)

        def stops():
            return graph.params["graph"]["nodes"][-1]["params"]["stops"]

        before = len(stops())
        d.press("Add gradient stop")
        require(len(stops()) == before + 1, "Add gradient stop")
        d.press("Remove last gradient stop")
        require(len(stops()) == before, "Remove gradient stop")
    with d.case("id-colors"):
        d.command("layer.add_paint")
        effect = editor(d, "color_select", True)
        d.press("Add ID color")
        require(effect.params["colors"], "Missing ID color")
        d.press("Remove##id_0")
        require(not effect.params["colors"], "ID color remained")
    with d.case("anchor-selection"):
        anchor = e.add_effect("anchor", mask=False, name="Mask source")
        d.command("layer.add_paint")
        effect = editor(d, "anchor", True)
        d.press("##anchor_source")
        d.click(d.matching("##" + anchor.pid))
        require(effect.params["source_pid"] == anchor.pid, "Anchor binding")


def editor(d, kind, mask):
    a, e = d.app, d.app.engine
    effect = e.add_effect(kind, mask=mask)
    a.effects_ui.selected[(e.layer.pid, mask)] = effect.pid
    focus(d, "Mask effects" if mask else "Content effects")
    return effect
