# Native project persistence and recovery

Strata saves projects as ZIP archives containing `project.json`, `data.npz` and
optional content-addressed resource members. A save uses the lowest schema version
its features need: v3 for the baseline, up to v16 (see the version table in
[README](README.md)). The reader accepts v1–v16. Unsupported future versions are
rejected before the current project is replaced.

Optional schema v14 adds project-owned export configuration: the resolved template,
destination, selected set identities, map overrides, format/depth, output size and
padding. Save settings or a successful export records it as undoable document
metadata. It restores without writing any output. Projects without this optional
configuration retain their prior minimum version. Older readers explicitly
reject v14. See EXPORT.md.

Version 4 adds validated per-effect mask-paint arrays. Projects without these
effects continue to save as v3. See [effect storage and compatibility](EFFECTS.md).

## Engine operations

Desktop Save, Save As, portable saves and recovery snapshots capture project data
on the graphics thread, then compress, write and verify the archive on a worker.
The window continues rendering a save-stage/elapsed-time overlay; editing and
project replacement wait for completion. Save-before-close, quit and replacement
continue only after verified publication. Failures retain unsaved state and show
the save-error dialog. Snapshot capture still briefly occupies the graphics thread.

## Archive speed

`data.npz` stays a standard npz, so `np.load` and older Strata builds read new
saves. `project/archivecodec.py` writes it with level-1 deflate in 4 MiB chunks
compressed on the shared CPU pool (`core/parallel.py`), concatenated into one valid
deflate stream per member, with a private ZIP extra field (ID 0x5354) listing chunk
sizes so opening inflates the chunks in parallel. Members without that field
(NumPy-written or older saves) inflate as single streams, in parallel with each
other. Every member is checked against its CRC-32, exact size and a deflate-ratio
bound before use.

Compressed members are cached in memory (LRU, 512 MiB) by their exact `.npy`
header and the SHA-256 of their bytes, so a save only compresses arrays that
changed since the last save or open. Opening fills the cache from chunked members
and from single-stream members up to 64 MiB; larger single streams are re-chunked
in the background, and are cached only if their bytes did not change meanwhile.
Validation reuses the SHA-256 digests decoding computed for that cache (each bake
cache is hashed once per open), checks finiteness and checks journal checkpoints in
parallel; a checkpoint whose bytes were already validated is not decoded again.
Journal operation provenance is validated once per open: restoring the project
reuses the archive reader's verdict (`Journal.load(operations_validated=True)`),
while mesh reimport, which builds a new journal, still validates it.

Timing scales with project data. A 2048² project with nine bake maps and a
painted layer (about 350 MB of arrays) opens in about 0.8–1 s and saves in
about 1.5 s on a 16-thread laptop CPU; the first open of a save made before
bake caches used texture dtypes (602 MB, single-stream members) takes about 2 s. Check a real project with
`python -m verification.archive --project P.strata --budget 1.0`; it never
writes P.

The synchronous engine API remains available. Integrations can call
`prepare_save(path, portable=False, commit=True)` on the graphics thread, pass the
returned CPU metadata/arrays/blobs to `projectio.atomic_write`, then call
`finish_save(snapshot)` on the owning thread after successful publication. It
returns false rather than marking newer edits saved if the document changed.
`atomic_write(..., progress=callback)` reports archive stages without accessing GL.

```python
engine.save(path)                         # atomic save, external references allowed
engine.save(path, portable=True, backups=3)
engine.autosave(recovery_path, backups=3) # portable snapshot, does not mark saved
engine.load(path)                         # transactional CPU and GPU restoration
engine.relink_resources({resource_id: replacement_path})
engine.mark_modified()                   # recovery/import must still prompt to save
```

`save()` preserves its existing default behavior of not collecting all external
dependencies. `portable=True` embeds referenced bitmap maps, image alphas,
stencils, projection images, the environment and file-based high-poly sources.
Previously embedded resources remain embedded when an ordinary save follows a
portable load; temporary extraction paths are never saved as permanent sources.
Built-in brush alphas and `bake:` mesh-map references are not external files.

