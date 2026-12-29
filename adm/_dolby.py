"""Dolby BWF segments. No dependency on an existing WAV or a licensed encoder."""

from numbers import Real
from struct import pack, unpack_from

# Audio metadata segment 9 timecode rates, as used by Logic. 4 and 5 distinguish
# drop-frame and non-drop-frame timecode at the same physical rate.
RATES = (None, 24000 / 1001, 24.0, 25.0, 30000 / 1001, 30000 / 1001, 30.0)
MODES = ("off", "near", "far", "mid")
BED_MODES = ["mid"] * 3 + ["off"] + ["mid"] * 6


def _segment(tag, data):
    # The EBU Tech 3285-s6 checksum covers the byte count and payload, not ID.
    payload = pack("<H", len(data)) + data
    return bytes([tag]) + payload + bytes([(-sum(payload)) & 255])


def _mode(s):
    if s not in MODES:
        raise ValueError("Headphone mode must be off, near, mid or far")
    return 0x40 | MODES.index(s)


def encode(meta):
    fps = meta.get("fps", 24)
    if not isinstance(fps, Real) or isinstance(fps, bool):
        raise ValueError("Frame rate must be numeric")
    code = next((i for i in (1, 2, 3, 5, 6) if abs(fps - RATES[i]) < 0.0001), None)
    if not code:
        raise ValueError("Supported rates are 23.976, 24, 25, 29.97 and 30 fps")
    if not isinstance(meta.get("drop_frame", False), bool):
        raise ValueError("Drop-frame flag must be boolean")
    if meta.get("drop_frame", False):
        if code != 5:
            raise ValueError("Drop-frame timecode requires 29.97 fps")
        code = 4

    # EBU Tech 3285 supplement 6, table 27. Neutral 5.1 downmix controls.
    # Complete main service, no forced gain or dynamics, no ownership flags.
    ddp = bytearray(96)
    ddp[1] = (1 << 6) | 7  # LFE and 3/2 main channels
    ddp[5] = 31  # unity dialog normalization
    ddp[8] = ddp[9] = (4 << 3) | 4  # -3 dB center and surround

    # Atmos extension fields documented by MediaInfo's DBMD reader. Leave
    # reserved fields zero. The application name identifies this writer only.
    settings = bytearray(248)
    settings[32:96] = b"Soundstage".ljust(64, b"\0")
    settings[96:99] = bytes((1, 0, 0))
    settings[111] = code
    settings[112] = 0xFF  # first-frame-of-action unspecified
    settings[139] = 1 << 4  # Lo/Ro

    if "bed_modes" in meta:
        modes = meta["bed_modes"]
        if not isinstance(modes, (list, tuple)) or len(modes) != 10 or modes[3] != "off":
            raise ValueError("Expected ten bed headphone modes with LFE off")
        phones = bytes(_mode(s) for s in modes)
    else:
        phones = bytes(0x40 if n == 3 else 0x44 for n in range(10))
    phones += bytes(_mode(o.get("mode", "mid")) for o in meta["objects"])
    # Nine automatic fold-down trims, one trim and one headphone byte per input.
    supplemental = (
        pack("<IHB", 0xF8726FBD, len(phones), 0)
        + (b"\x01" + bytes(14)) * 9
        + bytes(len(phones))
        + phones
    )
    return (
        b"\x06\0\0\x01" + _segment(7, ddp) + _segment(9, settings) + _segment(10, supplemental) + b"\0\0"
    )


def decode(blob, count):
    if len(blob) < 5 or blob[3] != 1:
        raise ValueError("Unsupported dbmd version")
    segments = {}
    off = 4
    while off < len(blob) and blob[off]:
        if off + 4 > len(blob):
            raise ValueError("Truncated dbmd segment")
        tag, length = unpack_from("<BH", blob, off)
        end = off + 4 + length
        if end > len(blob) or sum(blob[off + 1 : end]) & 255:
            raise ValueError("Truncated or corrupt dbmd payload")
        if tag in segments:
            raise ValueError("Duplicate dbmd segment")
        segments[tag] = blob[off + 3 : end - 1]
        off = end
    if blob[off:] not in (b"\0", b"\0\0"):
        raise ValueError("Invalid dbmd terminator")
    settings = segments.get(9, b"")
    if len(settings) < 112:
        raise ValueError("Missing or truncated Atmos metadata")
    code = settings[111] & 15
    if not 1 <= code < len(RATES):
        raise ValueError("Unsupported Atmos frame rate")
    extra = segments.get(10, b"")
    if len(extra) < 142 + 2 * count or unpack_from("<IH", extra) != (0xF8726FBD, count):
        raise ValueError("Inconsistent Atmos channel count or supplemental metadata")
    modes = []
    for value in extra[142 + count : 142 + 2 * count]:
        value &= 7
        if value > 4:
            raise ValueError("Invalid Atmos headphone mode")
        modes.append(MODES[value] if value != 4 else "mid")
    return RATES[code], code == 4, modes
