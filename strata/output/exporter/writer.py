"""Export writing: staged, atomic publication of textures and meshes."""
from __future__ import annotations
import json
import os
import shutil
import tempfile
from contextlib import contextmanager, ExitStack
import numpy as np
from ...core.imageio import EXT, write_image
from .manifest import ExportManifest, _semantics_identity, build_export_manifest
from .templates import PAD, _LEGACY
from .pixels import _SetData, _compose, _resize


class _RollbackFailure(RuntimeError):
    pass


@contextmanager
def _export_stage(folder):
    stage = tempfile.mkdtemp(prefix=".strata-export-", dir=folder)
    preserve = False
    try:
        yield stage
    except _RollbackFailure as ex:
        preserve = True
        raise RuntimeError(f"{ex}. Recovery files retained in {stage}") from ex
    finally:
        if not preserve:
            # Only remove the exact temporary child that this operation created.
            if os.path.dirname(os.path.abspath(stage)) != os.path.abspath(folder) or not os.path.basename(stage).startswith(".strata-export-"):
                raise RuntimeError("Unexpected export staging path")
            shutil.rmtree(stage)


def _publish(staged):
    """Publish a fully staged batch, restoring previous outputs if promotion fails."""
    moved = []
    try:
        for source, destination, backup in staged:
            if os.path.isdir(destination):
                raise OSError(f"Output path became a directory: {destination}")
            previous = os.path.lexists(destination)
            if previous:
                os.replace(destination, backup)
            state = [destination, backup, previous, False]
            moved.append(state)
            os.replace(source, destination)
            state[3] = True
    except Exception:
        errors = []
        for destination, backup, previous, published in reversed(moved):
            try:
                if published:
                    os.remove(destination)
                if previous:
                    os.replace(backup, destination)
            except OSError as ex:
                errors.append(str(ex))
        if errors:
            raise _RollbackFailure("Export publication and rollback failed: " + "; ".join(errors))
        raise


def write_export_manifest(engine, manifest: ExportManifest) -> list[str]:
    """Evaluate and stage every output before replacing any destination file."""
    # Refuse stale previews after a project/set change, before creating a folder.
    if id(engine.mesh) != manifest.mesh_identity:
        raise ValueError("The project changed; refresh the export preview")
    pipeline = getattr(engine, "color", None)
    identity = pipeline.cache_id if pipeline is not None and pipeline.managed else None
    if identity != manifest.color_identity:
        raise ValueError("Color interpretation changed; refresh the export preview")
    if _semantics_identity(engine) != manifest.semantics_identity:
        raise ValueError("Shader/channel interpretation changed; refresh the export preview")
    for e in manifest.entries:
        if e.set_index >= len(engine.sets):
            raise ValueError("The project changed; refresh the export preview")
        ts = engine.sets[e.set_index]
        if ts.name != e.set_name or str(getattr(ts, "key", e.set_index)) != e.set_key or ts.res != e.source_resolution:
            raise ValueError("The texture sets changed; refresh the export preview")
        if e.kind == "texture":
            tiled = getattr(ts, "tiles", None)
            addresses = {tuple(address.to_list()) for address in ts.tile_addresses} if tiled is not None else {None}
            if e.tile not in addresses:
                raise ValueError("The material tiles changed; refresh the export preview")
    engine.dirty = True
    if hasattr(engine, "end_stroke"):
        engine.end_stroke()
    engine.update()
    os.makedirs(manifest.folder, exist_ok=True)
    with _export_stage(manifest.folder) as stage, ExitStack() as evaluation:
        pending, data, active_set = [], None, None
        engine.evaluation_report = []
        for i, e in enumerate(manifest.entries):
            staged = os.path.join(stage, f"out-{i}" + (".json" if e.kind == "material" else EXT[e.format]))
            if e.kind == "material":
                maps = [os.path.basename(m.path) for m in manifest.entries
                        if m.set_index == e.set_index and m.kind == "texture"]
                with open(staged, "w", encoding="utf-8") as f:
                    json.dump({"texture_set": e.set_name, "template": manifest.template,
                               "normal_strength": engine.normal_strength, "resolution": e.resolution,
                               "maps": maps}, f, indent=1)
            else:
                evaluation_key = (e.set_index, e.resolution, e.tile)
                if active_set != evaluation_key:
                    evaluation.close()
                    ts = engine.sets[e.set_index]
                    if e.tile is not None:
                        ts = evaluation.enter_context(engine.evaluate_tile(e.tile, e.set_index, e.resolution))
                    elif e.resolution != ts.res and hasattr(engine, "journal"):
                        from ...stack.evaluation import evaluate_set
                        ts, report = evaluation.enter_context(evaluate_set(engine, ts, e.resolution))
                        engine.evaluation_report.extend(report)
                    data = _SetData(engine, ts, manifest.padding, manifest.dilation)
                    active_set = evaluation_key
                img = _compose(data, e.mapping, e.format)
                if manifest.padding == "dilation_transparent":
                    alpha = data.cov_dil.astype(np.float32)
                    img = np.dstack([img, alpha]) if img.shape[2] in (1, 3) else img
                if e.resolution != img.shape[1]:
                    img = _resize(img, e.resolution)
                write_image(staged, img, e.depth)
            pending.append((staged, e.path, os.path.join(stage, f"backup-{i}")))
        _publish(pending)
    return [e.path for e in manifest.entries]


