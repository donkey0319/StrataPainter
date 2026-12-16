"""Incremental compositing checks: resumed and cached composites match a fresh one.

    python -m verification.compositor                # 512 px exactness checks
    python -m verification.compositor --res 2048 --budget 0.05

Builds a stack of smart materials and paint layers on a standalone OpenGL context.
Every edit is composited the fast way (resume from the accumulator snapshot below
the edit, reuse cached masks of unchanged layers) and compared byte for byte with
a from-scratch composite of the same stack. `--budget` fails when dragging the
selected top layer's opacity takes longer than that many seconds per frame.
"""
from __future__ import annotations

import argparse
import sys
import time

FAILURES: list[str] = []


def check(condition, message):
    print(("ok   " if condition else "FAIL ") + message)
    if not condition:
        FAILURES.append(message)


def build(res):
    import moderngl
    from strata.engine.core import Engine
    ctx = moderngl.create_standalone_context(require=330)
    engine = Engine(ctx)
    engine.new_project("Rounded Cube", res)
    for name in ("Metal Rust", "Scratched Steel", "Brushed Metal", "Dirty Glass", "Dry Rubber"):
        engine.add_smart_material(name)
    engine.add_layer("paint")
    for i, layer in enumerate(x for top in engine.sets[0].layers for x in top.walk()):
        layer.seed = i * 1.37               # deterministic noise
    for top in engine.sets[0].layers:
        top.opacity = 0.55                  # every layer shows, so every edit is observable
    engine.dirty = True
    engine.update()
    ctx.finish()
    return ctx, engine


def run(res, budget):
    ctx, e = build(res)
    ts = e.sets[0]

    def outputs():
        comp = ts.comp
        return [e.gpu.read(t).tobytes() for t in list(comp.acc[comp.cur]) + [comp.normal]]

    def fresh():
        ts.dirty = True
        ts.comp.invalidate_cache()          # drops the snapshot and every cached mask
        e.update()
        ctx.finish()
        return outputs()

    def edit(target, **changes):
        e.begin_edit([target])
        e.set_properties(target, **changes)
        e.commit_edit()

    fresh()
    total = ts.comp.stats["layers"]
    resumed = 0

    def same(label, action, expect_resume=None, visible=False):
        nonlocal resumed
        before = outputs()
        action()
        e.update()
        ctx.finish()
        fast, stats = outputs(), dict(ts.comp.stats)
        if visible:
            check(fast != before, f"{label} changes the composite")
        partial = stats["layers"] < total
        resumed += partial
        check(fast == fresh(), f"{label} matches a fresh composite")
        if expect_resume is not None:
            check(partial == expect_resume, f"{label} {'resumes' if expect_resume else 'recomposites all layers'}")

    tops = ts.layers
    for i, top in enumerate(tops):
        e.select(top)
        e.update()
        same(f"opacity of root {i}", lambda: edit(top, opacity=0.45 + 0.03 * i), expect_resume=i > 0)
        same(f"hide root {i}", lambda: edit(top, visible=False))
        same(f"show root {i}", lambda: edit(top, visible=True))
        for layer in top.walk():
            for fx in layer.mask_effects:
                params = dict(fx.params)
                if fx.kind == "scratches":
                    params["count"] = float(params["count"]) - 3
                elif fx.kind == "levels":
                    params["out_hi"] = 0.7
                same(f"{fx.kind} mask effect of {layer.name}", lambda fx=fx, params=params: edit(fx, params=params, opacity=0.8), visible=fx.enabled)
    check(resumed > len(tops), "property edits resume from the snapshot below the edit")
    check(len(ts.comp._mask_cache) > 0, "unchanged procedural masks are cached")

    e.select(tops[-1])
    e.update()
    same("edit below the selected root", lambda: edit(tops[0], opacity=0.41))

    def multi():
        e.begin_edit([tops[1], tops[-1]])
        e.set_properties(tops[1], opacity=0.6)
        e.set_properties(tops[-1], opacity=0.7)
        e.commit_edit()
    same("multi-root edit", multi)
    same("undo", e.undo)
    same("redo", e.redo)

    # Pending paint below the edit must not be dropped by a resumed composite.
    def paint_then_edit():
        ts.paint_dirty = True
        edit(tops[-1], opacity=0.66)
    same("property edit with a pending stroke", paint_then_edit, expect_resume=False)

    # Painted masks change in place, so they are never served from the cache.
    grain = next(x for top in tops for x in top.walk() if x.name == "Grain")
    e.add_mask(1.0, layer=grain)
    same("painted mask added", lambda: None)
    check(id(grain) not in ts.comp._mask_cache, "a painted mask stack is not cached")
    same("painted mask refilled", lambda: e.fill_mask(0.25, layer=grain))
    e.remove_mask(layer=grain)

    # A generic structural change recomposites everything and prunes removed layers.
    dirt = next(x for top in tops for x in top.walk() if x.name == "Dirt")
    same("layer removed", lambda: e.delete_layer(layer=dirt))
    check(id(dirt) not in ts.comp._mask_cache, "removed layers leave the mask cache")
    same("layer restored by undo", e.undo)

    # Speed: dragging the selected top layer reuses everything below it.
    top = tops[-1]
    e.select(top)
    e.update()
    e.begin_edit([top])
    start = time.perf_counter()
    for step in range(10):
        e.set_properties(top, opacity=0.5 + 0.04 * step)
        e.update()
        ctx.finish()
    frame = (time.perf_counter() - start) / 10
    e.commit_edit()
    print(f"     top-layer drag {frame * 1000:.1f} ms/frame at {res}px")
    if budget is not None:
        check(frame <= budget, f"top-layer drag within {budget:.3f} s/frame")
    comp = ts.comp
    comp.release()
    check(not comp._mask_cache, "releasing the compositor releases cached masks")
    ts.comp = None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--res", type=int, default=512)
    parser.add_argument("--budget", type=float, default=None)
    args = parser.parse_args(argv)
    run(args.res, args.budget)
    print(f"{'FAILED' if FAILURES else 'PASSED'}: {len(FAILURES)} failure(s)")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
