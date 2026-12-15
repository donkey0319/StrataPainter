"""Context-dependent controls on a fresh project with a single paint layer."""

import os
from pathlib import Path
from unittest.mock import patch

from imgui_bundle import imgui as ui
from strata.ui.theme import ICON
from .driver import require


def editors(d):
    a, e = d.app, d.app.engine
    a._new_project("Rounded Cube", 128)
    d.command("win.reset")
    d.frames(6)
    with d.case("row-context", True):
        d.drag(d.point("##row", "Layer Stack", 0.52), button=1)
        d.window("##ctx")
        d.click("Rename")
        d.io.add_input_characters_utf8("Copper Ω")
        d.frames(2)
        d.key("Enter")
        require(e.layer.name == "Copper Ω", "Rename did not commit")
        for icon, visible in ((ICON.eye, False), (ICON.eye_off, True)):
            d.click(icon, "Layer Stack")
            require(e.layer.visible == visible, "Visibility toggle")
        d.click(ICON.mask, "Layer Stack")
        d.window("##mask_pop")
        d.click(a.reg["layer.mask_white"].name)
        d.click("##mask", "Layer Stack")
        require(e.brush.target == 1, "Mask thumbnail")
        d.click("##content", "Layer Stack")
        require(e.brush.target == 0, "Content thumbnail")
        d.click(ICON.smart, "Layer Stack")
        d.window("##smart_pop")
        d.key("Escape")
    with d.case("row-blend"):
        label = next(
            (
                label
                for label, win, _ in d.items
                if "Layer Stack" in win and label.endswith(" 100")
            ),
            None,
        )
        require(label, "No blend selector")
        d.click(label, "Layer Stack")
        d.window("##blend")
        d.select_next("Blend")
        require(e.layer.blend == 1, "Blend selection")
        d.click("Opacity", fraction=0.25)
        require(0.1 < e.layer.opacity < 0.6, "Opacity slider")
        d.key("Escape")
    with d.case("incomplete-replay"):
        # ImGui auto-sizes this window from the previous progress frame.
        a.import_ui.progress(0.25)
        a.import_ui.last_frame = 0
        a.import_ui.progress(0.5)
        d.window("Import replay progress")
        e.import_state = dict(status="paused", next=0, tasks=[{}], dabs=0)
        try:
            d.frames(4)
            d.window("Incomplete Painter import")
            d.click("Discard remaining replay")
            require(e.import_state is None, "Replay not discarded")
        finally:
            e.import_state = None
    with d.case("mesh-checkpoint"):
        revision = a.project_ui.mesh_revision
        d.command("file.reimport_mesh")
        with patch.object(a, "_ask_mesh", return_value=str(d.out / "normalized.obj")):
            d.click("Choose revised mesh")
        require(revision.mesh is not None, revision.error)
        for action in ("Revise mapping", "Commit mesh revision"):
            d.click("Stage mesh revision")
            require(revision.prepared is not None, revision.error)
            d.screenshot("mesh-comparison")
            d.click(action)
            require(revision.prepared is None, revision.error)
        require(
            e.reimport_checkpoint and Path(e.reimport_checkpoint).is_file(),
            revision.error,
        )
        d.states()
        revised = e.mesh
        d.command("file.restore_mesh_checkpoint")
        require(e.mesh is not revised and e.modified, "Checkpoint restore")
    surface_objects(d)


def surface_objects(d):
    a, e = d.app, d.app.engine
    editor = a.authored_ui
    d.command("layer.authored")
    name = "Paths, ribbons and text"
    # Keep the editor clear of the UV viewport during point placement.
    ui.set_window_pos(name, ui.ImVec2(35, 65))
    d.frames(4)
    font = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / "arial.ttf"
    with d.case("text-label", True):
        require(font.is_file(), "Fixture font unavailable")
        editor.font = str(font)
        d.click("New text label", name)
        require(e.layer.authored and e.layer.authored["kind"] == "text", a.status)
        d.click("Text size", name, 0.25)
        require(e.layer.authored["size"] > 0.15, "Font size")
    for kind in ("path", "ribbon", "region"):
        with d.case("surface-" + kind, True):
            d.click("New " + kind, name)
            x, y, w, h = a.uv_rect
            for uv in ((0.40, 0.66), (0.55, 0.67), (0.50, 0.83)):
                u, v = a._uv_input()[1].pixel(uv)
                d.drag((x + float(u), y + h - float(v)))
            require(len(editor.points) == 3, "Missed UV placement")
            d.click("Create object", name)
            require(e.layer.authored and e.layer.authored["kind"] == kind, a.status)
            if kind == "ribbon":
                d.click("Whole motifs per segment", name)
                require(e.layer.authored["fit"], "Ribbon fit")
            if kind == "region":
                d.click("Duplicate as outline", name)
                require(e.layer.authored["kind"] == "path", "Outline missing")
        editor.capturing = None
    editor.open = False
    d.frames(3)
