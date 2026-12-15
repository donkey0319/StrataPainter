"""Engine: authored paths/text, triangle selection, polygon fill, material picking and imports."""
from __future__ import annotations

import copy
import numpy as np
from .common import _point_in_poly


class AuthoringMixin:
    def add_authored_path(self, points, kind="path", width=.04, name=None):
        from ..stack.authored import path,anchor_uv,validate
        anchors=[copy.deepcopy(p) if isinstance(p,dict) and "bary" in p else anchor_uv(self.mesh,p,self.ts.tri_ids) for p in points]
        value=path(self.mesh,anchors,kind,width)
        validate(value,self.mesh,self.ts.tri_ids)
        layer=self.add_layer(kind="fill",name=name or kind.title())
        layer.authored=value
        layer.color=list(self.brush.color)
        self._invalidate_properties([layer])
        return layer

    def add_text(self, text, font, name=None):
        from ..stack.authored import text as definition,validate,font_atlas
        value=definition(font,text);validate(value)
        font_atlas(value,min(self.res,256))  # Reject missing/invalid fonts before inserting a layer.
        layer=self.add_layer(kind="fill",name=name or "Text")
        layer.authored=value
        layer.color=list(self.brush.color)
        self._invalidate_properties([layer])
        return layer

    def set_authored(self, layer=None, **changes):
        layer=layer or self.layer
        if layer is None or layer.authored is None:raise ValueError("Select an authored object")
        return self.set_properties(layer,authored=dict(copy.deepcopy(layer.authored),**changes))

    def duplicate_as_outline(self, layer):
        from ..stack.authored import validate
        if (layer.authored or {}).get("kind") != "region":
            raise ValueError("Select a filled region")
        if self.ts.tiles is not None:
            raise ValueError("Outline duplication requires a single tile")
        value = dict(copy.deepcopy(layer.authored), kind="path")
        validate(value, self.mesh, self.ts.tri_ids)
        _, index, parent = self.find(layer, self.ts)
        outline = self._clone_layer(layer)
        outline.authored = value
        outline.name = layer.name + " outline"
        return self.add_layer(layer=outline, index=index+1, parent=parent)

    def set_path_point(self,index,uv=None,layer=None,**profile):
        from ..stack.authored import anchor_uv
        layer=layer or self.layer
        if layer is None or layer.authored is None or layer.authored["kind"]=="text":raise ValueError("Select a surface path")
        points=copy.deepcopy(layer.authored["points"])
        if type(index) is not int or not 0<=index<len(points):raise ValueError("Invalid path point index")
        if set(profile)-{"width","pressure"}:raise ValueError("Unknown path point profile")
        owner=next(ts for ts in self.sets if any(item is layer for item in self._walk(ts.layers)))
        if uv is not None:
            anchor=anchor_uv(self.mesh,uv,owner.tri_ids)
            anchor.update({key:points[index][key] for key in ("width","pressure")})
            points[index]=anchor
        points[index].update(profile)
        return self.set_authored(layer,points=points)

    def paint_path(self, points, closed=False, samples_per_segment=12, pressure=1.0):
        """Paint along a smooth curve through surface points (world positions or pick infos)."""
        infos = []
        for p in points:
            if isinstance(p, dict):
                infos.append(p)
            else:
                s = self._surface(p)
                infos.append({"pos": s.pos, "nrm": s.nrm, "uv": s.uv, "tri": s.tri})
        if len(infos) < 2:
            return False
        P = [np.asarray(i["pos"], float) for i in infos]
        if closed:
            P = P + P[:2]
            infos = infos + infos[:2]
        pts = []
        n = len(P)
        for i in range(n - 1):
            p0, p1, p2, p3 = P[max(i - 1, 0)], P[i], P[i + 1], P[min(i + 2, n - 1)]
            for t in np.linspace(0, 1, samples_per_segment, endpoint=False):
                t2, t3 = t * t, t * t * t
                q = 0.5 * (2 * p1 + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2 + (-p0 + 3 * p1 - 3 * p2 + p3) * t3)
                a, b = infos[i], infos[i + 1]
                nrm = np.asarray(a["nrm"]) * (1 - t) + np.asarray(b["nrm"]) * t
                uv = np.asarray(a["uv"]) * (1 - t) + np.asarray(b["uv"]) * t
                pts.append({"pos": q, "nrm": nrm / max(np.linalg.norm(nrm), 1e-9), "uv": uv,
                            "tri": b.get("tri", -1) if t > 0.5 else a.get("tri", -1)})
        pts.append(infos[-1])
        if not self.begin_stroke(pts[0]["pos"], pressure, pts[0]):
            return False
        for p in pts[1:]:
            self.stroke_to(p["pos"], pressure, p)
        self.end_stroke()
        return True

    # ------------------------------------------------------------------ polygon fill / selection
    def select_triangles(self, x, y, mode=0, angle_deg=1.0):
        """Triangle ids under a viewport pixel, expanded by mode
        (0 triangle, 1 polygon, 2 UV island, 3 mesh part, 4 texture set)."""
        info = self.renderer.read_pick_info(x, y)
        if info is None:
            return np.zeros(0, np.int64)
        return self.mesh.topology.expand([info["tri"]], mode, angle_deg)

    def select_triangles_rect(self, x0, y0, x1, y1, mode=0, lasso=None):
        """Visible triangles inside a rectangle (or a lasso polygon of viewport pixels)."""
        if lasso is not None:
            pts = np.asarray(lasso, float)
            x0, y0 = pts.min(0); x1, y1 = pts.max(0)
        ids, (ox, oy) = self.renderer.read_pick_region(x0, y0, x1, y1)
        if lasso is not None:
            hh, ww = ids.shape
            yy, xx = np.mgrid[0:hh, 0:ww]
            inside = _point_in_poly(xx + ox + 0.5, yy + oy + 0.5, pts)
            ids = np.where(inside, ids, -1)
        tris = np.unique(ids[ids >= 0])
        return self.mesh.topology.expand(tris, mode)

    def polygon_fill(self, tris, erase=False, target=None, mask_value=None):
        """Fill triangles of the active texture set on the selected layer (paint channels from the
        brush), its mask, or the quick mask. target: 0 layer, 1 mask, 2 quick mask (default brush.target)."""
        ts = self.ts
        tris = np.asarray(tris, np.int64)
        tris = tris[np.isin(tris, ts.tri_ids)]
        if tris.size == 0:
            return False
        target = int(self.brush.target if target is None else target)
        lay = self.layer
        if ts.tiles is not None:
            if target == 2 or self.quick_mask_enabled:
                raise ValueError("Quick-mask polygon fill is not integrated with material tiles yet")
            if lay is None or (target == 0 and (lay.kind != "paint" or (not self.brush.user_channel and not any(self.brush.enabled)))):
                return False
            self.commit_edit()
            self._finish_stroke()
            owner = (self.active_mask_paint() or lay) if target == 1 else lay
            return ts.tiles.fill_triangles(owner, tris, self.brush, mask=target == 1, erase=erase,
                                          value=self.brush.mask_value if mask_value is None else mask_value)
        view = self._view()
        self._finish_stroke()
        if target == 2:
            q = self.ensure_quick_mask()
            self._push_undo(("quick", ts, {"quick": self.gpu.clone(q)}))
            self.painter.fill_tris(self.gm, tris, q, self.brush, view, erase,
                                   self.brush.mask_value if mask_value is None else mask_value)
        elif target == 1:
            value = self.brush.mask_value if mask_value is None else mask_value
            effect = self.active_mask_paint()
            if effect is not None:
                self._push_undo(("tex", effect, {"mask": self.gpu.clone(effect.tex)}))
                self.painter.fill_tris(self.gm, tris, effect.tex, self.brush, view, erase, value)
                self._invalidate_properties([effect])
                return True
            if lay.mask_tex is None or not lay.has_mask:
                self.add_mask(0.0 if (value > 0.5 and not erase) else 1.0, layer=lay)
            self._push_undo(("tex", lay, {"mask": self.gpu.clone(lay.mask_tex)}))
            self.painter.fill_tris(self.gm, tris, lay.mask_tex, self.brush, view, erase,
                                   self.brush.mask_value if mask_value is None else mask_value)
        else:
            if lay is None or lay.kind != "paint":
                return False
            from ..stack.userchannels import paint_channels
            keys = [c.key for c in paint_channels(self.brush)]
            if not keys:
                return False
            if hasattr(lay.tex, "ensure"):
                lay.tex.ensure(keys)
            self._push_undo(("tex", lay, {key: self.gpu.clone(lay.tex[key]) for key in keys}))
            self.painter.fill_tris(self.gm, tris, lay.tex, self.brush, view, erase)
        ts.dirty = True
        return True

    # ------------------------------------------------------------------ picker
    def pick_material(self, x, y, apply=True) -> dict | None:
        """Material picker: read the composited channels under a viewport pixel and (optionally)
        load them into the brush."""
        info = self.pick_info(x, y)
        if info is None or info.get("set", -1) < 0:
            return None
        ts = self.sets[info["set"]]
        self.update()
        if ts.tiles is None:
            vals = ts.comp.sample(info["uv"])
        else:
            from ..udim.tiles import address_at
            address = address_at(info["uv"], ts.tiles.addresses)
            uv = np.asarray(info["uv"]) - np.asarray(address.to_list())
            # The picker reads authored-resolution accumulators, independently of
            # viewport LOD and the selected material. No texture escapes the lease.
            with ts.tiles.evaluate(address) as tile:
                vals = tile.comp.sample(uv)
        if self.color.managed:
            for key in ("color", "emissive"):
                vals[key] = self.color.encoded(vals[key]).tolist()
        if apply:
            b = self.brush
            b.color, b.rough, b.metal = vals["color"], vals["rough"], vals["metal"]
            b.height, b.opac, b.emissive, b.normal = vals["height"], vals["opac"], vals["emissive"], vals["normal"]
        return vals

    # ------------------------------------------------------------------ Substance 3D Painter content
    def add_imported(self, result, index=None, parent=None, record=True, progress=None, max_dabs=150000, per_layer=40000):
        """Insert a converted Painter smart material (substance.convert.ImportResult) into the
        active texture set as one undo step; paint strokes are replayed. Returns the new layers."""
        from ..substance import apply
        return apply.add_imported(self, result, index=index, parent=parent, record=record, progress=progress, max_dabs=max_dabs, per_layer=per_layer)

    def apply_mask_state(self, mask, idx=None, layer=None, replace=False, **options):
        """Apply a converted Painter smart mask (substance.convert.MaskBuild) to a layer (default:
        the selected one) as one undo step. Returns False when there is nothing to apply."""
        self._require_legacy_rasters(layer or (self.layer if idx is None else self.layers[idx]))
        from ..substance import apply
        lay = layer if layer is not None else (self.layers[idx] if idx is not None and 0 <= idx < len(self.layers)
                                               else self.layer)
        return apply.apply_mask(self, mask, lay, replace=replace, **options)

    def import_painter_project(self, proj, ao_samples=96, progress=None, max_dabs=150000, per_layer=40000):
        """Replace the project with an imported .spp (substance.importer.ProjectImport): mesh, every
        texture set and its layer stack, with recorded paint strokes replayed. Returns dabs painted."""
        from ..substance import apply
        return apply.import_project(self, proj, ao_samples=ao_samples, progress=progress, max_dabs=max_dabs, per_layer=per_layer)

    def continue_import(self, max_dabs=150000, per_layer=40000, progress=None):
        from ..substance.session import resume
        self._finish_stroke()
        return resume(self,max_dabs,per_layer,progress)

    def discard_import_continuation(self):
        if self.import_state and self.import_state["status"]!="complete":
            self.import_state=None
            self._edit_serial+=1
