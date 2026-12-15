"""Evaluates a layer stack into final channel textures, entirely in UV space on the GPU.

Per layer:  content pass (T0-T4)  ->  content effects  ->  mask stack  ->  blend pass into the
accumulator (A0-A3, ping-pong). Groups save the accumulator, composite their children on top, then
merge the result back over the saved state through the group's own mask, opacity and blend modes.
Anchor effects copy the accumulator after their layer so masks higher up can read it.
"""
from __future__ import annotations

from .common import T_DTYPES, CONTENT_KINDS, REGION_CONTENT_EFFECTS, REGION_MASK_EFFECTS, MASK_KINDS, DILATE_ITERS
from .core import Compositor

__all__ = ['T_DTYPES', 'CONTENT_KINDS', 'REGION_CONTENT_EFFECTS', 'REGION_MASK_EFFECTS', 'MASK_KINDS', 'DILATE_ITERS', 'Compositor']
