"""Read and write room-centric 7.1.2 plus mono objects as 48 kHz ADM BWF.

See README.md for the schema. Input and output channel order is
L R C LFE Lss Rss Lrs Rrs Lts Rts followed by the mono objects.
"""

import os
import tempfile
from pathlib import Path
from struct import pack, unpack, unpack_from

import numpy as np

from . import _dolby, _xml

__all__ = ["read", "write"]
_RATE = 48000
_BLOCK = 32768
_MAX32 = 0xFFFFFFFF


def _exact(f, n):
    data = f.read(n)
    if len(data) != n:
        raise ValueError("Truncated ADM BWF")
    return data


def _chunks(f):
    end = f.seek(0, os.SEEK_END)
    f.seek(0)
    tag, size, form = unpack("<4sI4s", _exact(f, 12))
    if tag not in (b"RIFF", b"RF64", b"BW64") or form != b"WAVE":
        raise ValueError("Not a RIFF, RF64 or BW64 WAVE file")
    size64 = frames = None
    if tag != b"RIFF":
        ds, length = unpack("<4sI", _exact(f, 8))
        if size != _MAX32 or ds != b"ds64" or length < 28 or 20 + length > end:
            raise ValueError("Missing RF64/BW64 size information")
        size, size64, frames, extra = unpack("<QQQI", _exact(f, 28))
        if extra:
            raise ValueError("Extended RF64 chunk tables are unsupported")
        f.seek(20 + length + (length & 1))
    if size + 8 != end:
        raise ValueError("RIFF file length does not match header")
    chunks = {}
    while f.tell() < end:
        name, length = unpack("<4sI", _exact(f, 8))
        if name == b"data" and size64 is not None:
            if length not in (_MAX32, size64):
                raise ValueError("Conflicting RF64/BW64 data lengths")
            length = size64
        start = f.tell()
        stop = start + length + (length & 1)
        if stop > end:
            raise ValueError(f"Truncated {name!r} chunk")
        if name in (b"fmt ", b"data", b"axml", b"chna", b"dbmd", b"bext"):
            if name in chunks:
                raise ValueError(f"Duplicate {name!r} chunk")
            chunks[name] = (start, length)
        f.seek(stop)
    if not {b"fmt ", b"data", b"chna", b"axml"} <= chunks.keys():
        raise ValueError("Missing audio or ADM chunks")
    return chunks, frames


def _pcm_format(data):
    if len(data) < 16:
        raise ValueError("Missing PCM format")
    tag, channels, rate, byte_rate, width, bits = unpack_from("<HHIIHH", data)
    if tag == 0xFFFE:
        pcm_guid = bytes.fromhex("0100000000001000800000aa00389b71")
        if len(data) < 40 or data[24:40] != pcm_guid or unpack_from("<HH", data, 16) != (22, 24):
            raise ValueError("Expected extensible PCM24")
    elif tag != 1:
        raise ValueError("Only integer PCM is supported")
    if not 10 <= channels <= 42 or rate != _RATE or bits != 24:
        raise ValueError("Expected 48 kHz 24-bit audio with 10 to 42 channels")
    if byte_rate != _RATE * channels * 3 or width != 3 * channels:
        raise ValueError("Inconsistent PCM frame size or byte rate")
    return channels


def read(path):
    """Return (normalized float32 PCM, metadata). Reject unsupported ADM layouts."""
    with open(path, "rb") as f:
        chunks, declared = _chunks(f)

        def fetch(name, maximum):
            pos, length = chunks[name]
            if length > maximum:
                raise ValueError(f"Excessive {name!r} metadata")
            f.seek(pos)
            return _exact(f, length)

        channels = _pcm_format(fetch(b"fmt ", 65536))
        data_at, data_size = chunks[b"data"]
        frames, rem = divmod(data_size, 3 * channels)
        if not frames or rem or declared not in (None, 0, frames):
            raise ValueError("Empty or incomplete PCM frames")
        chna = fetch(b"chna", 4 + 40 * channels)
        if b"dbmd" in chunks:
            fps, drop, modes = _dolby.decode(fetch(b"dbmd", 1048576), channels)
        else:
            fps, drop, modes = 24.0, False, None
        axml_at, axml_length = chunks[b"axml"]
        f.seek(axml_at)
        meta, order = _xml.parse(f, axml_length, frames, channels, chna, modes)
        if b"bext" in chunks:
            pos, length = chunks[b"bext"]
            if length < 602:
                raise ValueError("Truncated BWF broadcast extension")
            f.seek(pos + 338)
            reference = unpack("<Q", _exact(f, 8))[0]
            # Some workstations use an empty BEXT placeholder. A nonempty
            # time reference must agree with the ADM programme's sample.
            if reference and reference != round(meta["start"] * _RATE):
                raise ValueError("BWF time reference conflicts with ADM programme start")
        meta["fps"] = fps
        if drop:
            meta["drop_frame"] = True
        f.seek(data_at)
        pcm = np.empty((frames, channels), np.float32)
        for block in range(0, frames, _BLOCK):
            count = min(_BLOCK, frames - block)
            buf = _exact(f, count * channels * 3)
            u = np.frombuffer(buf, dtype=np.uint8).reshape(count, channels, 3)
            value = u[:, :, 2].view(np.int8).astype(np.int32) << 16
            value |= u[:, :, 1].astype(np.int32) << 8
            value |= u[:, :, 0]
            pcm[block : block + count] = value[:, order] * np.float32(2**-23)
        return pcm, meta


