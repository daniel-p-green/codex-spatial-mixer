"""A session is a portable JSON document plus immutable local media."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import secrets
import shutil
import tempfile

from filelock import FileLock
import numpy as np
from scipy.io import wavfile

import adm
from . import media
from .media import RATE, MAX_SECONDS

DOCUMENT = 'project.json'
MAX_DOCUMENT = 24 * 1024 * 1024
ID = re.compile(r'[a-f0-9]{16}')
MODES = ('off', 'near', 'mid', 'far')


class Conflict(ValueError):
    """Another writer saved a version since this editor loaded it."""


def _check(condition, message):
    if not condition:
        raise ValueError(message)


def _number(value, lo, hi, name):
    _check(type(value) in (int, float) and lo <= value <= hi,
           f'{name} must be a number between {lo:g} and {hi:g}.')
    return value


def _label(value):
    _check(isinstance(value, str) and 1 <= len(value.strip()) <= 120 and value.isprintable(),
           'Use a nonempty printable name up to 120 characters.')


def safe_path(root, relative):
    """Access only regular files below a real media directory."""
    path = Path(relative)
    _check(len(path.parts) == 2 and path.parts[0] == 'media' and path.parts[1] not in ('.', '..'),
           'Invalid media path.')
    full = root / path
    _check(not full.parent.is_symlink() and not full.is_symlink() and full.is_file(),
           'Missing or linked media. Restore the original media folder.')
    return full


def _curve(keys, duration, position):
    _check(isinstance(keys, list) and len(keys) <= 50000 and (not position or keys),
           'Expected up to 50,000 keys. Each object needs at least one position.')
    before = -1
    for row in keys:
        _check(isinstance(row, list) and len(row) == (4 if position else 2),
               'Use [seconds, x, y, z] for positions and [seconds, dB] for levels.')
        t = _number(row[0], 0, duration, 'Key time')
        sample = min(round(t * RATE), round(duration * RATE) - 1)
        _check(before < sample, 'Keys must be in increasing order on distinct samples.')
        before = sample
        if position:
            for i in (1, 2, 3):
                _number(row[i], 0 if i == 3 else -1, 1, 'XYZ'[i - 1])
        else:
            _number(row[1], -96, 12, 'Automated gain')


def validate(doc, root=None):
    _check(isinstance(doc, dict) and doc.get('version') == 1, 'Expected a Soundstage v1 project.')
    _label(doc.get('title'))
    _number(doc.get('fps'), .5, 240, 'Frame rate')
    _number(doc.get('start'), 0, 359879, 'Start timecode')
    duration = _number(doc.get('duration'), 1 / RATE, MAX_SECONDS, 'Duration')
    _number(doc.get('master'), -60, 12, 'Master trim')
    _check(type(doc.get('revision')) is int and doc['revision'] >= 0, 'Invalid project revision.')
    _check(type(doc.get('drop_frame', False)) is bool, 'Invalid drop-frame setting.')
    video = doc.get('video')
    if video is not None:
        _check(isinstance(video, dict), 'Invalid picture reference.')
        _label(video.get('name'))
        for field, suffix in (('source', r'\.(?:mov|mp4|m4v)'), ('proxy', r'\.mp4')):
            name = video.get(field)
            _check(isinstance(name, str) and re.fullmatch('media/[a-f0-9]{16}' + suffix, name),
                   'Invalid picture path.')
            if root:
                safe_path(root, name)
        _check(abs(_number(video.get('duration'), 0, MAX_SECONDS, 'Picture duration')
                   - duration) < 1 / doc['fps'], 'Picture and mix lengths must match within one frame.')
    tracks = doc.get('tracks')
    _check(isinstance(tracks, list) and len(tracks) <= 33, 'Use one bed and up to 32 objects.')
    ids = set()
    beds = 0
    for track in tracks:
        _check(isinstance(track, dict), 'Expected a track.')
        name = track.get('name')
        _label(name)
        ident = track.get('id')
        _check(isinstance(ident, str) and ID.fullmatch(ident) and ident not in ids, 'Invalid track ID.')
        ids.add(ident)
        _check(track.get('source') == f'media/{ident}.wav', 'Invalid track path.')
        if root:
            safe_path(root, track['source'])
        _check(type(track.get('frames')) is int and 0 < track['frames'] <= MAX_SECONDS * RATE,
               f'{name} has an invalid length.')
        _number(track.get('at'), 0, duration - 1 / RATE, 'Clip start')
        _check(round(track['at'] * RATE) + track['frames'] <= round(duration * RATE),
               f'{name} would run past the end. Move it earlier or extend the mix.')
        _number(track.get('gain'), -60, 12, 'Track gain')
        for flag in ('mute', 'solo'):
            _check(type(track.get(flag)) is bool, f'Invalid {flag} setting.')
        _curve(track.get('levels'), duration, False)
        if track.get('kind') == 'bed':
            beds += 1
            _check(track.get('keys') == [], 'A 7.1.2 bed has fixed speaker positions.')
        else:
            _check(track.get('kind') == 'object', 'Expected an object or 7.1.2 bed.')
            _number(track.get('size'), 0, 1, 'Object size')
            _check(track.get('mode') in MODES, 'Choose off, near, mid or far for binaural distance.')
            _check(type(track.get('diffuse', False)) is bool, 'Invalid diffuse setting.')
            _curve(track.get('keys'), duration, True)
    _check(beds <= 1 and len(tracks) - beds <= 32, 'Use one bed and up to 32 objects.')
    _check(duration * (10 + len(tracks) - beds) <= 3000,
           'This mix exceeds 3,000 channel-seconds. Shorten it or use fewer objects.')
    return doc


def load(root):
    path = root / DOCUMENT
    _check(not path.is_symlink() and path.is_file(), f'No project in {root.name}.')
    _check(path.stat().st_size <= MAX_DOCUMENT, 'Project file exceeds 24 MiB.')
    return validate(json.loads(path.read_text(encoding='utf-8')), root)


def _write(root, doc):
    data = (json.dumps(validate(doc, root), ensure_ascii=False, allow_nan=False,
                       indent=2) + '\n').encode()
    _check(len(data) <= MAX_DOCUMENT, 'Project file exceeds 24 MiB.')
    temp = tempfile.NamedTemporaryFile(dir=root, prefix='.project-', delete=False)
    try:
        with temp:
            temp.write(data)
            temp.flush()
            os.fsync(temp.fileno())
        os.replace(temp.name, root / DOCUMENT)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def save(root, doc):
    """Commit a complete edit atomically, including CLI versus browser edits."""
    with FileLock(str(root / '.edit.lock'), timeout=5):
        current = load(root)
        if doc.get('revision') != current['revision']:
            raise Conflict('A newer edit was saved. Reload the project to pick up those changes.')
        new = dict(doc, revision=current['revision'] + 1)
        _write(root, new)
        return new


def blank(title, duration=16., fps=24.):
    return validate(dict(version=1, revision=0, title=title, duration=duration, fps=fps,
                         start=3600., master=0., tracks=[], video=None))


def _store(root, doc, name, samples, *, gain=0., keys=None, size=0., mode='mid', at=0., **attrs):
    ident = secrets.token_hex(8)
    source = f'media/{ident}.wav'
    path = root / source
    _check(not path.parent.is_symlink() and path.parent.is_dir(), 'Invalid media folder.')
    bed = samples.ndim == 2 and samples.shape[1] == 10
    _check(bed or samples.ndim == 1, 'Expected a mono object or ten-channel bed.')
    track = dict(id=ident, name=name, source=source, kind='bed' if bed else 'object',
                 frames=len(samples), at=at, gain=gain, mute=False, solo=False,
                 keys=[] if bed else (keys or [[at, 0., 1., 0.]]), size=size, mode=mode,
                 levels=[], **attrs)
    doc['tracks'].append(track)
    validate(doc)
    with path.open('xb') as stream:
        wavfile.write(stream, RATE, np.ascontiguousarray(samples, dtype=np.float32))
    return track


def attach(root, doc, source, preview=None):
    """Preserve the complete source and strip any guide audio from the monitor."""
    folder = root / 'media'
    _check(not folder.is_symlink() and folder.is_dir(), 'Invalid media folder.')
    dest = 'media/' + secrets.token_hex(8) + source.suffix.lower()
    proxy = 'media/' + secrets.token_hex(8) + '.mp4'
    try:
        seconds, fps = media.picture(source, root / dest, root / proxy, preview)
        if doc['tracks']:
            _check(abs(doc['duration'] - seconds) < 1 / fps,
                   'Match the picture and mix lengths within one frame before attaching.')
        else:
            doc['duration'] = round(seconds * RATE) / RATE
        doc['fps'] = fps
        doc['video'] = dict(source=dest, proxy=proxy, name=source.name[:120], duration=seconds)
        return validate(doc)
    except BaseException:
        for relative in (dest, proxy):
            (root / relative).unlink(missing_ok=True)
        raise


def create(root, *, title=None, duration=16., fps=24., demo=False, master=None,
           picture=None, proxy=None):
    """Build in a private staging directory before publishing a complete project."""
    _check(not (demo and master), 'Select one source for this project.')
    _check(not root.exists() and not root.is_symlink(), 'Choose a new project directory.')
    root.parent.mkdir(parents=True, exist_ok=True)
    temp = Path(tempfile.mkdtemp(prefix='.import-', dir=root.parent))
    try:
        (temp / 'media').mkdir()
        if demo:
            from .demo import stems
            doc = blank(title or 'Night Crossing')
            doc['art'] = 'night-crossing'
            for name, audio, gain, keys, size, mode in stems():
                _store(temp, doc, name, audio, gain=gain, keys=keys, size=size, mode=mode)
        elif master:
            _check(master.stat().st_size <= 480 * 1024**2, 'Choose an ADM under 480 MiB.')
            samples, meta = adm.read(master)
            doc = blank(title or meta['title'], len(samples) / RATE, meta['fps'])
            for key in ('start', 'drop_frame', 'bed_modes'):
                if key in meta:
                    doc[key] = meta[key]
            _store(temp, doc, meta['bed'], samples[:, :10])
            for i, obj in enumerate(meta['objects']):
                _store(temp, doc, samples=samples[:, i + 10], **obj)
        else:
            doc = blank(title or root.name, duration, fps)
        if picture:
            attach(temp, doc, picture, proxy)
        _write(temp, doc)
        _check(not root.exists() and not root.is_symlink(), 'Choose a new project directory.')
        temp.rename(root)
        return doc
    finally:
        if temp.exists():
            shutil.rmtree(temp)


def add(root, doc, source, *, at=0., xyz=None, name=None, gain=0.):
    samples = media.decode(source)
    end = (round(at * RATE) + len(samples)) / RATE
    if not doc.get('video'):
        doc['duration'] = max(doc['duration'], end)
    elif end > doc['duration']:
        raise ValueError('Stem runs past the picture. Trim it or move it earlier.')
    for i in range(samples.shape[1]):
        stereo = samples.shape[1] == 2
        label = (name or source.stem)[:116] + ((' L', ' R')[i] if stereo else '')
        pos = xyz if xyz is not None else ([(-1., 1.)[i], 1., 0.] if stereo else [0., 1., 0.])
        _store(root, doc, label, samples[:, i], gain=gain, at=at, keys=[[at, *pos]])
    return doc


def import_media(root, doc, paths, *, preview=None, at=0., xyz=None, name=None, gain=0.):
    """Commit a whole batch or leave both the document and its media untouched."""
    pictures = [p for p in paths if p.suffix.lower() in media.VIDEO]
    _check(len(pictures) <= 1, 'Choose just one picture.')
    _check(not preview or pictures, 'A preview needs an MP4 or MOV source.')
    _check((root / 'media').is_dir() and not (root / 'media').is_symlink(), 'Invalid media folder.')
    with tempfile.TemporaryDirectory(prefix='.pending-', dir=root) as directory:
        temp = Path(directory)
        (temp / 'media').mkdir()
        pending = dict(doc, tracks=list(doc['tracks']))
        if pictures:
            attach(temp, pending, pictures[0], preview)
        for path in paths:
            if path not in pictures:
                add(temp, pending, path, at=at, xyz=xyz, name=name, gain=gain)
        linked = []
        try:
            for item in (temp / 'media').iterdir():
                new = root / 'media' / item.name
                os.link(item, new)
                linked.append(new)
            return save(root, pending)
        except Exception:
            for item in linked:
                item.unlink(missing_ok=True)
            raise


def track_by(doc, name):
    matches = [t for t in doc['tracks'] if name in (t['id'], t['name'])]
    if len(matches) != 1:
        raise ValueError('Use an exact track name or unique ID from inspect.')
    return matches[0]


def set_key(track, at, values, *, level=False):
    if not level and track['kind'] == 'bed':
        raise ValueError('Only mono objects can move.')
    field = 'levels' if level else 'keys'
    curve = [r for r in track[field] if round(r[0] * RATE) != round(at * RATE)]
    track[field] = sorted(curve + [[at, *values]])


def read_track(root, track):
    rate, samples = wavfile.read(safe_path(root, track['source']), mmap=True)
    expected = (track['frames'], 10) if track['kind'] == 'bed' else (track['frames'],)
    _check(rate == RATE and samples.dtype == np.float32 and samples.shape == expected,
           f"Media changed for {track['name']}. Restore its original WAV.")
    _check(np.isfinite(samples).all(), 'Invalid audio samples.')
    return samples
