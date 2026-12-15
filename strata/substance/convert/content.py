"""Converter: layer content (fills, bitmaps, content filters, levels, paint jobs)."""
from __future__ import annotations

from ...stack.layers import Effect, CH_KEYS
from ..hbo import HObj, text, val
from .model import CH_BASE, CH_GLOSS, CH_ROUGH, CH_NORMAL, ALL_CHANNELS, CH_TO_STRATA, KEPT, UNSUPPORTED_CH, BM_DISABLE, BM_REPLACE, BM_NORMAL, _clamp, _bits, _num, name_of, proc_name, tweaks, _tw, baked_map, PaintJob, cached_image
from .blending import read_blending
from .procedural import _gradient_colors, _hsl_params, _projection, _uv_scale
from .parts import _Part, _ADJUSTMENTS, _adjustment_part, _uniform_into, _procedural_into
from .procedural import _levels_params


class ContentMixin:
    # --------------------------------------------------------------- content
    def _content(self, stack, name, path) -> list:
        parts: list[_Part] = []

        def cur(kind="fill"):
            if not parts or parts[-1].kind != kind:
                parts.append(_Part(kind))
            return parts[-1]

        def visit(st):
            for a in (st.get("items") if isinstance(st, HObj) else None) or []:
                if not isinstance(a, HObj) or not bool(val(a.get("enabled"), True)):
                    continue
                t = a.type
                if t == "DataActionFill":
                    self._fill(a, parts, name)
                elif t in ("DataActionPaint", "DataActionEraser"):
                    job = self._paint_job(a, erase=(t == "DataActionEraser"))
                    if job is not None:
                        cur("paint").jobs.append(job)
                elif t == "DataActionGroup":
                    visit(a.get("subStack"))
                elif t == "DataActionFilterProcedural":
                    self._content_filter(a, parts, name)
                elif t == "DataActionFilterLevels":
                    self._content_levels(a, parts, name)
                elif t == "DataActionAnchor":
                    if parts:
                        nm = self.anchors.get(val(a.get("uid"))) or text(a.get("label")) or "Anchor"
                        parts[-1].effects.append(Effect(kind="anchor", params={"name": nm}, name=f"Anchor: {nm}"))
                elif t == "DataActionSmudge":
                    self.notes.add("Smudge strokes were skipped", name)
                elif t == "DataActionDecal":
                    self.notes.add("Projected decals were skipped", name)
                else:
                    self.notes.add("Skipped unsupported content effects", t)
        visit(stack)
        return parts

    def _fill(self, a: HObj, parts: list, name):
        fill_ch = _bits(a.get("channelTypes")) or ALL_CHANNELS
        bl_entries = a.get("perChannelBlending") or []
        modes = {}
        for e in bl_entries:
            if isinstance(e, HObj):
                modes[_bits(e.get("channelTypes"))] = (int(val(e.get("blendingMode"), BM_NORMAL)),
                                                       float(val(e.get("opacity"), 1.0)))

        def mode_for(ch):
            for bits, mo in modes.items():
                if bits & ch:
                    return mo
            return BM_NORMAL, 1.0

        srcs = [s for s in a.get("sources") or [] if isinstance(s, HObj)]
        has_bitmap = any(s.type == "DataSourceBitmap" for s in srcs)
        uniform_normal = all(s.type == "DataSourceUniform" for s in srcs) and \
            all(m[0] in (BM_NORMAL, BM_REPLACE) and m[1] >= 0.99 for m in modes.values())
        proc_only = all(s.type == "DataSourceProcedural" for s in srcs)
        # start a new sub-layer unless this fill can be merged exactly (uniform values) or as noise
        new_part = not parts or parts[-1].kind != "fill" or has_bitmap or \
            (not uniform_normal and not proc_only and bool(modes))
        if parts and parts[-1].kind == "fill" and proc_only and not has_bitmap:
            new_part = False
        if parts and parts[-1].kind == "fill" and parts[-1].maps and not has_bitmap:
            new_part = not proc_only
        if new_part:
            pt = _Part("fill")
            if parts and modes:
                pt.blending = read_blending(bl_entries)
            parts.append(pt)
        pt = parts[-1]
        pt.proj = pt.proj or _projection(a)
        uvs = _uv_scale(a)
        for s in srcs:
            ch = _bits(s.get("channelTypes"))
            if s.type == "DataSourceProcedural" and isinstance(s.get("procedural"), HObj):
                for o in s["procedural"].get("outputs") or []:
                    if isinstance(o, HObj):
                        ch |= _bits(o.get("channelTypes"))
            ch &= fill_ch
            if ch & UNSUPPORTED_CH and not ch & KEPT:
                continue
            if not ch & KEPT:
                continue
            mode, op = mode_for(ch)
            if s.type == "DataSourceUniform":
                if mode == BM_DISABLE:
                    continue
                _uniform_into(pt, ch, val(s.get("color")), mode if not new_part else BM_NORMAL,
                              op if not new_part else 1.0)
            elif s.type == "DataSourceProcedural":
                proc = s.get("procedural")
                had = pt.set
                _procedural_into(pt, proc, ch, uvs)
                if had and not new_part:
                    self.notes.add("Procedural textures over other fills became noise variation",
                                   proc_name(proc) or "substance")
                else:
                    self.notes.add("Procedural textures approximated as uniform values + noise",
                                   proc_name(proc) or "substance")
            elif s.type == "DataSourceBitmap":
                self._bitmap_into(pt, s, ch, name)
            elif s.type == "DataSourceReference":
                self.notes.add("Fills that reference anchor points were left out", name)
            else:
                self.notes.add("Skipped unsupported fill sources", s.type)

    def _bitmap_into(self, pt: _Part, s: HObj, ch, name):
        bmp = s.get("bitmap")
        url = text(bmp.get("urlToBitmapRes")) if isinstance(bmp, HObj) else ""
        path = None
        try:
            path = cached_image(self.spf, url)
        except Exception as e:
            self.notes.add("Embedded images that couldn't be decoded were left out", f"{name_of(url)} ({e})")
        if path is None:
            bk = baked_map(url)
            if bk is not None:
                path = "bake:" + bk[0]
                self.notes.add("Baked mesh maps used as layer content use Strata's own bake", name_of(url))
            else:
                self.notes.add("Bitmaps that aren't embedded in the file were left out", name_of(url))
                return
        for bit, i in CH_TO_STRATA:
            if ch & bit:
                pt.maps[CH_KEYS[i]] = path
        if ch & CH_GLOSS and not ch & CH_ROUGH:
            pt.maps["R"] = path
            pt.effects.append(Effect(kind="invert", params={"channel": 1}, name="Glossiness to roughness"))
        pt.set |= ch & KEPT
        # a map replaces the uniform value of its channel
        for bit, i in CH_TO_STRATA:
            if ch & bit and i in (1, 2, 3, 6):
                pt.values.pop(i, None)

    def _content_filter(self, a: HObj, parts: list, name):
        proc = a.get("procedural")
        n = proc_name(proc).lower()
        tw = tweaks(proc) if proc is not None else {}
        ch = _bits(a.get("channelTypes")) or ALL_CHANNELS
        empty = not parts or (parts[-1].kind == "fill" and not parts[-1].set and not parts[-1].maps)
        if empty:
            if n not in _ADJUSTMENTS:
                self.notes.add("Filter layers Strata has no equivalent for were skipped", f"{name} ({n})")
                return
            if parts:
                parts.pop()
            parts.append(_adjustment_part(ch))
        pt = parts[-1]
        if n in _ADJUSTMENTS:
            pt.pass_ch |= ch & KEPT & ~CH_NORMAL & ~pt.set
        if n in ("hsl", "hsl_perceptive", "fx_hsl"):
            pt.effects.append(Effect(kind="hsl", params=_hsl_params(tw), name="HSL"))
        elif n in ("blur", "fx_blur", "blur_grayscale"):
            r = _num(_tw(tw, "blur_intensity", "intensity", "Intensity"), 0.2)
            pt.effects.append(Effect(kind="blur", params={"radius": _clamp(r * 24.0, 0.5, 48.0), "channel": -1},
                                     name="Blur"))
        elif n == "contrast_luminosity":
            pt.effects.append(Effect(kind="brightness_contrast",
                                     params={"brightness": _num(_tw(tw, "Luminosity", "luminosity"), 0.0),
                                             "contrast": _num(_tw(tw, "Contrast", "contrast"), 0.0),
                                             "channel": 0 if ch & CH_BASE else 1}, name="Contrast / luminosity"))
        elif n in ("gradient", "fx_gradient", "gradient_map") and ch & CH_BASE:
            cols = _gradient_colors(tw)
            if not cols:
                self.notes.add("Gradient filter without readable color stops was left out", name)
            if cols:
                from ...stack.graphs import preset
                graph = preset("gradient")
                selected = cols[:8]
                graph["nodes"][-1]["params"]["stops"] = [[i / max(len(selected)-1,1), *color[:3]] for i,color in enumerate(selected)]
                if len(selected) == 1:
                    graph["nodes"][-1]["params"]["stops"] = [[0.,*selected[0][:3]],[1.,*selected[0][:3]]]
                pt.effects.append(Effect(kind="graph",params={"graph":graph,"channel":0},name="Imported gradient"))
                self.notes.add("Gradient colors use an editable native luminance ramp with uniform stop positions", name)
                if len(cols)>8:self.notes.add("Gradient stops beyond eight were left out",name)
        elif n.startswith("finish_") or n.startswith("matfinish"):
            pt.variation = max(pt.variation, 0.15)
            self.notes.add("Material finish filters became roughness variation", n)
        elif n in ("sharpen", "fx_sharpen", "warp", "fx_warp"):
            from ...stack.graphs import preset
            op = "sharpen" if "sharpen" in n else "warp"
            graph = preset(op)
            graph["nodes"][-1]["params"]["strength"] = _clamp(_num(_tw(tw,"intensity","Intensity"),1.),0.,8. if op=="sharpen" else 256.)
            for bit,index in CH_TO_STRATA:
                if ch & bit:
                    pt.effects.append(Effect(kind="graph",params={"graph":graph,"channel":index},name="Imported " + op))
            self.notes.add("Detail filters use editable native kernels; source graph appearance is unvalidated",n)
        else:
            self.notes.add("Filters on layer content were ignored", proc_name(proc) or "filter")

    def _content_levels(self, a: HObj, parts: list, name):
        ch = _bits(a.get("channelTypes"))
        if not parts or (parts[-1].kind == "fill" and not parts[-1].set and not parts[-1].maps):
            if parts:
                parts.pop()
            parts.append(_adjustment_part(ch or ALL_CHANNELS))
        else:
            parts[-1].pass_ch |= (ch or 0) & KEPT & ~CH_NORMAL & ~parts[-1].set
        lv = _levels_params(a.get("levels"))
        targets = [i for bit, i in CH_TO_STRATA if ch & bit] or \
                  [i for i, e in enumerate(parts[-1].enabled()) if e] or [0]
        for i in targets:
            parts[-1].effects.append(Effect(kind="levels", params=dict(lv, channel=i), name="Levels"))

    def _paint_job(self, a: HObj, erase=False):
        strokes = [s for s in (a.get("strokes") or []) if isinstance(s, HObj)]
        if not strokes:
            return None
        br = a.get("brush")
        em = br.get("stampsEmitter") if isinstance(br, HObj) else None
        hard = 0.8
        for s in a.get("sourceTransparent") or []:
            if isinstance(s, HObj) and s.get("procedural") is not None:
                hard = _num(_tw(tweaks(s["procedural"]), "hardness"), hard)
        brush = {
            "size": _num(val(br.get("brushSize")) if br else None, 0.1),
            "size_space": int(val(br.get("brushSizeSpace"), 1)) if br else 1,
            "flow": _num(val(br.get("flow")) if br else None, 1.0),
            "spacing": _num(val(em.get("spacing")) if em else None, 0.15),
            "pressure_size": bool(val(em.get("pressureSizeEnabled"), False)) if em else False,
            "pressure_size_min": _num(val(em.get("pressureSizeMinimum")) if em else None, 0.0),
            "pressure_flow": bool(val(em.get("pressureFlowEnabled"), False)) if em else False,
            "pressure_flow_min": _num(val(em.get("pressureFlowMinimum")) if em else None, 0.0),
            "hardness": _clamp(hard),
        }
        if isinstance(em,HObj):
            for source,target in (("sizeJitter","size_jitter"),("flowJitter","flow_jitter"),("angleJitter","angle_jitter"),("positionJitter","pos_jitter")):
                if em.get(source) is not None:brush[target]=_clamp(_num(val(em.get(source))))
        for source in a.get("sourceTransparent") or []:
            if isinstance(source,HObj) and source.type=="DataSourceBitmap":
                bitmap=source.get("bitmap")
                if isinstance(bitmap,HObj):
                    try:
                        brush["alpha"]=cached_image(self.spf,text(bitmap.get("urlToBitmapRes")))
                        if not brush["alpha"]:self.notes.add("Stroke bitmap alphas not embedded in the file were left out",text(a.get("label")) or "stroke")
                    except Exception as error:self.notes.add("Stroke alpha could not be extracted",str(error))
        if isinstance(br,HObj) and br.get("symmetry") is not None:
            self.notes.add("Source brush symmetry is retained in metadata but not mapped without a validated convention",text(a.get("label")) or "stroke")
        job = PaintJob(strokes=strokes, brush=brush, erase=erase, label=text(a.get("label")))
        pt = _Part()
        mask_val = False
        for s in a.get("sourceColor") or []:
            if isinstance(s, HObj) and s.type == "DataSourceUniform":
                col = val(s.get("color"))
                col = col if isinstance(col, list) else [float(col or 0)] * 3
                ch = _bits(s.get("channelTypes"))
                if ch == 0:                                   # mask painting value
                    job.mask_value, mask_val = float(col[0]), True
                else:
                    _uniform_into(pt, ch, col)
            elif isinstance(s, HObj) and s.type == "DataSourceProcedural":
                _procedural_into(pt, s.get("procedural"), _bits(s.get("channelTypes")), 1.0)
        v = pt.values
        job.color, job.rough, job.metal, job.height = v.get(0), v.get(1), v.get(2), v.get(3)
        job.normal, job.emissive, job.opac = v.get(4), v.get(5), v.get(6)
        if not erase and not any(job.channels()) and not mask_val:
            return None
        return job