# ---------------------------------------------------------------------------------- export
def export_textures(engine, folder: str, template="Unreal Engine (Packed)", file_format: str | None = None,
                    depth: str | None = None, size: int | None = None, padding: str = "infinite",
                    dilation: int = PAD, texture_sets=None, project: str | None = None,
                    shader_json: bool = False, overrides: dict | None = None) -> list[str]:
    """Export texture sets through an output template.

    template: name in OUTPUT_TEMPLATES, a template dict, or a path to a template JSON.
    file_format / depth: force one format for every map (else per-map, else the template's).
    size: output resolution (None = each texture set's own). padding: one of PADDING.
    texture_sets: indices or names to export (None = all). overrides: {map name pattern: {"enabled":
    bool, "format":, "depth":}}. Returns the written paths."""
    manifest = build_export_manifest(engine, folder, template, file_format, depth, size, padding,
                                     dilation, texture_sets, project, shader_json, overrides)
    return write_export_manifest(engine, manifest)


def export(engine, folder: str, preset: int = 0, name: str | None = None) -> list[str]:
    """Original Strata entry point: preset indexes EXPORT_PRESETS."""
    return export_textures(engine, folder, _LEGACY[int(preset)], padding="infinite", project=name)


def export_mesh(engine, path: str, coordinates="normalized"):
    """Write the project mesh as OBJ (positions, UVs, normals; one group per texture set)."""
    m = engine.mesh
    if coordinates not in ("normalized", "source", "meters"):
        raise ValueError("Mesh coordinates must be normalized, source or meters")
    positions = m.positions
    if coordinates != "normalized":
        center, scale = m.extra.get("xform", ([0, 0, 0], 1.))
        if not np.isfinite(scale) or scale <= 0 or np.asarray(center).shape != (3,) or not np.isfinite(center).all():
            raise ValueError("Invalid source coordinate transform")
        positions = positions / float(scale) + np.asarray(center)
        if coordinates == "meters":
            from ...geometry.uvprep import meters_per_project_unit
            positions = positions * meters_per_project_unit(m) * float(scale)
    with open(path, "w") as f:
        f.write(f"# Strata export: {m.name}\n")
        f.write(f"# coordinates: {coordinates}; source unit: {m.extra.get('physical', {}).get('unit', 'unspecified')}\n")
        for p in positions:
            f.write(f"v {p[0]:.6f} {p[1]:.6f} {p[2]:.6f}\n")
        for t in m.uvs:
            f.write(f"vt {t[0]:.6f} {t[1]:.6f}\n")
        for n in m.normals:
            f.write(f"vn {n[0]:.6f} {n[1]:.6f} {n[2]:.6f}\n")
        for ts in engine.sets:
            f.write(f"g {ts.name}\nusemtl {ts.name}\n")
            for tri in m.indices[ts.tri_ids] + 1:
                a, b, c = tri
                f.write(f"f {a}/{a}/{a} {b}/{b}/{b} {c}/{c}/{c}\n")
    return path
