"""Write texture sets to disk through output templates (channel packing, naming, formats, padding).

A template is a dict:

    {"name": "Unreal Engine (Packed)", "format": "png", "depth": "8",
     "maps": [
        {"name": "T_$textureSet_BaseColor", "rgb": "basecolor"},
        {"name": "T_$textureSet_Normal", "rgb": "normal_directx"},
        {"name": "T_$textureSet_OcclusionRoughnessMetallic", "r": "ao", "g": "roughness", "b": "metallic"},
        {"name": "T_$textureSet_Height", "l": "height", "depth": "16"},
     ]}

Each map uses either "rgb"/"rgba" (a colour source) or per-channel keys "r", "g", "b", "a", "l" (a
grey source, or "<source>.<r|g|b>" to pick a component). Per-map "format"/"depth" override the
template. Name tokens: $mesh, $textureSet, $project, $udim.

Sources: basecolor, roughness, metallic, height, opacity, emissive, normal_opengl,
normal_directx, ao, curvature, thickness, position, world_normal, id, glossiness / smoothness
(1 - roughness), diffuse (base colour of non-metals), specular (F0 colour), specular_level,
and constants 0, 1, 0.5.
"""
from __future__ import annotations

from ...core.imageio import EXT, FORMATS  # re-exported: callers use exporter.FORMATS
from .templates import PAD, PADDING, SIZES, _DOCUMENT_SUFFIXES, _DOC, OUTPUT_TEMPLATES, EXPORT_PRESETS, _LEGACY, SOURCE_CHANNELS, COLOR_SOURCES, SOURCES, BACKGROUND, workflow_template, save_template, load_template
from .pixels import _srgb2lin, _lin2srgb, pull_push, _resize, _SetData, _compose, _compose_raw, _expand
from .manifest import ExportEntry, ExportManifest, _semantics_identity, _template, _mapping_check, _filename, build_export_manifest
from .writer import _RollbackFailure, _export_stage, _publish, write_export_manifest, export_textures, export, export_mesh

__all__ = ['PAD', 'PADDING', 'SIZES', '_DOCUMENT_SUFFIXES', '_DOC', 'OUTPUT_TEMPLATES', 'EXPORT_PRESETS', '_LEGACY', 'SOURCE_CHANNELS', 'COLOR_SOURCES', 'SOURCES', 'BACKGROUND', 'workflow_template', 'save_template', 'load_template', '_srgb2lin', '_lin2srgb', 'pull_push', '_resize', '_SetData', '_compose', '_compose_raw', '_expand', 'ExportEntry', 'ExportManifest', '_semantics_identity', '_template', '_mapping_check', '_filename', 'build_export_manifest', '_RollbackFailure', '_export_stage', '_publish', 'write_export_manifest', 'export_textures', 'export', 'export_mesh']