Resources have a SHA256 content ID, original source path, optional project-relative
fallback, byte length, roles and an optional embedded archive member. Different
Windows drives use an absolute fallback instead of an invalid relative path.
Archive resources are validated by hash and length and written only to generated
safe filenames in an owned temporary directory; archive paths are never extracted
blindly. Extracted files live for the project session. New projects retain brush
and environment dependencies that intentionally carry over, including their
embedded files, while dropping unrelated project resource records.

`engine.project_resources` lists resource dictionaries with `id`, `source`,
`resolved`, `roles`, `embedded` and `status`. Status is `available`, `embedded`,
`changed` or `missing`. `engine.project_diagnostics` contains dictionaries with
`code`, `severity`, `message` and resource identifiers/source paths where relevant.

Relinking accepts resource IDs or known source/resolved paths. Unknown references
are errors. Replacements are checked before live paths change: bitmap resources
must decode and high-poly meshes must parse. The environment is prepared before
its previous texture is replaced. Relinking marks the project modified and keeps
existing baked maps; rebaking is a separate explicit operation. Relinking is one
undo step; undo restores the previous resource paths.

## Baked maps and provenance

The archive stores baked-map pixels with shape, GPU storage type and SHA256 checks.
Pixels are saved in the texture's own dtype (`uint8` for f1, `float16` for f2,
`float32` for f4), so saving and reopening are exact with no conversion; older
float32 caches still open (converted on upload as before) and resave in that dtype.
The low-poly mesh normalization transform is preserved. Texture sets restore their
own bake settings and maps independently, even when display names are duplicated.

At bake time the engine records a settings snapshot and high-poly source content
hashes. The cache fingerprint includes mesh arrays, actual baked settings,
source hashes, resolution, material assignments and normalization transform.
Changing the current settings or source file without rebaking does not relabel
the saved cache as a newly generated result. On load, the retained cache can be
reported stale while the current settings remain editable.

Missing or changed external high-poly sources do not silently replace a valid
saved bake with a low-poly bake. An in-memory high-poly source can also retain its
cached output after reopening, but its geometry is not serialized as a source.
These cases produce diagnostics. Explicit rebake refuses configured sources
that cannot be reconstructed; relink them or explicitly clear them first.

## Failure behavior

When a project has unsaved edits, opening another archive, creating a project,
or importing a Painter project asks whether to save, discard, or cancel. This
also covers archives opened by dropping a file onto the window. Save and Continue
switches projects only after the save succeeds. Cancelling the file picker keeps
the current project open.

Failed manual project saves show a dialog with the destination when available
and the error. The project remains open so you can choose a different destination
with Save As or retry after resolving the error.

Saving validates the snapshot when it is captured, writes a sibling temporary
archive, flushes it, re-reads it and requires the member list, metadata and every
byte of the data member to match what was encoded, then replaces the destination
only after success. With `backups=N`, previous archives rotate
through `.bak1` to `.bakN`. The existing destination remains present if the new
archive cannot be written or published. Autosaves use this same writer and always
collect portable resources without changing the user's saved/modified marker.

Loading validates metadata, versions, mesh and paint dimensions, numeric arrays,
instance references, resource members and cached-map payloads before GPU work.
Restoration then owns separate mesh, layer, compositor, resource and paint
objects on the existing context. Failures release staged resources and preserve
the open project. Success keeps the Engine and Brush object identities so UI
commands retain valid references.

The UI recovery controller owns timing, sidecar session/source information,
recovery selection and user-facing dialogs. Restoring an autosave must call
`mark_modified()` and restore the intended user project path rather than making
the recovery snapshot the normal save destination.

## Limits

Portable save cannot embed an already-missing file, and cached high-poly maps cannot reconstruct missing source geometry.
