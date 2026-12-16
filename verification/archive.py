"""Project archive codec and save/open speed checks.

    python -m verification.archive                       # CPU codec contracts
    python -m verification.archive --project P.strata    # + GPU open/save/reopen of P
    python -m verification.archive --project P --budget 1.0

The CPU part needs no OpenGL. `--project` opens P (read only), saves it to a
temporary folder (P itself is never written), reopens the result, checks every
array survived unchanged, and prints wall-clock times; `--budget` fails when the
open or the save (capture plus write) exceeds that many seconds.
"""
from __future__ import annotations

import argparse
import io
import os
import sys
import tempfile
import time
import zipfile
import zlib
from pathlib import Path

import numpy as np

from strata.project import archivecodec as codec
from strata.project import projectio

FAILURES: list[str] = []


def check(condition, message):
    print(("ok   " if condition else "FAIL ") + message)
    if not condition:
        FAILURES.append(message)


def raises(fn, message):
    try:
        fn()
    except (ValueError, zipfile.BadZipFile):
        check(True, message)
    else:
        check(False, message)


def same(a, b):
    return set(a) == set(b) and all(
        a[k].shape == b[k].shape and a[k].dtype == b[k].dtype and np.array_equal(a[k], b[k], equal_nan=True)
        for k in a)


def fixtures():
    rng = np.random.default_rng(7)
    return {
        "float": rng.random((1100, 1000, 4), dtype=np.float32),       # several chunks
        "half": np.zeros((1024, 1024, 4), np.float16),
        "noise": rng.integers(0, 256, 5_000_000, dtype=np.uint8),     # stored member
        "empty": np.zeros((0, 4), np.float32),
        "scalar": np.array(2.5),
        "fortran": np.asfortranarray(rng.random((30, 40))),
        "bigendian": np.arange(10, dtype=">i4"),
        "bool": np.array([True, False]),
    }


