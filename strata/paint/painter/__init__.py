"""3D brush engine.

Each dab rasterises the mesh in UV space; texels near the hit point (in 3D, on screen or in UV,
depending on the alignment) receive paint if the camera can see them. Paint and erase strokes
accumulate into a stroke buffer that is merged over a snapshot of the layer, which is what makes
Stroke Opacity a ceiling rather than a per-dab value. Smudge and clone pull texels through the
screen-space pick buffer, so they work across UV seams.
"""
from __future__ import annotations

from .common import PAINT_BLEND, ERASE_BLEND, COVER_BLEND, TOOL_PAINT, TOOL_SMUDGE, TOOL_CLONE, TOOL_PROJECTION, IDENTITY, _EYE3, _W_ROW, channel_shader, _channel_shader, View, Surface, Dab, symmetry_transforms, stencil_matrix, _mat3
from .gpu_painter import Painter
from .stroke import Stroke

__all__ = ['PAINT_BLEND', 'ERASE_BLEND', 'COVER_BLEND', 'TOOL_PAINT', 'TOOL_SMUDGE', 'TOOL_CLONE', 'TOOL_PROJECTION', 'IDENTITY', '_EYE3', '_W_ROW', 'channel_shader', '_channel_shader', 'View', 'Surface', 'Dab', 'symmetry_transforms', 'stencil_matrix', '_mat3', 'Painter', 'Stroke']
