"""Shared CPU thread pool for bulk work that releases the GIL (zlib, hashlib, NumPy).

`pmap` runs leaf tasks only: a task must not wait on other pool tasks. Calls made
from a pool thread therefore run inline instead of queueing behind themselves.
"""
from __future__ import annotations

import os
import threading
from concurrent.futures import ThreadPoolExecutor

import numpy as np

_pool: ThreadPoolExecutor | None = None
_lock = threading.Lock()
_local = threading.local()
ROWS_BYTES = 1 << 22   # target bytes per task when splitting an array


def _mark_worker():
    _local.worker = True


def _executor() -> ThreadPoolExecutor:
    global _pool
    with _lock:
        if _pool is None:
            _pool = ThreadPoolExecutor(max_workers=max(2, min(32, os.cpu_count() or 2)),
                                       thread_name_prefix="strata-cpu", initializer=_mark_worker)
        return _pool


def pmap(fn, items) -> list:
    """`list(map(fn, items))` on the shared pool; inline for one item or on a pool thread."""
    items = list(items)
    if len(items) <= 1 or getattr(_local, "worker", False):
        return [fn(item) for item in items]
    return list(_executor().map(fn, items))


def on_worker() -> bool:
    return bool(getattr(_local, "worker", False))


def submit(fn, *args):
    """Queue one background leaf task on the shared pool; returns its Future."""
    return _executor().submit(fn, *args)


def convert(array, fn, dtype) -> np.ndarray:
    """C-contiguous `fn(array)` as `dtype`, computed in row bands on the pool.
    `fn` must be elementwise (each output row depends only on the same input row)."""
    array = np.asarray(array)
    out = np.empty(array.shape, dtype)
    if array.ndim == 0 or array.size == 0:
        out[...] = fn(array)
        return out
    rows = max(1, ROWS_BYTES // max(1, array[0].nbytes, out[0].nbytes))

    def band(start):
        out[start:start + rows] = fn(array[start:start + rows])
    pmap(band, range(0, len(array), rows))
    return out