def _chunk(f, tag, data):
    f.write(pack("<4sI", tag, len(data)))
    f.write(data)
    if len(data) & 1:
        f.write(b"\0")


def _write(f, pcm, meta):
    frames, channels = pcm.shape
    start = _xml.start_frame(meta)
    objects = _xml.validate(meta, frames, start)
    dolby = _dolby.encode(meta)
    chna = _xml.assignments(channels)
    size = frames * channels * 3
    f.write(b"RIFF\0\0\0\0WAVE")
    # Reserve the standard RF64 size record and upgrade in place when required.
    _chunk(f, b"JUNK", bytes(28))
    _chunk(f, b"fmt ", pack("<HHIIHH", 1, channels, _RATE, 3 * channels * _RATE, 3 * channels, 24))
    bext = bytearray(602)
    bext[256:266] = b"Soundstage"
    bext[338:358] = pack("<QH5H", start, 2, *([0x7FFF] * 5))
    _chunk(f, b"bext", bext)
    data_header = f.tell()
    f.write(pack("<4sI", b"data", min(size, _MAX32)))
    for block in range(0, frames, _BLOCK):
        x = pcm[block : block + _BLOCK]
        if not np.isfinite(x).all() or np.any(x > 1) or np.any(x < -1):
            raise ValueError("PCM must be finite and normalized to [-1, 1]")
        # Round to the nearest 24-bit code. Positive full scale has one less
        # representable quantum than negative full scale.
        y = np.rint(x.astype(np.float64) * 8388608)
        y = np.minimum(y, 8388607).astype("<i4", order="C")
        f.write(y.view("u1").reshape(-1, 4)[:, :3].tobytes())
    if size & 1:
        f.write(b"\0")
    marker = f.tell()
    f.write(b"axml\0\0\0\0")
    _xml.emit(f, meta, objects, frames, start)
    length = f.tell() - marker - 8
    if length >= _MAX32:
        raise ValueError("ADM XML exceeds a single RIFF chunk")
    f.seek(marker + 4)
    f.write(pack("<I", length))
    f.seek(0, os.SEEK_END)
    if length & 1:
        f.write(b"\0")
    _chunk(f, b"chna", chna)
    _chunk(f, b"dbmd", dolby)
    total = f.tell() - 8
    if total < _MAX32:
        f.seek(4)
        f.write(pack("<I", total))
    else:
        f.seek(0)
        f.write(b"RF64\xff\xff\xff\xffWAVE")
        _chunk(f, b"ds64", pack("<QQQI", total, size, frames, 0))
        f.seek(data_header + 4)
        f.write(pack("<I", _MAX32))


def write(path, pcm, meta, *, overwrite=False):
    """Atomically write a fresh ADM, without loading source recordings or templates."""
    pcm = np.asarray(pcm)
    if pcm.ndim != 2 or not len(pcm) or pcm.dtype.kind not in "fiu":
        raise ValueError("Expected a nonempty real [frames, channels] array")
    if not isinstance(meta, dict) or not isinstance(meta.get("objects"), (list, tuple)):
        raise ValueError("Metadata requires an objects list")
    if not 10 <= pcm.shape[1] <= 42 or pcm.shape[1] != 10 + len(meta["objects"]):
        raise ValueError("Expected ten bed channels followed by 0 to 32 mono objects")
    path = Path(path)
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError("Output must be a regular file")
    if path.exists() and not overwrite:
        raise FileExistsError(path)
    temp = tempfile.NamedTemporaryFile(mode="w+b", dir=path.parent, prefix=".adm-", delete=False)
    try:
        with temp:
            _write(temp, pcm, meta)
            temp.flush()
            os.fsync(temp.fileno())
        if overwrite:
            os.replace(temp.name, path)
        else:
            # Publish without a race between the existence check and rename.
            os.link(temp.name, path)
    finally:
        Path(temp.name).unlink(missing_ok=True)
