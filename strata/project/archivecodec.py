"""Parallel codec for the `data.npz` member of project archives, plus the parallel
helpers that save/load validation uses.

The output is an ordinary npz (a ZIP of `.npy` members), readable by `np.load` and by
older Strata builds. Large members are deflated in independent chunks on a thread
pool and concatenated as one valid raw-deflate stream (each chunk but the last ends
with a sync flush). A private extra field (ID 0x5354) lists the chunk sizes so this
reader can inflate them in parallel; members without it, such as those NumPy writes,
are inflated as one stream each, still in parallel with other members. Every member
is checked against its CRC-32, exact size and a deflate-ratio bound before use.

zlib, hashlib and NumPy release the GIL for large buffers, so the shared pool in
`core.parallel` scales across cores.
"""
from __future__ import annotations

import copy
from collections import OrderedDict
import hashlib
import io
import struct
import threading
import zipfile
import zlib

import numpy as np

from ..core.parallel import on_worker, pmap, submit

CHUNK = 1 << 22          # raw bytes per independently deflated chunk
LEVEL = 1                # deflate level: the archive is dominated by large float maps
_EXTRA_ID = 0x5354       # "ST": little-endian (compressed, raw) uint32 pairs, one per chunk
_MAX_RATIO = 1100        # deflate cannot expand data more than ~1032x
_MAX_HEADER = 1 << 16
RETAIN_STREAM = 64 << 20   # largest single-stream member reused as-is on save

def tree_copy(value):
    """Deep copy of JSON-like data (dict/list/scalars/bytes); other objects use deepcopy."""
    kind = type(value)
    if kind is dict:
        return {key: tree_copy(item) for key, item in value.items()}
    if kind is list:
        return [tree_copy(item) for item in value]
    if kind in (str, int, float, bool, bytes, type(None)):
        return value
    return copy.deepcopy(value)


def _bytes_view(array) -> np.ndarray:
    return np.require(array, requirements="C").reshape(-1).view(np.uint8)


def sha256_many(arrays) -> list[str]:
    """Hex SHA-256 of each array's C-order bytes, hashed in parallel."""
    return pmap(lambda a: hashlib.sha256(_bytes_view(a)).hexdigest(), arrays)