def cpu_checks():
    for a, b in ((b"", b"abc"), (os.urandom(1000), b""), (os.urandom(3_000_001), os.urandom(4_194_309))):
        check(codec.crc32_combine(zlib.crc32(a), zlib.crc32(b), len(b)) == zlib.crc32(a + b),
              f"crc32_combine of {len(a)}+{len(b)} bytes")

    arrays = fixtures()
    codec.clear_cache()
    packed = b"".join(map(bytes, codec.encode_npz(arrays)))
    with np.load(io.BytesIO(packed), allow_pickle=False) as legacy:
        check(same(arrays, {k: legacy[k] for k in legacy.files}), "np.load reads the parallel npz")
    decoded = codec.decode_npz(packed)
    check(same(arrays, decoded), "parallel npz round-trips every dtype, shape and order")
    check(all(v.flags.writeable for v in decoded.values()), "decoded arrays are writable")
    with zipfile.ZipFile(io.BytesIO(packed)) as archive:
        info = {i.filename: i for i in archive.infolist()}
    check(info["noise.npy"].compress_type == zipfile.ZIP_STORED, "incompressible member is stored")
    check(len(codec._chunk_table(info["float.npy"].extra, info["float.npy"].compress_size,
                                 info["float.npy"].file_size)) > 1, "large member carries a chunk table")

    for writer in (np.savez_compressed, np.savez):
        buffer = io.BytesIO()
        writer(buffer, **arrays)
        check(same(arrays, codec.decode_npz(buffer.getvalue(), retain=False)), f"reads legacy {writer.__name__}")

    corrupt = bytearray(packed)
    corrupt[len(packed) // 3] ^= 0xFF
    raises(lambda: codec.decode_npz(bytes(corrupt)), "flipped byte is rejected")
    raises(lambda: codec.decode_npz(packed[: len(packed) // 2]), "truncated data is rejected")
    bomb = io.BytesIO()
    with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("x.npy", b"\0" * (64 << 20))
    raises(lambda: codec.decode_npz(bomb.getvalue()), "implausible inflate ratio is rejected")

    # The compressed-member cache is content-addressed: unchanged data is reused,
    # changed data never is, and in-place edits after decode cannot poison it.
    started = time.perf_counter()
    again = b"".join(map(bytes, codec.encode_npz(arrays)))
    check(again == packed, f"cached re-encode is identical ({time.perf_counter() - started:.3f}s)")
    edited = dict(arrays, float=arrays["float"].copy())
    edited["float"][5, 5, 0] = -1.0
    check(same(edited, codec.decode_npz(b"".join(map(bytes, codec.encode_npz(edited))))), "edited array is re-encoded")

    codec.clear_cache()
    limit, codec.RETAIN_STREAM = codec.RETAIN_STREAM, 1 << 16
    try:
        buffer = io.BytesIO()
        np.savez_compressed(buffer, **arrays)
        loaded = codec.decode_npz(buffer.getvalue())
        loaded["float"][0, 0, 0] = 42.0            # races the background re-chunking
        check(same(loaded, codec.decode_npz(b"".join(map(bytes, codec.encode_npz(loaded))), retain=False)),
              "edit right after opening a legacy archive is saved")
    finally:
        codec.RETAIN_STREAM = limit

    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "p.strata"
        text, data = b"{}", codec.encode_npz(arrays)
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("project.json", text)
            archive.writestr("data.npz", b"".join(map(bytes, data)))
        projectio._verify_written(path, text, data, arrays, {})
        check(True, "post-write verification accepts a faithful archive")
        raises(lambda: projectio._verify_written(path, b"{ }", data, arrays, {}), "verification catches metadata drift")
        raises(lambda: projectio._verify_written(path, text, data[:-2] + [b"x", data[-1]], arrays, {}),
               "verification catches data drift")


def project_checks(source, budget):
    import moderngl
    from strata.engine.core import Engine

    ctx = moderngl.create_standalone_context(require=330)
    engine = Engine(ctx)
    with tempfile.TemporaryDirectory() as folder:
        target = os.path.join(folder, "resaved.strata")
        timings = {}

        def timed(label, fn):
            started = time.perf_counter()
            result = fn()
            ctx.finish()
            timings[label] = time.perf_counter() - started
            print(f"     {label}: {timings[label]:.3f}s")
            return result

        timed("open", lambda: engine.load(source))
        snapshot = timed("save capture", lambda: engine.prepare_save(target))
        timed("save write", lambda: projectio.atomic_write(snapshot.path, snapshot.meta, snapshot.arrays,
                                                           snapshot.blobs, 0))
        check(engine.finish_save(snapshot), "save is published")
        timed("reopen", lambda: engine.load(target))
        before_meta, before, _ = projectio.read_archive(source)
        after_meta, after, _ = projectio.read_archive(target)
        # Reopening re-normalizes mesh normals (see engine/persistence.py), which can
        # move them by one float32 step; every other array must be bit-identical.
        normals = before.pop("mesh_normals"), after.pop("mesh_normals")
        check(np.allclose(*normals, rtol=0, atol=2.5e-7), "mesh normals survive within one rounding step")
        # Bake caches are saved in their texture's own dtype. An older float32 cache
        # must come back as exactly the values its texture held after upload.
        stored = {"f1": np.uint8, "f2": np.float16, "f4": np.float32}
        dtypes_ok = True
        for texture_set in after_meta["sets"]:
            for info in texture_set.get("cache", {}).get("maps", {}).values():
                key, dtype = info["array"], np.dtype(stored[info["dtype"]])
                dtypes_ok &= after[key].dtype == dtype
                if before[key].dtype != dtype:
                    values = before[key]
                    before[key] = ((np.clip(values, 0, 1) * 255 + 0.5).astype(dtype) if dtype == np.uint8
                                   else values.astype(dtype))
        check(dtypes_ok, "bake caches are saved in their texture dtype")
        check(same(before, after), "every other project array survives open and save unchanged")
        if budget:
            check(timings["open"] < budget and timings["reopen"] < budget, f"open within {budget}s")
            check(timings["save capture"] + timings["save write"] < budget, f"save within {budget}s")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--project", help="existing .strata to open, resave elsewhere and reopen (needs OpenGL)")
    parser.add_argument("--budget", type=float, help="fail if open or save takes longer (seconds)")
    args = parser.parse_args()
    cpu_checks()
    if args.project:
        project_checks(args.project, args.budget)
    print(f"{'FAILED' if FAILURES else 'passed'}: {len(FAILURES)} failure(s)")
    sys.exit(1 if FAILURES else 0)


if __name__ == "__main__":
    main()
