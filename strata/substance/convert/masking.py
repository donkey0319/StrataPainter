"""Converter: mask stacks (blend, fills, anchor references, filters)."""
from __future__ import annotations

import copy
from ...stack.layers import Effect, Layer, _uid as _uid_next, renew_persistent_ids
from ..hbo import HObj, text, val
from .model import CH_TO_STRATA, BM_DISABLE, BM_REPLACE, BM_NORMAL, BM_PASSTHRU, TO_STRATA_BLEND, S_NORMAL, _clamp, _bits, _num, name_of, proc_name, tweaks, _tw, baked_map, ImportedLayer, MaskBuild, cached_image
from .maskgen import _mesh_map, _gen_effect, classify_mask_procedural, mask_editor_effects, mask_builder_effects, _strongest
from .procedural import _projection, _uv_scale
from .procedural import _levels_params


class MaskingMixin:
    # --------------------------------------------------------------- masks
    def _apply_mask(self, il: ImportedLayer, L: HObj, path):
        mb = self.mask(L, path, il.layer.seed)
        if mb is None or mb.trivial:
            return
        lay = il.layer
        if mb.painted or mb.base < 0.999:
            lay.has_mask = True
            il.mask_fill = float(mb.base)
            il.mask_jobs = list(mb.jobs)
        lay.mask_effects = list(mb.effects)

    def mask(self, L: HObj, path, seed=0.0) -> MaskBuild | None:
        acts = L.get("maskActions")
        if not isinstance(acts, HObj) or not bool(val(L.get("maskEnabled"), True)):
            return None
        mb = MaskBuild(base=1.0 if int(val(L.get("maskInitial"), 1)) == 1 else 0.0)
        self.mask_actions(acts, mb, path, seed)
        return mb

    def mask_actions(self, acts: HObj, mb: MaskBuild, path, seed=0.0):
        for a in acts.get("items") or []:
            if not isinstance(a, HObj) or not bool(val(a.get("enabled"), True)):
                continue
            t = a.type
            mode, op = self._mask_blend(a)
            if t == "DataActionGroup":
                if mode not in (BM_PASSTHRU, BM_NORMAL) or op < 0.99:
                    self.notes.add("Blended effect groups inside masks were flattened", path.split("/")[-1])
                self.mask_actions(a.get("subStack"), mb, path, seed)
            elif t == "DataActionFill":
                self._mask_fill(a, mb, mode, op, path, seed)
            elif t == "DataActionFilterLevels":
                mb.effects.append(Effect(kind="levels", params=_levels_params(a.get("levels")), name="Levels"))
            elif t in ("DataActionPaint", "DataActionEraser"):
                job = self._paint_job(a, erase=(t == "DataActionEraser"))
                if job is not None:
                    if mb.effects:
                        self.notes.add("Mask paint above other mask effects was placed under them",
                                       path.split("/")[-1])
                    mb.painted = True
                    mb.jobs.append(job)
            elif t == "DataActionFilterProcedural":
                self._mask_filter(a, mb, mode, op, path)
            elif t == "DataActionAnchor":
                uid = val(a.get("uid"))
                if uid is not None:
                    self.mask_anchors[uid] = (copy.deepcopy(mb.effects), mb.base, mb.painted, seed,
                                              text(a.get("label")) or "mask")
            elif t == "DataActionSmudge":
                self.notes.add("Smudge strokes were skipped", path.split("/")[-1])
            elif t == "DataActionDecal":
                self.notes.add("Projected decals were skipped", path.split("/")[-1])
            else:
                self.notes.add("Skipped unsupported mask effects", t)

    def _mask_blend(self, a: HObj):
        mode, op = BM_NORMAL, 1.0
        for b in a.get("perChannelBlending") or []:
            if isinstance(b, HObj):
                mode = int(val(b.get("blendingMode"), BM_NORMAL))
                op = _clamp(float(val(b.get("opacity"), 1.0)))
                break
        return mode, op

    def _mask_fill(self, a: HObj, mb: MaskBuild, mode, op, path, seed=0.0):
        if mode == BM_DISABLE or op <= 0.001:
            return
        blend = TO_STRATA_BLEND.get(mode, S_NORMAL)
        replaces = mode in (BM_NORMAL, BM_REPLACE, BM_PASSTHRU) and op >= 0.99
        uvs = _uv_scale(a)
        proj = _projection(a)
        label = path.split("/")[-1]
        for s in a.get("sources") or []:
            if not isinstance(s, HObj):
                continue
            if s.type == "DataSourceUniform":
                v = val(s.get("color"))
                v = float(v[0]) if isinstance(v, list) else float(v or 0)
                if not mb.effects and not mb.painted and replaces:
                    mb.base = v
                else:
                    mb.effects.append(Effect(kind="fill", blend=blend, opacity=op, params={"value": v},
                                             name="Uniform"))
            elif s.type == "DataSourceProcedural" and isinstance(s.get("procedural"), HObj):
                proc = s["procedural"]
                n = proc_name(proc).lower()
                if n in ("mg_mask_editor", "maskeditor", "mg_mask_builder", "mask_builder"):
                    editor = mask_editor_effects if "editor" in n else mask_builder_effects
                    fx = editor(tweaks(proc), "Mask editor" if "editor" in n else "Mask builder")
                    if len(fx) == 1:
                        continue                           # all terms off: contributes black
                    if replaces:
                        if not mb.effects and not mb.painted and mb.base <= 0.001:
                            fx = fx[1:]                    # already black: no need to reset
                        mb.effects += fx
                    else:
                        main = _strongest(fx)
                        if main is not None:
                            main.blend, main.opacity = blend, op * main.opacity
                            mb.effects.append(main)
                        self.notes.add("Blended mask editors were reduced to their main term", label)
                    continue
                g, how = classify_mask_procedural(proc, uvs)
                if how in ("texture", "pattern", "unknown generator"):
                    self.notes.add("Mask textures shown with Strata's noise generators", proc_name(proc))
                mb.effects.append(_gen_effect(g, blend, op, proc_name(proc) or "Generator"))
            elif s.type == "DataSourceBitmap":
                bmp = s.get("bitmap")
                url = text(bmp.get("urlToBitmapRes")) if isinstance(bmp, HObj) else ""
                path_img = None
                try:
                    path_img = cached_image(self.spf, url)
                except Exception:
                    path_img = None
                if path_img is not None:
                    mb.effects.append(Effect(kind="fill", blend=blend, opacity=op,
                                             params={"value": 1.0, "map": path_img, "proj": proj},
                                             name=name_of(url) or "Bitmap"))
                    continue
                bk = baked_map(url)
                if bk is not None:
                    mb.effects.append(_mesh_map(bk[1], blend, op, name_of(url)))
                else:
                    self.notes.add("Mask bitmaps that aren't embedded in the file were left out", name_of(url))
            elif s.type == "DataSourceReference":
                self._mask_reference(s, mb, blend, op, label, replaces, seed)
            else:
                self.notes.add("Skipped unsupported mask sources", s.type)

    def _mask_reference(self, s: HObj, mb: MaskBuild, blend, op, label, replaces=True, seed=0.0):
        ref = s.get("reference")
        src = val(ref.get("source")) if isinstance(ref, HObj) else None
        lv = _levels_params(s.get("levels"))
        has_lv = lv["in_lo"] > 0.001 or lv["in_hi"] < 0.999 or lv["out_lo"] > 0.001 or lv["out_hi"] < 0.999
        if src in self.mask_anchors:
            # an anchor inside another mask: Strata rebuilds that mask here, same effects and noise
            fx, base, painted, src_seed, nm = self.mask_anchors[src]
            fx = copy.deepcopy(fx)
            renew_persistent_ids(Layer("Referenced mask", mask_effects=fx))
            for e in fx:
                e.uid = _uid_next()
                if e.kind == "generator":
                    e.params["gen"].seed += src_seed - seed
            if painted:
                self.notes.add("Painted masks referenced through anchors were left out", nm)
            if replaces:
                mb.effects.append(Effect(kind="fill", params={"value": base}, name=f"{nm}: start"))
                mb.effects += fx
            else:
                main = _strongest(fx)
                if main is None:
                    main = Effect(kind="fill", params={"value": base})
                main.blend, main.opacity = blend, op * main.opacity
                mb.effects.append(main)
                self.notes.add("Blended references to mask anchors were reduced to their main term", label)
            if has_lv:
                mb.effects.append(Effect(kind="levels", params=lv, name=f"Anchor levels: {nm}"))
            return
        nm = self.anchors.get(src)
        if nm is None:
            self.notes.add("References to anchors Strata couldn't find were left out", label)
            return
        ch = 3
        for b in (ref.get("bindings") or []) if isinstance(ref, HObj) else []:
            if isinstance(b, HObj):
                bits = _bits(b.get("source"))
                ch = next((i for bit, i in CH_TO_STRATA if bits & bit), 3)
                break
        mb.effects.append(Effect(kind="anchor", blend=blend, opacity=op, params={"source": nm, "channel": ch},
                                 name=f"Anchor: {nm}"))
        if has_lv:
            mb.effects.append(Effect(kind="levels", params=lv, name=f"Anchor levels: {nm}"))

    def _mask_filter(self, a: HObj, mb: MaskBuild, mode, op, path):
        proc = a.get("procedural")
        n = proc_name(proc).lower()
        tw = tweaks(proc)
        if n in ("blur", "fx_blur", "blur_grayscale"):
            r = _num(_tw(tw, "blur_intensity", "Intensity", "intensity"), 0.2)
            mb.effects.append(Effect(kind="blur", opacity=op, params={"radius": _clamp(r * 24.0, 0.5, 48.0)},
                                     name="Blur"))
        elif n == "histogram_scan":
            pos = _num(_tw(tw, "Position", "position"), 0.5)
            con = _num(_tw(tw, "Contrast", "contrast"), 0.5)
            mb.effects.append(Effect(kind="threshold", opacity=op,
                                     params={"level": _clamp(1.0 - pos), "softness": _clamp(0.5 * (1 - con), 0.005, 0.5)},
                                     name="Histogram scan"))
        elif n in ("invert", "fx_invert"):
            mb.effects.append(Effect(kind="invert", opacity=op, name="Invert"))
        elif n in ("sharpen", "fx_sharpen", "warp", "fx_warp"):
            from ...stack.graphs import preset
            operation = "sharpen" if "sharpen" in n else "warp"
            mb.effects.append(Effect(kind="graph",opacity=op,params={"graph":preset(operation)},name="Imported " + operation))
            self.notes.add("Mask detail filters use editable native kernels; source graph appearance is unvalidated",n)
        elif n == "mirror":
            self.notes.add("Mask mirror filter was left out",n)
        else:
            self.notes.add("Mask filters were left out", proc_name(proc) or "filter")