def all_finite(arrays) -> list[bool]:
    """Per array: True unless a float array holds NaN/inf. Large arrays are split."""
    arrays = list(arrays)
    tasks = []
    for index, array in enumerate(arrays):
        if array.dtype.kind not in "fc":
            continue
        flat = np.require(array, requirements="C").reshape(-1)
        step = max(1, CHUNK // max(1, flat.itemsize))
        tasks += [(index, flat[start:start + step]) for start in range(0, len(flat), step)]
    result = [True] * len(arrays)
    for index, ok in zip((t[0] for t in tasks), pmap(lambda t: bool(np.isfinite(t[1]).all()), tasks)):
        result[index] = result[index] and ok
    return result


# ---------------------------------------------------------------- CRC-32 combination
_POLY = 0xEDB88320


def _multmodp(a, b):
    m, p = 1 << 31, 0
    while True:
        if a & m:
            p ^= b
            if not a & (m - 1):
                return p
        m >>= 1
        b = (b >> 1) ^ _POLY if b & 1 else b >> 1


_X2N = [1 << 30]
for _ in range(31):
    _X2N.append(_multmodp(_X2N[-1], _X2N[-1]))


def crc32_combine(crc1, crc2, len2):
    """CRC-32 of A+B from crc(A), crc(B) and len(B) (zlib's algorithm)."""
    p, k, n = 1 << 31, 3, len2
    while n:
        if n & 1:
            p = _multmodp(_X2N[k & 31], p)
        n >>= 1
        k += 1
    return _multmodp(p, crc1) ^ crc2


# ---------------------------------------------------------------- writing
def _npy_header(array) -> bytes:
    info = np.lib.format.header_data_from_array_1_0(array)
    out = io.BytesIO()
    try:
        np.lib.format.write_array_header_1_0(out, info)
    except ValueError:
        out = io.BytesIO()
        np.lib.format.write_array_header_2_0(out, info)
    return out.getvalue()


def _deflate(task):
    data, last = task
    stream = zlib.compressobj(LEVEL, zlib.DEFLATED, -15)
    out = stream.compress(data) + stream.flush(zlib.Z_FINISH if last else zlib.Z_SYNC_FLUSH)
    return out, zlib.crc32(data), len(data)


def _dos_time():
    return 0, (0 << 9) | (1 << 5) | 1      # 1980-01-01 00:00: deterministic output


# Compressed members keyed by (exact .npy header, SHA-256 of the array bytes). A hit
# is bytes that inflate to exactly that content, so entries never go stale; saves
# then only compress arrays that changed since the last save or open.
_CACHE: OrderedDict = OrderedDict()
_CACHE_LIMIT = 512 << 20
_cache_bytes = 0
_cache_lock = threading.Lock()


def _cache_get(key):
    with _cache_lock:
        parts = _CACHE.get(key)
        if parts is not None:
            _CACHE.move_to_end(key)
        return parts


def _cache_put(key, parts):
    global _cache_bytes
    size = sum(len(c) for c, _, _ in parts)
    if size > _CACHE_LIMIT // 4:
        return
    with _cache_lock:
        old = _CACHE.pop(key, None)
        _cache_bytes += size - (sum(len(c) for c, _, _ in old) if old else 0)
        _CACHE[key] = parts
        while _cache_bytes > _CACHE_LIMIT:
            _, evicted = _CACHE.popitem(last=False)
            _cache_bytes -= sum(len(c) for c, _, _ in evicted)


_PENDING: dict = {}


def clear_cache():
    global _cache_bytes
    with _cache_lock:
        _CACHE.clear()
        _PENDING.clear()
        _cache_bytes = 0


def _lookup(key):
    parts = _cache_get(key)
    if parts is None and not on_worker():
        with _cache_lock:
            pending = _PENDING.get(key)
        if pending is not None:
            pending.result()
            parts = _cache_get(key)
    return parts


def _prechunk(header, data, digest):
    """Background: re-chunk a decoded single-stream member so its next save is free.
    Cached only if the bytes did not change while being compressed."""
    try:
        pieces = [header] + [data[start:start + CHUNK] for start in range(0, len(data), CHUNK)]
        parts = [_deflate((piece, i == len(pieces) - 1)) for i, piece in enumerate(pieces)]
        if hashlib.sha256(data).digest() == digest:
            _cache_put((header, digest), parts)
    finally:
        with _cache_lock:
            _PENDING.pop((header, digest), None)


def encode_npz(arrays) -> list:
    """Return the npz bytes as a list of buffers. Unchanged arrays reuse cached
    compressed chunks; the rest are compressed on all cores."""
    members = []
    for key, value in arrays.items():
        array = np.require(np.asarray(value), requirements="C")
        if array.dtype.hasobject:
            raise ValueError(f"Object arrays cannot be saved: {key}")
        members.append((key + ".npy", _npy_header(array), memoryview(_bytes_view(array))))
    digests = pmap(lambda m: hashlib.sha256(m[2]).digest(), members)
    tasks, plans = [], []
    for (name, header, data), digest in zip(members, digests):
        parts = _lookup((header, digest))
        if parts is None:
            pieces = [header] + [data[start:start + CHUNK] for start in range(0, len(data), CHUNK)]
            plans.append((len(tasks), len(pieces)))
            tasks += [(piece, i == len(pieces) - 1) for i, piece in enumerate(pieces)]
        else:
            plans.append(parts)
    results = pmap(_deflate, tasks)
    out, central, offset = [], [], 0
    for (name, header, data), digest, plan in zip(members, digests, plans):
        if isinstance(plan, tuple):
            parts = results[plan[0]:plan[0] + plan[1]]
            _cache_put((header, digest), parts)
        else:
            parts = plan
        raw = sum(n for _, _, n in parts)
        crc = parts[0][1]
        for _, chunk_crc, n in parts[1:]:
            crc = crc32_combine(crc, chunk_crc, n)
        packed = sum(len(c) for c, _, _ in parts)
        stored = packed >= raw
        body = [header, data] if stored else [c for c, _, _ in parts]
        size = raw if stored else packed
        table = b""
        if not stored and len(parts) > 1 and 8 * len(parts) + 4 <= 0xFFFF - 32:
            table = struct.pack(f"<HH{2 * len(parts)}I", _EXTRA_ID, 8 * len(parts),
                                *[v for c, _, n in parts for v in (len(c), n)])
        name_bytes = name.encode("utf-8")
        flags = 0 if name.isascii() else 0x800
        method = zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED
        big = size >= 0xFFFFFFFF or raw >= 0xFFFFFFFF
        version = 45 if big or offset >= 0xFFFFFFFF else 20
        dos_time, dos_date = _dos_time()
        local_extra = struct.pack("<HHQQ", 1, 16, raw, size) if big else b""
        small_raw, small_size = (0xFFFFFFFF, 0xFFFFFFFF) if big else (raw, size)
        local = struct.pack("<IHHHHHIIIHH", 0x04034B50, version, flags, method, dos_time, dos_date,
                            crc, small_size, small_raw, len(name_bytes), len(local_extra))
        out += [local, name_bytes, local_extra, *body]
        zip64 = []
        if big:
            zip64 += [raw, size]
        if offset >= 0xFFFFFFFF:
            zip64.append(offset)
        central_extra = (struct.pack(f"<HH{len(zip64)}Q", 1, 8 * len(zip64), *zip64) if zip64 else b"") + table
        central.append(struct.pack("<IHHHHHHIIIHHHHHII", 0x02014B50, version, version, flags, method,
                                   dos_time, dos_date, crc, small_size, small_raw, len(name_bytes),
                                   len(central_extra), 0, 0, 0, 0, min(offset, 0xFFFFFFFF))
                       + name_bytes + central_extra)
        offset += len(local) + len(name_bytes) + len(local_extra) + size
    directory = b"".join(central)
    count, start, length = len(central), offset, len(directory)
    if count >= 0xFFFF or start >= 0xFFFFFFFF or length >= 0xFFFFFFFF:
        directory += struct.pack("<IQHHIIQQQQ", 0x06064B50, 44, 45, 45, 0, 0, count, count, length, start)
        directory += struct.pack("<IIQI", 0x07064B50, 0, start + length, 1)
    directory += struct.pack("<IHHHHIIH", 0x06054B50, 0, 0, min(count, 0xFFFF), min(count, 0xFFFF),
                             min(length, 0xFFFFFFFF), min(start, 0xFFFFFFFF), 0)
    out.append(directory)
    return out


# ---------------------------------------------------------------- reading
def _chunk_table(extra, compressed, raw):
    at = 0
    while at + 4 <= len(extra):
        ident, size = struct.unpack_from("<HH", extra, at)
        if ident == _EXTRA_ID and size % 8 == 0 and at + 4 + size <= len(extra):
            values = struct.unpack_from(f"<{size // 4}I", extra, at + 4)
            pairs = list(zip(values[0::2], values[1::2]))
            if pairs and sum(c for c, _ in pairs) == compressed and sum(n for _, n in pairs) == raw:
                return pairs
            raise ValueError("Invalid project data chunk table")
        at += 4 + size
    return [(compressed, raw)]


def _inflate(task):
    source, target, last = task
    stream = zlib.decompressobj(-15)
    out = stream.decompress(source, len(target) + 1)
    if (len(out) != len(target) or stream.unconsumed_tail or stream.unused_data
            or stream.eof != last):
        raise ValueError("Corrupt project data member")
    target[:] = np.frombuffer(out, np.uint8)
    return zlib.crc32(out)


def _store(task):
    source, target, _ = task
    target[:] = np.frombuffer(source, np.uint8)
    return zlib.crc32(source)


def decode_npz(data, retain=True, digests=None) -> dict:
    """Decode npz bytes into writable arrays, inflating members/chunks in parallel.
    With `retain`, compressed members are cached so saving them unchanged is free;
    single-stream members over RETAIN_STREAM are left to be re-chunked on save.
    `digests`, when a dict, receives {name: hex SHA-256 of the array's C-order bytes}
    for every member hashed for that cache, so callers need not hash them again."""
    view = memoryview(data)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        infos = archive.infolist()
    names = [info.filename for info in infos]
    if len(names) != len(set(names)):
        raise ValueError("Duplicate project data members")
    members, tasks = [], []
    for info in infos:
        if not info.filename.endswith(".npy") or info.flag_bits & 1:
            raise ValueError(f"Unsupported project data member: {info.filename}")
        if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            raise ValueError(f"Unsupported project data compression: {info.filename}")
        if info.file_size > _MAX_RATIO * info.compress_size + (1 << 20):
            raise ValueError(f"Oversized project data member: {info.filename}")
        if info.compress_type == zipfile.ZIP_STORED and info.file_size != info.compress_size:
            raise ValueError(f"Invalid stored project data member: {info.filename}")
        head = struct.unpack_from("<IHHHHHIIIHH", view, info.header_offset)
        if head[0] != 0x04034B50:
            raise ValueError("Invalid project data member header")
        start = info.header_offset + 30 + head[9] + head[10]
        if start + info.compress_size > len(view):
            raise ValueError("Truncated project data member")
        buffer = np.empty(info.file_size, np.uint8)
        if info.compress_type == zipfile.ZIP_STORED:
            pairs, work = [(info.compress_size, info.file_size)], _store
        else:
            pairs, work = _chunk_table(info.extra, info.compress_size, info.file_size), _inflate
        first, src, dst = len(tasks), start, 0
        for index, (packed, raw) in enumerate(pairs):
            tasks.append((work, (view[src:src + packed], buffer[dst:dst + raw], index == len(pairs) - 1), raw))
            src += packed
            dst += raw
        members.append((info, buffer, first, pairs, start))
    crcs = pmap(lambda t: t[0](t[1]), tasks)
    arrays, kept = {}, []
    for info, buffer, first, pairs, start in members:
        crc = crcs[first]
        for index in range(first + 1, first + len(pairs)):
            crc = crc32_combine(crc, crcs[index], tasks[index][2])
        if crc != info.CRC:
            raise ValueError(f"Project data checksum mismatch: {info.filename}")
        arrays[info.filename[:-4]], offset = _array(buffer, info.filename)
        if not retain or info.compress_type != zipfile.ZIP_DEFLATED:
            continue
        parts = None
        if (len(pairs) > 1 and pairs[0][1] == offset) or info.file_size <= RETAIN_STREAM:
            parts, src = [], start
            for index, (packed, raw) in enumerate(pairs):
                parts.append((bytes(view[src:src + packed]), crcs[first + index], raw))
                src += packed
        # A Fortran-order member is returned as a C-order copy, whose bytes differ.
        name = info.filename[:-4] if np.may_share_memory(arrays[info.filename[:-4]], buffer) else None
        kept.append((buffer[:offset].tobytes(), memoryview(buffer[offset:]), parts, name))
    for (header, body, parts, name), digest in zip(kept, pmap(lambda k: hashlib.sha256(k[1]).digest(), kept)):
        if digests is not None and name is not None:
            digests[name] = digest.hex()
        if parts is not None:
            _cache_put((header, digest), parts)
        elif _cache_get((header, digest)) is None:
            with _cache_lock:
                if (header, digest) in _PENDING:
                    continue
                _PENDING[(header, digest)] = submit(_prechunk, header, body, digest)
    return arrays


def _array(buffer, name):
    head = io.BytesIO(buffer[:_MAX_HEADER + 16].tobytes())
    version = np.lib.format.read_magic(head)
    if version == (1, 0):
        shape, fortran, dtype = np.lib.format.read_array_header_1_0(head, max_header_size=_MAX_HEADER)
    elif version == (2, 0):
        shape, fortran, dtype = np.lib.format.read_array_header_2_0(head, max_header_size=_MAX_HEADER)
    else:
        raise ValueError(f"Unsupported array format in {name}")
    if dtype.hasobject:
        raise ValueError(f"Object arrays are not allowed: {name}")
    offset = head.tell()
    count = int(np.prod(shape, dtype=np.int64))
    if len(buffer) - offset != count * dtype.itemsize:
        raise ValueError(f"Array size mismatch: {name}")
    values = buffer[offset:].view(dtype)
    if fortran:
        return np.ascontiguousarray(values.reshape(shape[::-1]).transpose()), offset
    return values.reshape(shape), offset
