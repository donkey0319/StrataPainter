# Status

Last consolidated 2026-12-14. Verification is local (Windows, RTX 4050). Nothing claims full Substance Painter parity.

## Done

All plan packages T00–T19, T21 and T22 are verified locally; T20 (release qualification) is in progress. Each area's contract and limits live in its doc (see [README](README.md)).

| Package | Area |
| --- | --- |
| T00–T02 | Baseline fixtures, safe export manifest, portable atomic projects and recovery |
| T03–T04 | Transactions and persistent IDs; channel descriptors |
| T05–T09 | Fill materials and projections, effects and masks, brushes and pressure, UV painting, baking/display/native shelf |
| T10–T13 | Memory budgets, OCIO color and tangents, native paint journal, mesh reimport |
| T14–T16, T21 | UDIM tiles, advanced baking, native procedural graphs and Painter import, automatic UV preparation |
| T17–T19 | Paths/ribbons/text/warp, user channels and shaders, Blender/GLB delivery and batch/extension API |
| T22 | In-app Codex/Claude Code assistant (source installs only) |
| Painter UX | Split view, baking mode, channel selector, effect rows, multi-layer drag, UV navigation, visual export template editor (v14) |
| Video work | Helmet (H1–H6), path/ribbon (E1–E6) and weathered-car C1–C2, C5 partial; see [tracker](YOUTUBE_FEATURE_TRACKER.md) |

## Open release gates (T20)

- Physical tablet (Windows Ink) check: never run. Procedure in [BRUSHES](BRUSHES.md).
- Linux/macOS GPU runtime and frozen PyInstaller builds are unqualified. Hosted CI runs static checks and the tracked UI suite on software OpenGL (Linux only); release builds pass a windowless import/data self-check, but no packaged build is exercised with a window or GPU.
- No release or tag may be created without the owner's request.

## Backlog

Take one bounded item, reproduce current behavior, extend the existing code, and prove it through the UI, save/reopen and export.

| Area | Remaining |
| --- | --- |
| Video tickets | C3 UV-border dirt, C4 rust runs, C5 rest, C6 weld bead, C7 bake options, C8 car checks; E/H qualification notes. See [tracker](YOUTUBE_FEATURE_TRACKER.md). |
| Polygon Fill | Quad/partial loops, topology-flow feedback, full through-selection |
| Bake visualization | Deformed cage overlay, high/low/cage view, auto rebake |
| Transform gizmos | W/E/R/Q drive only the fill projection; no world/object gizmos or surface snapping |
| Brushes | Low-flow baseline failure; resumed-stroke accumulation; temporary modifiers; tablet modes |
| Tiles | Tiled clone/smudge/quick mask; changed-layout tiled reimport ([TILES](architecture/TILES.md)) |
| Rendering | OIT, transmission/scattering/anisotropy, tessellated displacement |
| Substance | Proprietary graph evaluation; arbitrary `.spp` fidelity |
| Assets UX | Breadcrumbs, family filters, favorites, all drop modifiers; native and Substance shelves are separate |
| Delivery | PSD layers, USD, Unreal/Unity setup integrations |
| Visual identity | Exact typography/icon metrics, menu order, hover states |
