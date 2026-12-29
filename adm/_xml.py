"""ADM profile mapping for room-centric beds and moving Cartesian objects."""

import math
import re
from itertools import pairwise
from numbers import Real
from struct import pack, unpack_from
from xml.etree import ElementTree as ET
from xml.sax.saxutils import quoteattr

import numpy as np

from ._dolby import BED_MODES

_RATE = 48000
# Dolby Atmos Master ADM Profile 1.0 tables 8, 10 and 16.
_BED = (
    ("L", "Left", -1, 1, 0),
    ("R", "Right", 1, 1, 0),
    ("C", "Center", 0, 1, 0),
    ("LFE", "LFE", -1, 1, -1),
    ("Lss", "LeftSideSurround", -1, 0, 0),
    ("Rss", "RightSideSurround", 1, 0, 0),
    ("Lrs", "LeftRearSurround", -1, -1, 0),
    ("Rrs", "RightRearSurround", 1, -1, 0),
    ("Lts", "LeftTopSurround", -1, 0, 1),
    ("Rts", "RightTopSurround", 1, 0, 1),
)
_LABELS = ["RC_" + row[0] for row in _BED]
_TIME = re.compile(r"(\d{2}):([0-5]\d):([0-5]\d)(?:\.(\d{1,12}))?")
_INVALID = re.compile("[\x00-\x1f\ud800-\udfff\ufffe\uffff]")


def _name(value):
    if not isinstance(value, str) or not value.strip() or _INVALID.search(value):
        raise ValueError("ADM names must be nonempty printable text")
    return value


