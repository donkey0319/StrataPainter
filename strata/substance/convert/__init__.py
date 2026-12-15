"""Convert Substance 3D Painter layer stacks (decoded HBO trees) into Strata layers.

Strata's layer model is close to Painter's, so most of a stack carries over one to one:

  Painter                                   Strata
  ----------------------------------------  ----------------------------------------------------
  folder (DataLayerGroup)                   folder (kind "group"), same mask and blending
  per-channel blending (mode + opacity)     chan_blend / chan_opacity, Painter's 32 blend modes
                                            map 1:1 onto layers.BLEND_MODES
  channels Base Color, Roughness (or        Color, Roughness, Metallic, Height, Normal, Emissive,
  Glossiness), Metallic, Height, Normal,    Opacity
  Emissive, Opacity
  fill layer, uniform sources               fill layer values
  fill layer, bitmap sources                fill layer image maps (embedded images are written to
                                            the cache folder) + projection (UV / tri-planar / ...)
  baked mesh maps used as sources           the project's own baked image when embedded, otherwise
                                            Strata's bake ("bake:curvature" etc.)
  several fills in one layer                a folder holding one sub-layer per fill, so each fill
                                            keeps its own blending
  paint layer (vector strokes)              paint layer; strokes are replayed with Strata's brush
  content filters: HSL, levels, blur,       content effects of the same kind
  contrast/luminosity
  mask stack                                mask effect stack in the same order: uniform fills,
                                            generators, bitmaps, mesh maps, levels, blur,
                                            invert, histogram scan (threshold), anchor references
  painted mask                              the layer's painted mask (Painter keeps it at the
                                            bottom of the mask stack, so does Strata)
  mg_mask_editor / mg_mask_builder          decomposed into their terms (AO, curvature, world-space
                                            direction, position gradient, thickness, grunge) as
                                            mesh-map / generator effects plus global levels
  anchor points + references                anchor effects (content) and anchor mask effects

What cannot be reproduced is anything that needs Adobe's Substance engine: procedural materials
(.sbsar) are recognised by name and parameters and become uniform values + noise or Strata's own
generators. Every approximation is recorded in ImportResult.notes.

Enum values: blend modes come from Painter's shader API (lib-defines.glsl: BlendingMode_*),
channel bits from Painter's channel order and verified on starter assets.
"""
from __future__ import annotations

from .converter import Converter
from .model import ImportResult, ImportedLayer, MaskBuild, Notes, PaintJob
from .presets import convert_mask_preset, convert_preset, fresh_copy

__all__ = ['Converter', 'ImportResult', 'ImportedLayer', 'MaskBuild', 'Notes', 'PaintJob', 'convert_mask_preset', 'convert_preset', 'fresh_copy']
