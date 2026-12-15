"""App: texture export template, manifest and options."""
from __future__ import annotations

import copy
import json
import os
from imgui_bundle import imgui
from ..output import exporter as texture_exporter
from ..ui.theme import V2
try:
    from imgui_bundle import portable_file_dialogs as pfd
except Exception:  # pragma: no cover
    pfd = None
from .common import _tip


class ExportDialogMixin:
    def _export_template(self):
        return self.export_custom_template or texture_exporter.OUTPUT_TEMPLATES[self.export_templates[self.export_preset]]

    def _export_manifest(self, template=None, overrides=None):
        if self.export_set_identity != id(self.engine.mesh):
            self.export_sets = {i: True for i in range(len(self.engine.sets))}
            self.export_set_identity = id(self.engine.mesh)
        if template is None:
            template = self.export_custom_template or self.export_templates[self.export_preset]
        return texture_exporter.build_export_manifest(
            self.engine, self.export_dir, template=template, file_format=self.export_format or None,
            depth=self.export_depth or None, size=self.export_size, padding=self.export_padding,
            dilation=self.export_dilation, texture_sets=[i for i, on in self.export_sets.items() if on],
            project=self.export_name or None, overrides=self.export_overrides if overrides is None else overrides)

    def _export_files(self, manifest=None):
        manifest = manifest or self._export_manifest()
        return [(os.path.basename(e.path), f"{e.set_name} | {e.format.upper()} {e.depth} | {e.resolution} x {e.resolution}")
                for e in manifest.entries]

    def _export_options(self):
        """Export UI only; evaluation and naming live in the shared manifest."""
        s = self.ui_scale
        changed, choice = imgui.combo("Output template", self.export_preset, self.export_templates)
        if changed:
            self.export_preset, self.export_custom_template = choice, None
            self.export_template_json, self.export_overrides = "", {}
        if self.export_custom_template is not None:
            imgui.text_disabled("Custom: " + self.export_custom_template.get("name", "Unnamed"))
        _, self.export_name = imgui.input_text("Project name token", self.export_name)
        _tip("Replaces $project in templates that use it. Texture set names keep multiset outputs distinct.")
        _, self.export_dir = imgui.input_text("Folder", self.export_dir)
        imgui.same_line()
        if imgui.button("Browse") and pfd is not None:
            p = pfd.select_folder("Export folder", self.export_dir).result()
            if p:
                self.export_dir = p
        formats = [""] + list(texture_exporter.FORMATS)
        _, v = imgui.combo("File format", formats.index(self.export_format), ["Based on template"] + formats[1:])
        self.export_format = formats[v]
        depths = [""] + sorted({d for values in texture_exporter.FORMATS.values() for d in values})
        _, v = imgui.combo("Bit depth", depths.index(self.export_depth), ["Based on template"] + depths[1:])
        self.export_depth = depths[v]
        sizes = texture_exporter.SIZES
        _, v = imgui.combo("Output size", sizes.index(self.export_size), ["Texture set size"] + [str(n) for n in sizes[1:]])
        self.export_size = sizes[v]
        _, v = imgui.combo("Padding", texture_exporter.PADDING.index(self.export_padding), texture_exporter.PADDING)
        self.export_padding = texture_exporter.PADDING[v]
        if self.export_padding not in ("none", "infinite"):
            _, self.export_dilation = imgui.slider_int("Dilation (px)", self.export_dilation, 0, 128)
        # Reset per-project selections even when the user has deselected all sets.
        if self.export_set_identity != id(self.engine.mesh):
            self.export_sets = {i: True for i in range(len(self.engine.sets))}
            self.export_set_identity = id(self.engine.mesh)
        if imgui.collapsing_header("Texture sets"):
            for i, ts in enumerate(self.engine.sets):
                _, self.export_sets[i] = imgui.checkbox(f"{ts.name} ({ts.res})##export-set{i}", self.export_sets.get(i, True))
        if imgui.collapsing_header("Output maps"):
            for i, m in enumerate(self._export_template().get("maps", [])):
                name = m.get("name", f"Unnamed {i}")
                ov = self.export_overrides.setdefault(name, {})
                _, enabled = imgui.checkbox(f"{name}##export-map{i}", ov.get("enabled", m.get("enabled", True)))
                ov["enabled"] = enabled
                fmts = [""] + list(texture_exporter.FORMATS)
                current = ov.get("format", "")
                _, fv = imgui.combo(f"Format##export-map-fmt{i}", fmts.index(current), ["Template / global"] + fmts[1:])
                ov["format"] = fmts[fv]
                current = ov.get("depth", "")
                _, dv = imgui.combo(f"Depth##export-map-depth{i}", depths.index(current), ["Template / global"] + depths[1:])
                ov["depth"] = depths[dv]
        if imgui.collapsing_header("Template editor"):
            if not self.export_template_json:
                self.export_template_json = json.dumps(self._export_template(), indent=2)
            imgui.text_disabled("Edit map names, channel packing and defaults. Apply to update the preview.")
            _, self.export_template_json = imgui.input_text_multiline(
                "##export-template-json", self.export_template_json, V2(600 * s, 180 * s))
            if imgui.button("Apply template"):
                try:
                    candidate = json.loads(self.export_template_json)
                    # A manifest validates the editable template before accepting it.
                    self._export_manifest(template=candidate, overrides={})
                    self.export_custom_template, self.export_overrides = candidate, {}
                except Exception as ex:
                    self.msg(f"Template not applied: {ex}")
            imgui.same_line()
            if imgui.button("Load JSON...") and pfd is not None:
                paths = pfd.open_file("Load export template", "", ["JSON template", "*.json"]).result()
                if paths:
                    try:
                        candidate = texture_exporter.load_template(paths[0])
                        self._export_manifest(template=candidate, overrides={})
                        self.export_custom_template, self.export_overrides = candidate, {}
                        self.export_template_json = json.dumps(candidate, indent=2)
                    except Exception as ex:
                        self.msg(f"Template not loaded: {ex}")
            imgui.same_line()
            if imgui.button("Save JSON...") and pfd is not None:
                path = pfd.save_file("Save export template", "template.json", ["JSON template", "*.json"]).result()
                if path:
                    try:
                        template = copy.deepcopy(self._export_template())
                        for m in template["maps"]:
                            m.update({k: v for k, v in self.export_overrides.get(m["name"], {}).items() if v != ""})
                        texture_exporter.save_template(template, path)
                    except Exception as ex:
                        self.msg(f"Template not saved: {ex}")