def _tick(sample):
    return (int(sample) * 100000 + _RATE // 2) // _RATE


def _stamp(tick):
    sec, fraction = divmod(tick, 100000)
    hours, rem = divmod(sec, 3600)
    return f"{hours:02}:{rem // 60:02}:{rem % 60:02}.{fraction:05}"


def _sample(stamp):
    match = _TIME.fullmatch(stamp or "")
    if not match:
        raise ValueError(f"Invalid ADM time {stamp!r}")
    h, m, s, frac = match.groups()
    frac = frac or "0"
    den = 10 ** len(frac)
    return (int(h) * 3600 + int(m) * 60 + int(s)) * _RATE + (int(frac) * _RATE + den // 2) // den


def start_frame(meta):
    t = meta.get("start", 3600)
    if not isinstance(t, Real) or isinstance(t, bool) or not 0 <= t < 360000:
        raise ValueError("Start must be a nonnegative time in seconds")
    return round(t * _RATE)


def validate(meta, frames, start):
    if frames + start >= 360000 * _RATE:
        raise ValueError("Programme exceeds two-digit ADM hours")
    _name(meta.get("title"))
    _name(meta.get("bed"))
    objects = []
    for obj in meta["objects"]:
        if not isinstance(obj, dict):
            raise ValueError("Expected a metadata dictionary for each object")
        name = _name(obj.get("name"))
        size = obj.get("size", 0.0)
        if not isinstance(size, Real) or isinstance(size, bool) or not 0 <= size <= 1:
            raise ValueError(f"{name} size must be between zero and one")
        diffuse = obj.get("diffuse", False)
        if not isinstance(diffuse, bool):
            raise ValueError("Diffuse must be boolean")
        try:
            keys = np.asarray(obj.get("keys"), dtype=float)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"{name} needs [seconds, X, Y, Z] keys") from exc
        if keys.ndim != 2 or keys.shape[1] != 4 or not len(keys) or not np.isfinite(keys).all():
            raise ValueError(f"{name} needs finite [seconds, X, Y, Z] keys")
        if np.any(np.abs(keys[:, 1:]) > 1) or np.any(keys[:, 3] < 0):
            raise ValueError(f"{name} requires X,Y in [-1,1] and Z in [0,1]")
        if np.min(keys[:, 0]) < 0 or np.max(keys[:, 0]) > frames / _RATE + 1e-10:
            raise ValueError(f"{name} keys fall outside audio")
        # A user key at the end of the clip targets the final audible sample.
        times = np.minimum(np.rint(keys[:, 0] * _RATE).astype(np.int64), frames - 1)
        if np.any(np.diff(times) <= 0):
            raise ValueError(f"{name} keys must be ordered and on distinct samples")
        objects.append((name, float(size), diffuse, times, keys[:, 1:]))
    return objects


def _channel(index):
    return f"{'0001' if index <= 10 else '0003'}{0x1000 + index:04X}"


def _pack(index):
    return "00011001" if index <= 10 else f"0003{0x1000 + index - 9:04X}"


def assignments(count):
    rows = [pack("<HH", count, count)]
    for i in range(1, count + 1):
        rows.append(
            pack(
                "<H12s14s11sx",
                i,
                f"ATU_{i:08X}".encode(),
                f"AT_{_channel(i)}_01".encode(),
                f"AP_{_pack(i)}".encode(),
            )
        )
    return b"".join(rows)


def _positions(times, xyz, frames):
    """Return block starts with original breakpoints and at most 10 ms per ramp."""
    indices = [0]
    if times[0]:
        indices.append(int(times[0]))
    for k, (a, b) in enumerate(pairwise(times)):
        a, b = int(a), int(b)
        if not np.array_equal(xyz[k], xyz[k + 1]):
            n = (b - a + 479) // 480
            indices.extend(a + j * (b - a) // n for j in range(1, n))
        indices.append(b)
    values = np.column_stack([np.interp(indices, times, x) for x in xyz.T])
    # Round boundaries first so block durations add to exactly the programme.
    starts = [_tick(i) for i in indices] + [_tick(frames)]
    return zip(starts[:-1], starts[1:], values, strict=True)


def _position(x, y, z):
    return (
        f'<cartesian>1</cartesian><position coordinate="X">{x:.9g}</position>'
        f'<position coordinate="Y">{y:.9g}</position>'
        f'<position coordinate="Z">{z:.9g}</position>'
    )


def emit(f, meta, objects, frames, start):
    """Stream the XML in schema order. Each object uses its own pack and track."""

    def put(text):
        f.write(text.encode("utf-8"))

    title = quoteattr(meta["title"])
    duration = _stamp(_tick(frames))
    bed = meta["bed"]
    groups = [(1, bed, range(1, 11))]
    groups += [(i, o[0], [i]) for i, o in enumerate(objects, 11)]
    names = ["RoomCentric" + row[1] for row in _BED] + [o[0] for o in objects]
    put(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<ebuCoreMain xmlns="urn:ebu:metadata-schema:ebuCore_2016" xml:lang="en">'
        "<coreMetadata><format><audioFormatExtended>"
        f'<audioProgramme audioProgrammeID="APR_1001" audioProgrammeName={title} '
        f'start="{_stamp(_tick(start))}" end="{_stamp(_tick(start + frames))}">'
        "<audioContentIDRef>ACO_1001</audioContentIDRef></audioProgramme>"
        '<audioContent audioContentID="ACO_1001" audioContentName="Atmos_Master_Content">'
    )
    for i, _, _ in groups:
        put(f"<audioObjectIDRef>AO_{0x1000 + i:04X}</audioObjectIDRef>")
    put('<dialogue mixedContentKind="0">2</dialogue></audioContent>')
    for i, name, tracks in groups:
        put(
            f'<audioObject audioObjectID="AO_{0x1000 + i:04X}" audioObjectName={quoteattr(name)} '
            f'start="00:00:00.00000" duration="{duration}">'
            f"<audioPackFormatIDRef>AP_{_pack(i)}</audioPackFormatIDRef>"
        )
        for j in tracks:
            put(f"<audioTrackUIDRef>ATU_{j:08X}</audioTrackUIDRef>")
        put("</audioObject>")
    direct = 'typeDefinition="DirectSpeakers" typeLabel="0001"'
    moving = 'typeDefinition="Objects" typeLabel="0003"'
    for i, name, tracks in groups:
        put(
            f'<audioPackFormat audioPackFormatID="AP_{_pack(i)}" '
            f"audioPackFormatName={quoteattr(name)} {direct if i == 1 else moving}>"
        )
        for j in tracks:
            put(f"<audioChannelFormatIDRef>AC_{_channel(j)}</audioChannelFormatIDRef>")
        put("</audioPackFormat>")
    for i, name in enumerate(names, 1):
        suffix = _channel(i)
        put(
            f'<audioChannelFormat audioChannelFormatID="AC_{suffix}" '
            f"audioChannelFormatName={quoteattr(name)} {direct if i <= 10 else moving}>"
        )
        if i <= 10:
            _, _, x, y, z = _BED[i - 1]
            put(
                f'<audioBlockFormat audioBlockFormatID="AB_{suffix}_00000001">'
                f"<speakerLabel>{_LABELS[i - 1]}</speakerLabel>{_position(x, y, z)}</audioBlockFormat>"
            )
        else:
            _, size, diffuse, times, xyz = objects[i - 11]
            extent = "".join(f"<{k}>{size:.9g}</{k}>" for k in ("width", "depth", "height"))
            if diffuse:
                extent += "<diffuse>1</diffuse>"
            for j, (a, b, point) in enumerate(_positions(times, xyz, frames), 1):
                interp = "0" if j == 1 else "0.005208333"
                put(
                    f'<audioBlockFormat audioBlockFormatID="AB_{suffix}_{j:08X}" '
                    f'rtime="{_stamp(a)}" duration="{_stamp(b - a)}">'
                    f'{_position(*point)}{extent}<jumpPosition interpolationLength="{interp}">'
                    "1</jumpPosition></audioBlockFormat>"
                )
        put("</audioChannelFormat>")
    # The Dolby profile requires both the channel and pack link on a stream.
    pcm = 'formatLabel="0001" formatDefinition="PCM"'
    for i, name in enumerate(names, 1):
        suffix = _channel(i)
        put(
            f'<audioStreamFormat audioStreamFormatID="AS_{suffix}" '
            f"audioStreamFormatName={quoteattr('PCM_' + name)} {pcm}>"
            f"<audioChannelFormatIDRef>AC_{suffix}</audioChannelFormatIDRef>"
            f"<audioPackFormatIDRef>AP_{_pack(i)}</audioPackFormatIDRef>"
            f"<audioTrackFormatIDRef>AT_{suffix}_01</audioTrackFormatIDRef></audioStreamFormat>"
        )
    for i, name in enumerate(names, 1):
        suffix = _channel(i)
        put(
            f'<audioTrackFormat audioTrackFormatID="AT_{suffix}_01" '
            f"audioTrackFormatName={quoteattr('PCM_' + name)} {pcm}>"
            f"<audioStreamFormatIDRef>AS_{suffix}</audioStreamFormatIDRef></audioTrackFormat>"
        )
    for i in range(1, len(names) + 1):
        put(
            f'<audioTrackUID UID="ATU_{i:08X}" sampleRate="48000" bitDepth="24">'
            f"<audioTrackFormatIDRef>AT_{_channel(i)}_01</audioTrackFormatIDRef>"
            f"<audioPackFormatIDRef>AP_{_pack(i)}</audioPackFormatIDRef></audioTrackUID>"
        )
    put("</audioFormatExtended></format></coreMetadata></ebuCoreMain>")


def _number(text):
    try:
        x = float(text)
    except (TypeError, ValueError) as exc:
        raise ValueError("Expected a number in ADM metadata") from exc
    if not math.isfinite(x):
        raise ValueError("Non-finite ADM value")
    return x


def _add_key(item, block, a, duration, xyz):
    """Expand a sparse ADM jump into a hold and a short linear transition."""
    keys = item.setdefault("keys", [])
    target = a
    # Section 2.5.1 of the master profile treats events <30 ms apart as
    # continuous motion. For wider gaps, a jump starts at the new block.
    if keys and a - item["event"] >= 1440 and keys[-1][1:] != xyz:
        jump = block.find("jumpPosition")
        if jump is not None and jump.text in ("1", "true"):
            seconds = _number(jump.get("interpolationLength", "0"))
            if seconds < 0:
                raise ValueError("Negative object interpolation length")
            # Keep the target inside its own block, even for short blocks.
            target += round(min(seconds, (duration - 1) / _RATE) * _RATE)
            hold = a if target > a else a - 1
            if hold > round(keys[-1][0] * _RATE):
                keys.append([hold / _RATE, *keys[-1][1:]])
    item["event"] = a
    keys.append([target / _RATE, *xyz])


def _read_block(item, block, frames):
    """Decode one block then release its XML nodes, including dense DAW automation."""
    if block.findtext("cartesian") not in ("1", "true"):
        raise ValueError("Only Cartesian ADM positions are supported")
    fields = block.findall("position")
    coords = {p.get("coordinate"): _number(p.text) for p in fields}
    if (
        len(fields) != len(coords)
        or set(coords) not in ({"X", "Y"}, {"X", "Y", "Z"})
        or any(abs(v) > 1 for v in coords.values())
    ):
        raise ValueError("Invalid Cartesian coordinates")
    xyz = [coords["X"], coords["Y"], coords.get("Z", 0.0)]
    speaker = block.findtext("speakerLabel")
    if speaker is not None:
        if item or speaker not in _LABELS or xyz != list(_BED[_LABELS.index(speaker)][2:]):
            raise ValueError("Unexpected room-centric speaker or bed position")
        item["speaker"] = speaker
        return
    if "speaker" in item:
        raise ValueError("Mixed bed and object blocks")
    a = _sample(block.get("rtime"))
    duration = _sample(block.get("duration"))
    if a != item.get("end", 0) or duration <= 0 or a + duration > frames:
        raise ValueError("Object blocks must cover the audio without gaps or overlap")
    item["end"] = a + duration
    sizes = [_number(block.findtext(k, "0")) for k in ("width", "depth", "height")]
    diffuse = _number(block.findtext("diffuse", "0"))
    if (
        not 0 <= sizes[0] <= 1
        or len(set(sizes)) != 1
        or diffuse not in (0, 1)
        or sizes[0] != item.get("size", sizes[0])
        or ("size" in item and bool(diffuse) != item.get("diffuse", False))
    ):
        raise ValueError("Only constant isotropic object sizes and diffusion are supported")
    if _number(block.findtext("gain", "1")) != 1 or block.find("zoneExclusion") is not None:
        raise ValueError("Object gain automation and zone exclusions are unsupported")
    item["size"] = sizes[0]
    if diffuse:
        item["diffuse"] = True
    _add_key(item, block, a, duration, xyz)


def _structure(f, length, frames, count):
    """Bound reads to the AXML chunk. Do not resolve DTDs, external files or entities."""
    parser = ET.XMLPullParser(events=("start", "end"))
    stack = []
    top = {}
    blocks = {}
    tail = b""
    extended = 0
    serial = 0
    try:
        while length:
            data = f.read(min(65536, length))
            if not data:
                raise ValueError("Truncated AXML")
            length -= len(data)
            if not length:
                data = data.rstrip(b"\0")
            check = tail + data
            if b"\0" in check or b"<!DOCTYPE" in check or b"<!ENTITY" in check:
                raise ValueError("Expected UTF-8 ADM without DTD or entity declarations")
            tail = check[-10:]
            parser.feed(data)
            for event, elem in parser.read_events():
                if event == "start":
                    elem.tag = elem.tag.rsplit("}", 1)[-1]
                    stack.append(elem)
                    if len(stack) > 32:
                        raise ValueError("Excessively nested ADM metadata")
                    if elem.tag == "audioFormatExtended":
                        extended += 1
                    if elem.tag == "audioChannelFormat":
                        serial = 0
                    continue
                stack.pop()
                if elem.tag == "audioBlockFormat":
                    if not stack or stack[-1].tag != "audioChannelFormat":
                        raise ValueError("Misplaced audioBlockFormat")
                    channel = stack[-1]
                    key = channel.get("audioChannelFormatID", "").upper()
                    block = blocks.setdefault(key, {})
                    serial += 1
                    expected = f"AB_{key[3:]}_{serial:08X}"
                    if elem.get("audioBlockFormatID", "").upper() != expected:
                        raise ValueError("Invalid object block identifier or sequence")
                    _read_block(block, elem, frames)
                    channel.remove(elem)
                    elem.clear()
                elif stack and stack[-1].tag == "audioFormatExtended":
                    kind = elem.tag
                    identifier = elem.get("UID" if kind == "audioTrackUID" else kind + "ID")
                    if not identifier:
                        raise ValueError(f"Missing {kind} identifier")
                    group = top.setdefault(kind, {})
                    if identifier.upper() in group or len(group) >= count:
                        raise ValueError(f"Duplicate or excessive {kind} identifiers")
                    group[identifier.upper()] = elem
        parser.close()
    except (ET.ParseError, LookupError, UnicodeError) as exc:
        raise ValueError("Malformed ADM XML") from exc
    if extended != 1:
        raise ValueError("Expected one audioFormatExtended")
    return top, blocks


def _refs(element, child):
    return [(node.text or "").strip().upper() for node in element.findall(child)]


def _ref(element, child):
    ids = _refs(element, child)
    if len(ids) != 1 or not ids[0]:
        raise ValueError(f"Expected one {child}")
    return ids[0]


def _tracks(chna, count):
    if len(chna) != 4 + 40 * count or unpack_from("<HH", chna) != (count, count):
        raise ValueError("CHNA track count does not match PCM")
    mapped = {}
    positions = set()
    for j in range(count):
        index, uid, track, pack_id = unpack_from("<H12s14s11sx", chna, 4 + 40 * j)
        uid, track, pack_id = (s.decode("ascii").upper() for s in (uid, track, pack_id))
        if index in positions or uid in mapped or not 1 <= index <= count:
            raise ValueError("Invalid or repeated CHNA track assignment")
        mapped[uid] = (index - 1, track, pack_id)
        positions.add(index)
    return mapped


def _route(top, mapped, count):
    """Resolve UID -> track -> stream -> channel, cross-checking the CHNA links."""
    for tag in ("audioTrackUID", "audioTrackFormat", "audioStreamFormat", "audioChannelFormat"):
        if len(top.get(tag, {})) != count:
            raise ValueError(f"Expected one {tag} per audio channel")
    routed = {}
    for uid, (index, track, pack_id) in mapped.items():
        tr = top["audioTrackUID"][uid]
        if (
            tr.get("sampleRate") != "48000"
            or tr.get("bitDepth") != "24"
            or _ref(tr, "audioTrackFormatIDRef") != track
            or _ref(tr, "audioPackFormatIDRef") != pack_id
        ):
            raise ValueError("Track UID conflicts with CHNA or PCM format")
        track_format = top["audioTrackFormat"][track]
        stream = top["audioStreamFormat"][_ref(track_format, "audioStreamFormatIDRef")]
        if any(node.get("formatDefinition") != "PCM" for node in (track_format, stream)):
            raise ValueError("ADM track and stream must reference PCM")
        channel = _ref(stream, "audioChannelFormatIDRef")
        if (
            _ref(stream, "audioTrackFormatIDRef") != track
            or (
                stream.find("audioPackFormatIDRef") is not None
                and _ref(stream, "audioPackFormatIDRef") != pack_id
            )
            or channel not in top["audioChannelFormat"]
            or channel in routed
        ):
            raise ValueError("Invalid or duplicated track and stream routing")
        routed[channel] = (index, uid, pack_id)
    return routed


def _programme(top, frames):
    if len(top.get("audioProgramme", {})) != 1:
        raise ValueError("Expected a single ADM programme")
    programme = next(iter(top["audioProgramme"].values()))
    start = _sample(programme.get("start"))
    if _sample(programme.get("end")) - start != frames:
        raise ValueError("Programme duration does not match audio")
    content = _refs(programme, "audioContentIDRef")
    if sorted(content) != sorted(top["audioContent"]):
        raise ValueError("Programme contains invalid content references")
    ids = [k for c in content for k in _refs(top["audioContent"][c], "audioObjectIDRef")]
    if sorted(ids) != sorted(top["audioObject"]):
        raise ValueError("Content contains invalid object references")
    return {"title": _name(programme.get("audioProgrammeName")), "start": start / _RATE}


def parse(f, length, frames, count, chna, modes):
    mapped = _tracks(chna, count)
    top, blocks = _structure(f, length, frames, count)
    try:
        meta = _programme(top, frames)
        routed = _route(top, mapped, count)
        bed = {}
        moving = {}
        if len(top["audioPackFormat"]) != count - 9 or len(top["audioObject"]) != count - 9:
            raise ValueError("Expected one 7.1.2 pack and one pack per mono object")
        for obj in top["audioObject"].values():
            if _sample(obj.get("start", obj.get("startTime"))) or _sample(obj.get("duration")) != frames:
                raise ValueError("Objects must start at zero and span the whole programme")
            name = _name(obj.get("audioObjectName"))
            pack_id = _ref(obj, "audioPackFormatIDRef")
            pack_node = top["audioPackFormat"][pack_id]
            ids = _refs(pack_node, "audioChannelFormatIDRef")
            uids = _refs(obj, "audioTrackUIDRef")
            if len(ids) != len(uids) or len(ids) not in (1, 10):
                raise ValueError("Unsupported ADM pack layout")
            is_bed = len(ids) == 10
            expected = "DirectSpeakers" if is_bed else "Objects"
            if pack_node.get("typeDefinition") != expected:
                raise ValueError("Incorrect ADM pack type")
            for channel, uid in zip(ids, uids, strict=True):
                index, routed_uid, routed_pack = routed[channel]
                if (
                    uid != routed_uid
                    or pack_id != routed_pack
                    or top["audioChannelFormat"][channel].get("typeDefinition") != expected
                ):
                    raise ValueError("Pack and channel assignments disagree")
                block = blocks[channel]
                if is_bed:
                    meta["bed"] = name
                    bed[block["speaker"]] = index
                else:
                    if block.pop("end") != frames:
                        raise ValueError("Automation ends before the audio")
                    block.pop("event")
                    moving[index] = dict(block, name=name, mode=modes[index] if modes else "mid")
        order = [bed[label] for label in _LABELS] + sorted(moving)
        if sorted(order) != list(range(count)):
            raise ValueError("Incomplete or duplicate channel assignments")
        if modes:
            bed_modes = [modes[i] for i in order[:10]]
            if bed_modes[3] != "off":
                raise ValueError("Expected the LFE headphone mode to be off")
            if bed_modes != BED_MODES:
                meta["bed_modes"] = bed_modes
        meta["objects"] = [moving[i] for i in sorted(moving)]
        return meta, order
    except KeyError as exc:
        raise ValueError(f"Invalid or missing ADM reference {exc}") from exc
