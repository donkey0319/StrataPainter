"""Export manifest planning: entries, template validation and file naming."""
from __future__ import annotations
import copy
import json
import os
import re
from dataclasses import dataclass
import numpy as np
from ...core.imageio import FORMATS, EXT
from ...core.system import has_invalid_path_characters
from ...stack.userchannels import is_user
from .templates import COLOR_SOURCES, OUTPUT_TEMPLATES, PAD, PADDING, SOURCES, _LEGACY, load_template
from .pixels import _expand


@dataclass(frozen=True)
class ExportEntry:
    set_index: int
    set_key: str
    set_name: str
    source_resolution: int
    resolution: int
    path: str
    format: str
    depth: str
    mapping: dict
    kind: str = "texture"
    tile: tuple[int, int] | None = None


@dataclass(frozen=True)
class ExportManifest:
    folder: str
    template: str
    padding: str
    dilation: int
    entries: tuple[ExportEntry, ...]
    mesh_identity: int
    color_identity: str | None = None
    semantics_identity: str | None = None


def _semantics_identity(engine):
    from ...stack.userchannels import DEFAULT_WORKFLOW
    definitions = getattr(engine, "user_channels", {})
    workflow = getattr(engine, "shader_workflow", DEFAULT_WORKFLOW)
    return json.dumps([definitions, workflow],sort_keys=True) if definitions or workflow != DEFAULT_WORKFLOW else None


def _template(template):
    if isinstance(template, str):
        return copy.deepcopy(OUTPUT_TEMPLATES[template] if template in OUTPUT_TEMPLATES else load_template(template))
    if not isinstance(template, dict):
        raise ValueError("An export template must be a template name, JSON path or dictionary")
    return copy.deepcopy(template)


def _mapping_check(mapping):
    if not isinstance(mapping, dict) or not isinstance(mapping.get("name"), str) or not mapping["name"]:
        raise ValueError("Every output map needs a nonempty name")
    specs = {k: mapping[k] for k in ("rgb", "rgba", "r", "g", "b", "a", "l") if k in mapping}
    if not specs:
        raise ValueError(f"Output {mapping['name']} has no channel sources")
    if sum(k in specs for k in ("rgb", "rgba", "l")) > 1 or \
            (any(k in specs for k in ("rgb", "rgba", "l")) and any(k in specs for k in ("r", "g", "b"))):
        raise ValueError(f"Output {mapping['name']} mixes incompatible channel layouts")
    for key, spec in specs.items():
        if not isinstance(spec, str):
            raise ValueError(f"Invalid source in {mapping['name']}")
        base, dot, component = spec.partition(".")
        # Numeric constants contain a decimal point and are themselves sources.
        if spec in SOURCES:
            base, component, dot = spec, "", ""
        if (base not in SOURCES and not is_user(base)) or (dot and component not in ("r", "g", "b")):
            raise ValueError(f"Unknown export source {spec!r}")
        if dot and (key in ("rgb", "rgba") or (base not in COLOR_SOURCES and component != "r")):
            raise ValueError(f"Source {spec!r} is not valid for {key}")


def _filename(name):
    if not name or name in (".", "..") or re.search(r'[<>:"/\\|?*\x00-\x1f]', name) or name.endswith((".", " ")):
        raise ValueError(f"Invalid output filename {name!r}; use a filename without directories")
    if "$" in name:
        raise ValueError(f"Unknown filename token in {name!r}")
    stem = name.split(".", 1)[0].upper()
    if stem in {"CON", "PRN", "AUX", "NUL", "CLOCK$"} or re.fullmatch(r"(?:COM|LPT)[1-9]", stem):
        raise ValueError(f"Reserved output filename {name!r}")


