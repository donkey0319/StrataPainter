# Substance Painter workflows on YouTube

For ProductionCrate's weathered car, see the [implementation tickets and frame log](WEATHERED_CAR_IMPLEMENTATION_HANDOFF.md).

For J Hill's helmet workflow, see the [frame-based effect audit](HELMET_EFFECT_AUDIT.md).

December 14, 2026 · StrataPainter baseline `e629944`

Start with **E1** for precise placement and **E2** for outlines. Both improve multiple steps in the two path tutorials. **E3** addresses the missing input in the artist's wear workflow. Priorities reflect the cost of reproducing these examples, not a survey of usage frequency.

The log follows English YouTube transcripts. Links jump to the relevant narration. The StrataPainter routes come from desktop controls, rendering code and existing qualification notes. A small CPU check is described below. These are not end-to-end desktop replays or visual matches.

**Available** means there is a desktop route to the stated outcome. **Hard** means manual reconstruction or an external tool is involved. **Missing** means the particular editable operation has no equivalent in the inspected controls.

## 1. Stitch a bag and make wear follow surface details

Ghost Studios, [Elevate Your Textures with Anchor Points in Substance Painter](https://www.youtube.com/watch?v=nrNDxkm2zGY)

| Time | Artist operation | StrataPainter route and outcome |
| --- | --- | --- |
| [01:07](https://www.youtube.com/watch?v=nrNDxkm2zGY&t=67s) | Put thread color on a fill and paint the stitch pattern into a black mask so the thread can be recolored. | **Available.** Add a fill, black mask and mask paint effect. Supply a stitch alpha. Change the fill color after painting. For editable placement use a Path with a tip and adjust spacing. |
| [03:54](https://www.youtube.com/watch?v=nrNDxkm2zGY&t=234s) | Name the stitch mask and reuse it for an indentation. | **Available.** Add a mask anchor after the paint. For a Path enable Final authored coverage. On a later Height-only fill, select that source in a mask anchor reference and lower Height. |
| [07:16](https://www.youtube.com/watch?v=nrNDxkm2zGY&t=436s) | Exclude the stitch area from leather relief, then soften the transition around the thread. | **Available.** Keep the source earlier in the stack. Reference it in the leather height mask, invert the result and tune Levels and Blur on the receiving masks. Move a stitch and check both masks. |
| [11:44](https://www.youtube.com/watch?v=nrNDxkm2zGY&t=704s) | Feed stamped normal detail into a generator so wear follows the added relief. | **Available** for curvature-based wear. Add a content anchor on the normal source. On a later mask generator choose Edge Wear, enable Use normal anchor and tune Micro normal strength. |
| [14:43](https://www.youtube.com/watch?v=nrNDxkm2zGY&t=883s) | Select a height detail's mask as the generator's micro-height input so rust responds around the detail. | **Missing · E3.** A mask reference can restrict rust directly. It cannot supply local height curvature to the generator alongside the normal input. |

See [mask capture and generator semantics](EFFECTS.md), [effect controls](../strata/ui/effects.py) and [curvature calculation](../strata/shaders.py). A mask anchor and a content anchor serve different purposes here.

## 2. Outline a filled shape without tracing it twice

Adobe Substance 3D, [New Path Tool Features & Improvements](https://www.youtube.com/watch?v=exE0-1ftNeE)

| Time | Artist operation | StrataPainter route and outcome |
| --- | --- | --- |
| [00:30](https://www.youtube.com/watch?v=exE0-1ftNeE&t=30s) | Close a curved shape, then inspect whether it also appears on the back. | **Hard · E4.** Layer → Paths, ribbons and text → New region. Approximate curves with extra points. Check the UV layout for overlaps. This region uses UV coverage, so the video's projection depth values do not transfer. |
| [01:35](https://www.youtube.com/watch?v=exE0-1ftNeE&t=95s) | Draw straight segments and close a jagged fill. | **Available.** Click the vertices of a simple polygon on one connected UV chart and choose Create object. Region closes the last edge. |
| [02:22](https://www.youtube.com/watch?v=exE0-1ftNeE&t=142s) | Duplicate the fill, convert the copy into an outline and reduce its width. | **Hard · E2.** A duplicate remains a region. Manually retrace with New path and return to the first point. A coverage reference alone fills the interior. |
| [04:07](https://www.youtube.com/watch?v=exE0-1ftNeE&t=247s) | Snap points to vertices, edges or midpoints, then constrain segment angles. | **Hard · E1.** Zoom and click by eye. Use Move point for corrections. Surface picking identifies a triangle but leaves the precise location to the artist. |

## 3. Run text, seams and graphics along a ribbon

Adobe Substance 3D, [New Ribbon Paths in Substance 3D Painter](https://www.youtube.com/watch?v=3zgD-wwANCs)

| Time | Artist operation | StrataPainter route and outcome |
| --- | --- | --- |
| [02:47](https://www.youtube.com/watch?v=3zgD-wwANCs&t=167s) | Fit lettering inside a curved ribbon. | **Hard · E5.** For a fixed caption, prepare a text bitmap externally and map it along a ribbon. The editable text label uses UV or planar placement. Changing the bitmap caption requires another render. |
| [03:42](https://www.youtube.com/watch?v=3zgD-wwANCs&t=222s) | Follow mesh vertices around a seam, retaining sharp turns and smoothing others. | **Hard · E1, E4.** Place points manually and subdivide bends by hand. Split the stroke at disconnected UV charts. |
| [04:27](https://www.youtube.com/watch?v=3zgD-wwANCs&t=267s) | Adjust strip width and align a directional graphic. | **Available.** Create a ribbon, assign a directional bitmap, adjust Path width and Path repeat, then rotate the fill mapping as needed. |
| [04:45](https://www.youtube.com/watch?v=3zgD-wwANCs&t=285s) | Change corner joins and fit whole arrows between turns without distorting their ends. | **Hard · E6.** Split at corners and tune repeat per piece. The current mapping divides cumulative UV distance by repeat. Moving a point can cut off a motif again. |
| [06:29](https://www.youtube.com/watch?v=3zgD-wwANCs&t=389s) | Assign different artwork to the beginning, body, end and corners. | **Missing · E6.** Separate decals approximate the endpoints but must be realigned after reshaping. |

See [authored object limits](AUTHORED_OBJECTS.md), [desktop point editing](../strata/ui/authored.py), [shape validation and sampling](../strata/authored.py) and [material mapping](../strata/shaders.py).

## Proposed edits in delivery order

| ID | Edit | Acceptance check |
| --- | --- | --- |
| E1 | Add snap targets to point creation and Move point. Preview the selected vertex, edge or midpoint. Offer temporary angle constraints in UV view. | Place a seam along three mesh edges, move the middle point to an edge midpoint and undo. Verify exact placement after zooming and reopening. Reject targets outside the active material. |
| E2 | Add **Duplicate as outline** for a region and a type selector for compatible shapes. Preserve closure, surface anchors and point profiles. | Outline a triangle with one command. All three edges appear. Changing line width leaves the fill intact. Undo removes only the copy. Reject invalid conversions before changing the layer. |
| E3 | Give curvature-based generators a separate scalar height or mask source and strength. Keep the existing normal input independent. | With flat baked curvature, stamp a raised shape and verify wear follows its perimeter after moving it. Zero height strength restores the normal-only result. Check missing sources and cycles. |
| E4 | Add smooth and sharp points plus insertion and removal on editable paths, regions and ribbons. Keep older polylines straight by default. | Round one corner of a closed shape while its neighbor stays sharp. Move the curve and verify referenced coverage follows it. |
| E5 | Use a live text label as ribbon artwork with fit and alignment controls. | Change a curved caption and its font after reopening. The path stays fixed and the text rerenders at export resolution. |
| E6 | Fit an integer number of motifs per segment, allow protected end lengths, and add join choices and optional start, end and corner images. | Lengthen an L-shaped arrow strip. Check whole arrowheads, one corner piece and correctly oriented end caps. Preserve the current repeat mode on older projects. |

For each edit, repeat the acceptance check after undo, redo and save/reopen. Compare the exported map with the viewport at the same resolution.

## What was checked locally

On a synthetic two-chart mesh, the CPU validator accepted the same closed three-point region as a path and a ribbon with identical coordinates and point profiles. It rejected a stroke across disconnected charts. This supports E2's data model and explains the seam workaround. The check did not exercise layer duplication, GPU output or UI gestures.
