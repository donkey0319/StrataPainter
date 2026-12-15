# Document edits and persistent identities

Persistent IDs are optional metadata from archive v3; older projects remain readable.

## Edit boundaries

Document controls use `Engine.begin_edit(targets, label)`, `set_properties(target, **values)`, and `commit_edit()` or `cancel_edit()`. `set_property(target, name, value)` is the single-field convenience method. Calling a setter without an active edit creates a discrete transaction. Targets must belong to the open document. Brush presets and viewport settings are session controls rather than document transactions.

A slider drag or text edit has one history entry. Compound actions such as applying a material to selected layers share one transaction. Escape restores the captured values; returning to the initial value produces no entry. Cancel and ineffective edits preserve the redo branch. Nested generator and projection objects retain their identity during restoration. Metadata snapshots exclude GPU storage, tree membership and identity fields; those remain engine-owned operations.

Undo and redo invalidate the compositors that depend on changed objects, including shared definitions in other texture sets. Property, tree, raster, quick-mask and resource history restore their document revisions so undo can return to the saved state. Revision numbers remain unique when a new edit replaces a redo branch.

## Identity contract

`pid` is a persisted UUID expressed as 32 lowercase hexadecimal characters. Layers, effects and texture sets keep this identity through save/reopen. Existing integer `uid` values remain process-local UI handles. Archive `_id` and `_instance` values continue to encode storage and shared definitions; they are separate from persistent identity.

Archives without IDs generate them on restore and keep them on the next save. Validation rejects malformed or duplicate `pid`s on full definitions; `instance` entries reuse the referenced definition.

Content anchors are defined by their effect `pid`; mask anchor effects store it in `params.source_pid`. `bind_anchor_references` migrates a legacy name only when it identifies exactly one definition; once bound, renaming cannot retarget. Missing, ambiguous, forward and cyclic references produce diagnostics (`Compositor.anchor_diagnostics`). Each compositor evaluation clears anchor captures, so an unavailable source evaluates black instead of reusing a previous frame. Trees with anchors use complete evaluation.

Copy a forest with `Engine.clone_layers(layers)` rather than cloning roots independently. `renew_persistent_ids` remaps internal references to the copies; external references keep their target. Library and converted-material insertion also renew IDs so repeated drops stay independent.

## Instance storage

Material instances share their definition, so parameter changes affect every instance. GPU paint and mask storage is resolution-dependent. Sharing raster storage across differently sized texture sets is rejected before mutation; resize and mask creation must enforce the same restriction. Duplicate a layer when independent storage is needed. This guard is an interim storage policy, not independent raster-instance support.
