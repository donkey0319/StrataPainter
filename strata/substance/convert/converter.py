"""Converter: walks a decoded Painter layer stack and builds Strata layers. Content and mask handling live in the mixins."""
from __future__ import annotations

from ...stack.layers import Layer, BLEND, N_CH
from ..hbo import HObj, text, val
from .model import make_group_layer, CH_TO_STRATA, _clamp, ImportedLayer, Notes
from .blending import Blending, read_blending
from .parts import _Part
from .content import ContentMixin
from .masking import MaskingMixin


class Converter(ContentMixin, MaskingMixin):
    def __init__(self, spf=None, notes: Notes | None = None, mesh_names=None):
        self.spf = spf
        self.notes = notes or Notes()
        self.mesh_names = list(mesh_names or [])
        self.anchors = {}             # content anchor uid -> Strata anchor name
        self.mask_anchors = {}        # mask anchor uid -> (effects so far, base, painted, layer seed)

    # --------------------------------------------------------------- stacks
    def stack(self, stack, path="") -> list:
        """DataStackLayers -> list[ImportedLayer], bottom first."""
        items = stack.get("items") if isinstance(stack, HObj) else None
        items = [i for i in items or [] if isinstance(i, HObj)]
        self._collect_anchors(items)
        out = []
        for item in items:
            if item.type == "DataLayerGroup":
                r = self.group(item, path)
            elif item.type in ("DataLayerColor", "DataLayerInstance"):
                r = self.layer(item, path)
            else:
                self.notes.add("Skipped unsupported layer types", item.type)
                r = None
            if r is not None:
                out.append(r)
        return out

    def _collect_anchors(self, items):
        """Content anchors anywhere below this stack, so references can be resolved in any order."""
        def acts(st):
            for a in (st.get("items") if isinstance(st, HObj) else None) or []:
                if not isinstance(a, HObj):
                    continue
                if a.type == "DataActionAnchor":
                    uid = val(a.get("uid"))
                    if uid is not None and uid not in self.anchors:
                        self.anchors[uid] = text(a.get("label")) or f"Anchor {len(self.anchors) + 1}"
                elif a.type == "DataActionGroup":
                    acts(a.get("subStack"))

        def layers(lst):
            for L in lst:
                if not isinstance(L, HObj):
                    continue
                acts(L.get("actions"))
                sub = L.get("subStack")
                if isinstance(sub, HObj):
                    layers(sub.get("items") or [])
        layers(items)

    def _geometry(self, L: HObj, lay: Layer):
        """Painter geometry mask (enabled meshes) -> Strata part mask."""
        if not self.mesh_names or not bool(val(L.get("enabledGeometryMask"), True)):
            return
        names = [text(x.get("value")) for x in (L.get("enabledMeshList") or []) if isinstance(x, HObj)]
        if not names:
            if not bool(val(L.get("enabledMeshDefault"), True)):
                lay.part_mask = []
            return
        listed = {i for i, n in enumerate(self.mesh_names) if n in set(names)}
        if bool(val(L.get("enabledMeshDefault"), True)):
            keep = [i for i in range(len(self.mesh_names)) if i not in listed]     # all but the listed
        else:
            keep = sorted(listed)                                                 # only the listed
        if len(keep) < len(self.mesh_names):
            lay.part_mask = keep

    def group(self, g: HObj, path) -> ImportedLayer | None:
        name = text(g.get("label")) or "Folder"
        p = f"{path}/{name}"
        children = self.stack(g.get("subStack"), p)
        lay = make_group_layer(name)
        lay.visible = bool(val(g.get("enabled"), True))
        bl = read_blending(g.get("perChannelBlending"), self.notes)
        bl.apply(lay)
        had = any(isinstance(i, HObj) for i in ((g.get("subStack").get("items") or [])
                                                 if isinstance(g.get("subStack"), HObj) else []))
        if had and not children:
            self.notes.add("Folders whose layers Strata can't show were left out", name)
            return None
        il = ImportedLayer(layer=lay, children=children, path=p)
        self._geometry(g, lay)
        self._apply_mask(il, g, p)
        return il

    # --------------------------------------------------------------- one layer
    def layer(self, L: HObj, path) -> ImportedLayer | None:
        name = text(L.get("label")) or "Layer"
        p = f"{path}/{name}"
        visible = bool(val(L.get("enabled"), True))
        bl = read_blending(L.get("perChannelBlending"), self.notes)
        parts = self._content(L.get("actions"), name, p)
        parts = [pt for pt in parts if (pt.set or pt.jobs or pt.maps) and (not pt.adjust or pt.effects)]
        if not parts:
            return None
        if len(parts) == 1:
            il = self._part_layer(parts[0], name, bl, visible, p)
            self._geometry(L, il.layer)
            self._apply_mask(il, L, p)
            return il
        # several fills / paint passes in one Painter layer: a folder keeps each pass's blending
        folder = make_group_layer(name)
        folder.visible = visible
        used = [any(pt.enabled()[i] or (pt.kind == "paint" and i < 4) for pt in parts) for i in range(N_CH)]
        bl.apply(folder, used)
        kids = []
        for i, pt in enumerate(parts):
            sub_bl = pt.blending or Blending()
            label = pt.label or ("Paint" if pt.kind == "paint" else f"Fill {i + 1}")
            kids.append(self._part_layer(pt, f"{name} - {label}", sub_bl, True, f"{p}/{label}"))
        il = ImportedLayer(layer=folder, children=kids, path=p)
        self._geometry(L, folder)
        self._apply_mask(il, L, p)
        self.notes.add("Layers with several fills or paint passes became a folder of sub-layers", name)
        return il

    def _part_layer(self, pt: _Part, name, bl: Blending, visible, path) -> ImportedLayer:
        en = pt.enabled()
        if pt.kind == "paint":
            lay = Layer(name=name, kind="paint", visible=visible)
            en = [False] * N_CH
            for j in pt.jobs:
                en = [a or b for a, b in zip(en, j.channels())]
            if not any(en):
                en = [True, True, True, True, False, False, False]
        else:
            lay = Layer(name=name, kind="fill", visible=visible, color=[0.5, 0.5, 0.5], rough=0.5, metal=0.0,
                        height=0.5)
            v = pt.values
            if 0 in v:
                lay.color = [_clamp(c) for c in v[0]]
            if 1 in v:
                lay.rough = _clamp(v[1])
            if 2 in v:
                lay.metal = _clamp(v[2])
            if 3 in v:
                lay.height = _clamp(v[3])
            if 4 in v:
                lay.normal = [_clamp(c) for c in v[4]]
            if 5 in v:
                lay.emissive = [_clamp(c) for c in v[5]]
            if 6 in v:
                lay.opac = _clamp(v[6])
            lay.variation, lay.bump, lay.var_scale = pt.variation, pt.bump, pt.var_scale
            lay.maps = dict(pt.maps)
            if pt.proj is not None:
                lay.proj = pt.proj
            if pt.base_unknown and en[0] and 0 not in pt.maps:
                en[0] = False
                self.notes.add("Base Color from untinted procedural textures was left out", name)
        if pt.adjust or pt.pass_ch:
            for bit, i in CH_TO_STRATA:
                if (pt.adjust and en[i]) or (pt.pass_ch & bit and not en[i]):
                    en[i] = True
                    bl.modes[i] = BLEND["Passthrough"]
            if pt.effects:
                self.notes.add("Filter layers became Passthrough layers with the same effect", name)
        bl.apply(lay, en)
        lay.enabled = [e and not d for e, d in zip(en, bl.disabled)]
        lay.effects = list(pt.effects)
        return ImportedLayer(layer=lay, jobs=list(pt.jobs), path=path)
