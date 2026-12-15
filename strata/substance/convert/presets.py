"""Entry points for smart-material and smart-mask presets, plus fresh_copy."""
from __future__ import annotations
import colorsys
import copy
from ..hbo import HObj, text
from .converter import Converter
from .model import ImportResult, MaskBuild


# ----------------------------------------------------------------------------- entry points
def convert_preset(root: HObj, spf=None, name: str = "") -> ImportResult:
    """DataLayersPreset (smart material) -> ImportResult with one folder, like Painter."""
    conv = Converter(spf)
    group = root.get("layerGroup") if isinstance(root, HObj) else None
    layers = []
    if isinstance(group, HObj):
        g = conv.group(group, "")
        if g is not None:
            layers = [g]
        name = name or text(group.get("label"))
    return ImportResult(name=name or "Smart material", layers=layers, notes=conv.notes.lines())


def convert_mask_preset(root: HObj, spf=None, name: str = ""):
    """Smart mask (.spmsk): returns (MaskBuild or None, notes)."""
    conv = Converter(spf)
    if isinstance(root, HObj) and isinstance(root.get("actionsStack"), HObj):     # DataSmartMask
        mb = MaskBuild(base=0.0)            # Painter drops smart masks onto a black mask
        conv.mask_actions(root["actionsStack"], mb, name)
        return mb, conv.notes.lines()
    target = root
    for key in ("mask", "layerGroup", "smartMask"):
        if isinstance(root, HObj) and isinstance(root.get(key), HObj):
            target = root.get(key)
            break
    mb = None
    if isinstance(target, HObj):
        if target.get("maskActions") is not None:
            mb = conv.mask(target, name)
        elif target.get("items") is not None:
            mb = MaskBuild(base=0.0)
            conv.mask_actions(target, mb, name)
    return mb, conv.notes.lines()


def fresh_copy(layers: list) -> list:
    """Deep copies of ImportedLayers with new uids (every drop of a smart material is independent)."""
    from ...stack.layers import _uid, bind_anchor_references, renew_persistent_ids
    out = copy.deepcopy(layers)
    forest = [x.layer for il in out for x in il.walk()]
    bind_anchor_references(forest)
    renew_persistent_ids(forest)
    for il in out:
        for x in il.walk():
            x.layer.uid = _uid()
            for e in x.layer.effects + x.layer.mask_effects:
                e.uid = _uid()
    return out


_ = colorsys          # kept for API compatibility of older callers
