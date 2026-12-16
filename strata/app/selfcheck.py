"""Windowless self-check for packaged builds: `Strata --self-check REPORT`.

Imports every `strata` module and confirms the data files the build must carry,
then writes a plain-text report and returns an exit code. It opens no window and
needs no OpenGL, so release CI can run it on every platform right after
PyInstaller to catch missing hidden imports or data before a build ships.
"""

from __future__ import annotations

import importlib
import pkgutil
import traceback
from pathlib import Path

# Run inside external Blender (they import bpy); shipped as readable source data.
BLENDER_SCRIPTS = (
    "output/blender_delivery.py",
    "output/bundleio.py",
    "geometry/unwrap_worker.py",
    "geometry/blender_worker.py",
)  # keep in step with the datas list in packaging/strata.spec
EXTERNAL_MODULES = {"strata." + name[:-3].replace("/", ".") for name in BLENDER_SCRIPTS}
# Native packages the window needs at runtime; PyInstaller cannot infer all of them.
# Fonts loaded by path in strata/ui/theme.py and strata/ui/chat_text.py.
UI_FONTS = (
    "Roboto/Roboto-Regular.ttf",
    "Roboto/Roboto-Bold.ttf",
    "Roboto/Roboto-RegularItalic.ttf",
    "Roboto/Roboto-BoldItalic.ttf",
    "Font_Awesome_6_Free-Solid-900.otf",
    "latex/latinmodern-math.clm1",
    "latex/latinmodern-math.otf",
)
RUNTIME_PACKAGES = ("moderngl", "glcontext", "glfw", "imgui_bundle", "OpenGL", "numpy", "PIL")


def run(report: str | None) -> int:
    import strata

    lines: list[str] = []
    failures = 0
    package_dir = Path(strata.__file__).parent

    def record(ok: bool, what: str, detail: str = "") -> None:
        nonlocal failures
        failures += not ok
        lines.append(f"{'PASS' if ok else 'FAIL'} {what}" + (f"\n{detail}" if detail else ""))

    names = sorted(m.name for m in pkgutil.walk_packages(strata.__path__, "strata."))
    record(len(names) > 50, f"discovered {len(names)} strata modules")
    for name in names:
        if name in EXTERNAL_MODULES:
            continue
        try:
            importlib.import_module(name)
        except Exception:
            record(False, f"import {name}", traceback.format_exc())
    for name in RUNTIME_PACKAGES:
        try:
            importlib.import_module(name)
            record(True, f"import {name}")
        except Exception:
            record(False, f"import {name}", traceback.format_exc())
    for name in BLENDER_SCRIPTS:
        record((package_dir / name).is_file(), f"data strata/{name}")
    try:
        import imgui_bundle

        # Probe exact paths: macOS .app bundles keep data behind directory
        # symlinks, which a recursive glob would not follow.
        fonts = Path(imgui_bundle.__file__).parent / "assets" / "fonts"
        for name in UI_FONTS:
            record((fonts / name).is_file(), f"data imgui_bundle/assets/fonts/{name}")
    except Exception:
        record(False, "data imgui_bundle fonts", traceback.format_exc())

    lines.append(f"SELF-CHECK {'FAILED' if failures else 'PASSED'} ({failures} failure(s))")
    text = "\n".join(lines) + "\n"
    if report:
        Path(report).write_text(text, encoding="utf-8")
    else:
        print(text, end="")
    return 1 if failures else 0
