"""Export constants and output templates (built-in, workflow, load/save)."""
from __future__ import annotations
import copy
import json
import os
from ...stack.channels import CHANNEL_DESCRIPTORS


# Keep manifest planning usable without importing the OpenGL baker. This is the
# default export dilation, matching the baker's default rather than its state.
PAD = 16

PADDING = ["none", "infinite", "dilation_transparent", "dilation_background", "dilation_diffusion"]
SIZES = [None, 128, 256, 512, 1024, 2048, 4096, 8192]

_DOCUMENT_SUFFIXES = {"C": "BaseColor", "R": "Roughness", "M": "Metallic", "H": "Height",
                      "N": "Normal", "E": "Emissive", "O": "Opacity"}
_DOC = [{"name": "$mesh_$textureSet_" + _DOCUMENT_SUFFIXES[channel.key],
         "rgb" if channel.value_components == 3 else "l": channel.export_sources[0],
         **({"depth": "16"} if channel.key == "H" else {})}
        for channel in CHANNEL_DESCRIPTORS]
_DOC.append({"name": "$mesh_$textureSet_AO", "l": "ao"})

OUTPUT_TEMPLATES = {
    "Document channels + Normal + AO (No Alpha)": {"maps": _DOC},
    "Document channels + Normal + AO (With Alpha)": {"maps": [
        {"name": "$mesh_$textureSet_BaseColor", "rgb": "basecolor", "a": "opacity"}] + _DOC[1:6] + [_DOC[7]]},
    "Unreal Engine (Packed)": {"maps": [
        {"name": "T_$textureSet_BaseColor", "rgb": "basecolor"},
        {"name": "T_$textureSet_Normal", "rgb": "normal_directx"},
        {"name": "T_$textureSet_OcclusionRoughnessMetallic", "r": "ao", "g": "roughness", "b": "metallic"},
        {"name": "T_$textureSet_Emissive", "rgb": "emissive"},
        {"name": "T_$textureSet_Height", "l": "height", "depth": "16"}]},
    "Unity Universal Render Pipeline (Metallic Standard)": {"maps": [
        {"name": "$textureSet_BaseMap", "rgb": "basecolor", "a": "opacity"},
        {"name": "$textureSet_MetallicSmoothness", "r": "metallic", "g": "metallic", "b": "metallic", "a": "smoothness"},
        {"name": "$textureSet_Normal", "rgb": "normal_opengl"},
        {"name": "$textureSet_Occlusion", "l": "ao"},
        {"name": "$textureSet_Emission", "rgb": "emissive"},
        {"name": "$textureSet_Height", "l": "height", "depth": "16"}]},
    "Unity HD Render Pipeline (Metallic Standard)": {"maps": [
        {"name": "$textureSet_BaseMap", "rgb": "basecolor", "a": "opacity"},
        {"name": "$textureSet_MaskMap", "r": "metallic", "g": "ao", "b": "0", "a": "smoothness"},
        {"name": "$textureSet_Normal", "rgb": "normal_opengl"},
        {"name": "$textureSet_Emissive", "rgb": "emissive"},
        {"name": "$textureSet_Height", "l": "height", "depth": "16"}]},
    "glTF PBR Metal Roughness": {"maps": [
        {"name": "$mesh_$textureSet_baseColor", "rgb": "basecolor", "a": "opacity"},
        {"name": "$mesh_$textureSet_occlusionRoughnessMetallic", "r": "ao", "g": "roughness", "b": "metallic"},
        {"name": "$mesh_$textureSet_normal", "rgb": "normal_opengl"},
        {"name": "$mesh_$textureSet_emissive", "rgb": "emissive"}]},
    "Blender (Principled BSDF)": {"maps": [
        {"name": "$mesh_$textureSet_Base Color", "rgb": "basecolor"},
        {"name": "$mesh_$textureSet_Roughness", "l": "roughness"},
        {"name": "$mesh_$textureSet_Metallic", "l": "metallic"},
        {"name": "$mesh_$textureSet_Normal", "rgb": "normal_opengl"},
        {"name": "$mesh_$textureSet_Height", "l": "height", "depth": "16"},
        {"name": "$mesh_$textureSet_Emission", "rgb": "emissive"},
        {"name": "$mesh_$textureSet_Alpha", "l": "opacity"}]},
    "Sketchfab": {"maps": [
        {"name": "$mesh_$textureSet_BaseColor", "rgb": "basecolor"},
        {"name": "$mesh_$textureSet_Roughness", "l": "roughness"},
        {"name": "$mesh_$textureSet_Metallic", "l": "metallic"},
        {"name": "$mesh_$textureSet_Normal", "rgb": "normal_opengl"},
        {"name": "$mesh_$textureSet_AO", "l": "ao"},
        {"name": "$mesh_$textureSet_Emissive", "rgb": "emissive"},
        {"name": "$mesh_$textureSet_Opacity", "l": "opacity"}]},
    "Arnold (AiStandard)": {"maps": [
        {"name": "$mesh_$textureSet_BaseColor", "rgb": "basecolor"},
        {"name": "$mesh_$textureSet_Roughness", "l": "roughness"},
        {"name": "$mesh_$textureSet_Metalness", "l": "metallic"},
        {"name": "$mesh_$textureSet_Normal", "rgb": "normal_opengl"},
        {"name": "$mesh_$textureSet_Height", "l": "height", "format": "exr", "depth": "32f"},
        {"name": "$mesh_$textureSet_Emissive", "rgb": "emissive"},
        {"name": "$mesh_$textureSet_Opacity", "l": "opacity"}]},
    "PBR Specular Glossiness": {"maps": [
        {"name": "$mesh_$textureSet_Diffuse", "rgb": "diffuse", "a": "opacity"},
        {"name": "$mesh_$textureSet_Specular", "rgb": "specular"},
        {"name": "$mesh_$textureSet_Glossiness", "l": "glossiness"},
        {"name": "$mesh_$textureSet_Normal", "rgb": "normal_opengl"},
        {"name": "$mesh_$textureSet_AO", "l": "ao"},
        {"name": "$mesh_$textureSet_Height", "l": "height", "depth": "16"}]},
    "Mesh maps": {"maps": [
        {"name": "$mesh_$textureSet_ambient_occlusion", "l": "ao"},
        {"name": "$mesh_$textureSet_curvature", "l": "curvature"},
        {"name": "$mesh_$textureSet_thickness", "l": "thickness"},
        {"name": "$mesh_$textureSet_position", "rgb": "position"},
        {"name": "$mesh_$textureSet_world_space_normals", "rgb": "world_normal"},
        {"name": "$mesh_$textureSet_id", "rgb": "id"}]},
    # the three original Strata presets, unchanged file names
    "Strata: Unreal (BC / N DirectX / ORM)": {"maps": [
        {"name": "T_$project_BC", "rgb": "basecolor"},
        {"name": "T_$project_N", "rgb": "normal_directx"},
        {"name": "T_$project_ORM", "r": "ao", "g": "roughness", "b": "metallic"},
        {"name": "T_$project_H", "l": "height", "depth": "16"}]},
    "Strata: Unity (Albedo / Normal / Metallic+Smoothness)": {"maps": [
        {"name": "$project_Albedo", "rgb": "basecolor"},
        {"name": "$project_Normal", "rgb": "normal_opengl"},
        {"name": "$project_MetallicSmoothness", "r": "metallic", "g": "metallic", "b": "metallic", "a": "smoothness"},
        {"name": "$project_AO", "l": "ao"},
        {"name": "$project_Height", "l": "height", "depth": "16"}]},
    "Strata: Separate maps (OpenGL normal)": {"maps": [
        {"name": "$project_BaseColor", "rgb": "basecolor"},
        {"name": "$project_Roughness", "l": "roughness"},
        {"name": "$project_Metallic", "l": "metallic"},
        {"name": "$project_Normal", "rgb": "normal_opengl"},
        {"name": "$project_Height", "l": "height", "depth": "16"},
        {"name": "$project_AO", "l": "ao"}]},
}
for _n, _t in OUTPUT_TEMPLATES.items():
    _t.setdefault("name", _n)
    _t.setdefault("format", "png")
    _t.setdefault("depth", "8")

