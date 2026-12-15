# Memory, history and canonical rasters (T10)

Settings > Memory and history exposes estimated live/peak texture use, retained
history bytes and configurable texture/history/step limits. Applying smaller
history limits releases older steps. Allocation is checked before creating each
texture. Budget failures preserve pixels/history/resolution where applicable;
viewport failure restores an active stroke and leaves controls usable. Applying
a usable budget resumes preview. Undo allocation failure retains its entry.

Paint channels allocate on demand; read-only compositor lookup uses transparent
defaults. Four-channel strokes allocate/snapshot only those four channels.
Compact MRT variants preserve existing shader math. A GPU reduction computes
changed bounds, reads only its final 1x1 result and retains cropped snapshots.
Undo/redo patch exact integer pixel regions. No-op strokes add no history; a
compaction allocation failure can retain the existing full snapshot as fallback.
Polygon fill also allocates/snapshots only enabled channels.

History includes deleted layers, masks, bake/environment snapshots and cropped
paint data. Explicit release and collection update texture accounting. Purpose
labels identify authored channels, strokes, scratch and history. Estimates count
base-level GPU.texture allocations; depth, buffers, mip levels, shader objects,
driver overhead and dedicated residency are excluded. Evaluation records CPU
submission timings/pass counts; the profiling script synchronizes GPU execution.
Project close/history eviction release owned resources. Existing incremental
evaluation below an edited root is retained, and shared paint edits invalidate
all owning sets. Each set owns its composited output buffers.

Shared rasters retain one authored `raster_res`; each set evaluates that source
at its own resolution. Resizing one set preserves a shared source. Painting
through either instance updates the same source and both outputs. Shared masks
and paint effects follow that canonical size. Independent duplication resamples
to the target set. Higher-resolution evaluation is honestly resampling; journal
replay remains T12.

**Cross-resolution canonical raster projects require format v5.** Ordinary projects
remain v3; ordinary independent mask-paint projects remain v4. v1–v4 remain
readable. Legacy archive validation still rejects unsupported cross-resolution
arrays without v5 metadata. Previous runtime guard tests now assert successful
canonical sharing/per-set evaluation; frozen fixture assertions were unchanged.

## Budgets

Defaults: 5120 MiB textures, 1536 MiB history, 24 history steps. Measured on an RTX 4050 (6 GiB): 4K four-channel painting peaks ~4.1 GiB (T00 baseline was ~6.4 GiB). Smaller GPUs need lower settings; over-budget work must fail with an actionable message. Stroke initialization runs a non-reserving compound budget check (`strata/project/memory.py`, `strata/paint/painter/`) before allocating targets, snapshots or lazy channels, so a rejected stroke leaves no empty channels. Admission cannot predict untracked driver memory.