def build_export_manifest(engine, folder: str, template="Unreal Engine (Packed)", file_format=None,
                          depth=None, size=None, padding="infinite", dilation=PAD,
                          texture_sets=None, project=None, shader_json=False, overrides=None) -> ExportManifest:
    """Resolve and validate all outputs without GL calls, writes or project mutation.

    Names are portable leaf filenames. Collisions are rejected case-insensitively
    even on case-sensitive hosts, so a project can be delivered to Windows safely.
    Built-in legacy templates append the set name when exporting several sets.
    """
    if not getattr(engine, "mesh", None) or not engine.sets:
        raise ValueError("No project to export")
    if not isinstance(folder, (str, os.PathLike)) or not os.fspath(folder).strip():
        raise ValueError("Choose an export folder")
    folder = os.path.abspath(os.fspath(folder))
    if "\x00" in folder or (os.path.exists(folder) and not os.path.isdir(folder)):
        raise ValueError("Export folder is invalid or is a file")
    if has_invalid_path_characters(folder):
        raise ValueError("Export folder contains invalid characters")
    parent = folder
    while not os.path.exists(parent):
        ancestor = os.path.dirname(parent)
        if ancestor == parent:
            break
        parent = ancestor
    if os.path.exists(parent) and not os.path.isdir(parent):
        raise ValueError("An export folder parent is a file")
    if padding not in PADDING:
        raise ValueError(f"padding must be one of {PADDING}")
    if isinstance(dilation, bool) or not isinstance(dilation, int) or dilation < 0:
        raise ValueError("Dilation must be a nonnegative integer")
    if size is not None and (isinstance(size, bool) or not isinstance(size, int) or size <= 0):
        raise ValueError("Export size must be a positive integer")
    original = template
    template = _template(template)
    if not isinstance(template.get("maps"), list) or not template["maps"]:
        raise ValueError("An export template needs a nonempty maps list")
    selected = list(range(len(engine.sets))) if texture_sets is None else list(texture_sets)
    if not selected:
        raise ValueError("Select at least one texture set")
    indices = []
    for s in selected:
        if isinstance(s, str):
            matches = [i for i, ts in enumerate(engine.sets) if ts.name == s]
            if len(matches) != 1:
                raise ValueError(f"Texture set name {s!r} is missing or ambiguous; use its index")
            s = matches[0]
        if isinstance(s, bool) or not isinstance(s, (int, np.integer)) or not 0 <= int(s) < len(engine.sets):
            raise ValueError(f"Invalid texture set index {s!r}")
        if int(s) in indices:
            raise ValueError("A texture set was selected more than once")
        indices.append(int(s))
    entries, paths = [], set()
    legacy_multi = isinstance(original, str) and original in _LEGACY and len(indices) > 1

    def add(entry):
        _filename(os.path.basename(entry.path))
        canonical = os.path.normpath(os.path.abspath(entry.path)).casefold()
        if canonical in paths:
            raise ValueError(f"Duplicate export path: {entry.path}. Include $textureSet and use distinct set names.")
        if os.path.isdir(entry.path):
            raise ValueError(f"Output path is an existing directory: {entry.path}")
        paths.add(canonical)
        entries.append(entry)

    for si in indices:
        ts = engine.sets[si]
        key = str(getattr(ts, "key", si))
        for m in template["maps"]:
            _mapping_check(m)
            for slot in ("rgb", "rgba", "r", "g", "b", "a", "l"):
                source = m.get(slot, "").partition(".")[0]
                if is_user(source) and source not in getattr(engine, "user_channels", {}):
                    raise ValueError("Undeclared user export source: " + source)
            ov = (overrides or {}).get(m["name"], {})
            if not ov.get("enabled", m.get("enabled", True)):
                continue
            fmt = str(file_format or ov.get("format") or m.get("format") or template.get("format", "png")).lower()
            dep = str(depth or ov.get("depth") or m.get("depth") or template.get("depth", "8"))
            if fmt not in FORMATS:
                raise ValueError(f"Unknown format {fmt}")
            if dep not in {d for ds in FORMATS.values() for d in ds}:
                raise ValueError(f"Unknown bit depth {dep}")
            if dep not in FORMATS[fmt]:
                dep = FORMATS[fmt][-1] if dep in ("16", "32f", "16f") else FORMATS[fmt][0]
            name = _expand(m["name"], engine, ts, project)
            if legacy_multi:
                name += "_" + _expand("$textureSet", engine, ts)
            tiled = getattr(ts, "tiles", None)
            addresses = ts.tile_addresses if tiled is not None else (None,)
            for address in addresses:
                udim = str(address.udim if address is not None else 1001)
                tile_name = name.replace("$udim", udim)
                if tiled is not None and "$udim" not in name:
                    tile_name += "_" + udim
                _filename(tile_name)
                add(ExportEntry(si, key, ts.name, int(ts.res), size or int(ts.res),
                                os.path.join(folder, tile_name + EXT[fmt]), fmt, dep, copy.deepcopy(m),
                                tile=tuple(address.to_list()) if address is not None else None))
        if shader_json:
            name = _expand("$mesh_$textureSet", engine, ts, project) + "_material.json"
            _filename(name)
            add(ExportEntry(si, key, ts.name, int(ts.res), size or int(ts.res),
                            os.path.join(folder, name), "json", "", {}, "material"))
    if not entries or not any(e.kind == "texture" for e in entries):
        raise ValueError("Enable at least one output map")
    pipeline = getattr(engine, "color", None)
    identity = pipeline.cache_id if pipeline is not None and pipeline.managed else None
    # Group maps by tile so only one detached tile evaluation is resident at a time.
    if any(entry.tile is not None for entry in entries):
        entries.sort(key=lambda entry: (indices.index(entry.set_index), entry.kind == "material",
                                        1001 + entry.tile[0] + 10 * entry.tile[1] if entry.tile else 0))
    return ExportManifest(folder, str(template.get("name", "Custom")), padding, dilation, tuple(entries), id(engine.mesh), identity, _semantics_identity(engine))