# Legacy list used by the original Export dialog: index -> template
EXPORT_PRESETS = ["Unreal Engine (BC / N DirectX / ORM)", "Unity (Albedo / Normal / Metallic+Smoothness)",
                  "Separate maps (OpenGL normal)"]
_LEGACY = ["Strata: Unreal (BC / N DirectX / ORM)", "Strata: Unity (Albedo / Normal / Metallic+Smoothness)",
           "Strata: Separate maps (OpenGL normal)"]

SOURCE_CHANNELS = {source: channel for channel in CHANNEL_DESCRIPTORS for source in channel.export_sources}
COLOR_SOURCES = {source for source, channel in SOURCE_CHANNELS.items() if channel.value_components == 3}
COLOR_SOURCES |= {"position", "world_normal", "id", "diffuse", "specular"}
SOURCES = sorted(set(SOURCE_CHANNELS) | COLOR_SOURCES | {"ao", "curvature", "thickness", "glossiness",
                                                       "smoothness", "specular_level", "coat", "coat_roughness", "displacement_meters", "0", "1", "0.5"})
BACKGROUND = {source: channel.composite_default for source, channel in SOURCE_CHANNELS.items()}
BACKGROUND["ao"] = 1.0
BACKGROUND["coat_roughness"] = .1


# ---------------------------------------------------------------------------------- templates I/O
def workflow_template(engine):
    """Derive outputs from the exact semantics consumed by viewport shaders."""
    workflow = engine.shader_workflow
    name = "PBR Specular Glossiness" if workflow["model"] == "spec_gloss" else "Blender (Principled BSDF)"
    template = copy.deepcopy(OUTPUT_TEMPLATES[name])
    template["name"] = "Active shader workflow"
    for semantic in ("coat", "coat_roughness"):
        if semantic in workflow["bindings"] or (semantic == "coat_roughness" and "coat" in workflow["bindings"]):
            template["maps"].append({"name": "$mesh_$textureSet_" + semantic, "l": semantic, "depth": "16"})
    if workflow["displacement_meters"]:
        template["maps"].append({"name": "$mesh_$textureSet_DisplacementMeters", "l": "displacement_meters", "format": "exr", "depth": "32f"})
    return template


def save_template(template: dict, path: str):
    with open(path, "w") as f:
        json.dump(template, f, indent=1)


def load_template(path: str) -> dict:
    with open(path) as f:
        t = json.load(f)
    t.setdefault("format", "png")
    t.setdefault("depth", "8")
    t.setdefault("name", os.path.splitext(os.path.basename(path))[0])
    return t
