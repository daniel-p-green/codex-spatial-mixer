"""Shared render graph for the editor and the command line."""
from __future__ import annotations

import math
import os
from pathlib import Path
import tempfile

import numpy as np

import adm
import apple
import spatial
from . import media, project
from .media import RATE

FORMATS = ('binaural', 'stereo', '5.1', '7.1.4', 'adm', 'apple', 'movie')


def extension(target):
    return '.mp4' if target in ('apple', 'movie') else '.wav'


def amplitude(db):
    return 10. ** (db / 20.)


def fader(track, solo_active):
    if track['mute'] or (solo_active and not track['solo']):
        return 0.
    return amplitude(track['gain'])


def source(root, track, duration):
    """Place original samples on the timeline, with sample-accurate gain keys."""
    frames = round(duration * RATE)
    data = project.read_track(root, track)
    result = np.zeros((frames, *data.shape[1:]), dtype=np.float32)
    first = round(track['at'] * RATE)
    segment = result[first:first + len(data)]
    segment[:] = data[:len(segment)]
    if track['levels']:
        secs, levels = np.asarray(track['levels']).T
        for lo in range(0, len(segment), RATE):
            block = segment[lo:lo + RATE]
            samples = np.arange(lo, lo + len(block)) + first
            db = np.interp(samples, secs * RATE, levels)
            envelope = np.power(10., db * .05).astype(np.float32)
            block *= envelope if block.ndim == 1 else envelope[:, None]
    return result


def monitor(root, track, duration, target):
    """Individual linear preview. Live faders, solo and master run in Web Audio."""
    if target not in ('binaural', 'stereo'):
        raise ValueError('Choose stereo or binaural monitoring.')
    data = source(root, track, duration)
    if track['kind'] == 'bed':
        return spatial.render_bed(data, target)
    return spatial.render_object(data, track, target)


def waveform(root, track, buckets=2048):
    samples = project.read_track(root, track)
    weight = np.max(np.abs(samples), axis=1) if samples.ndim == 2 else np.abs(samples)
    offsets = np.linspace(0, len(weight), min(len(weight), buckets), endpoint=False, dtype=int)
    peaks = np.maximum.reduceat(weight, offsets)
    return np.round(peaks, 5).tolist()


def _timebase(fps):
    for base in (24000 / 1001, 24, 25, 30000 / 1001, 30):
        if any(abs(fps - base * n) < .001 for n in (1, 2, 4)):
            return base
    return 30.


def collect(root, doc):
    """Build 7.1.2 plus one unpanned mono channel per object for interchange."""
    project.validate(doc, root)
    if not doc['tracks']:
        raise ValueError('Import at least one track before exporting.')
    solo = any(t['solo'] for t in doc['tracks'])
    count = sum(t['kind'] == 'object' for t in doc['tracks'])
    data = np.zeros((round(doc['duration'] * RATE), 10 + count), np.float32)
    meta = dict(title=doc['title'], fps=_timebase(doc['fps']), bed='Bed',
                start=doc['start'], objects=[])
    for field in ('drop_frame', 'bed_modes'):
        if field in doc:
            meta[field] = doc[field]
    for t in doc['tracks']:
        if t['kind'] == 'bed':
            dst = data[:, :10]
            meta['bed'] = t['name']
        else:
            dst = data[:, 10 + len(meta['objects'])]
            meta['objects'].append({k: t[k] for k in ('name', 'keys', 'mode', 'size', 'diffuse')
                                    if k in t})
        gain = fader(t, solo) * amplitude(doc['master'])
        if gain:
            np.multiply(source(root, t, doc['duration']), gain, out=dst)
    return data, meta


def export(root, doc, target, output):
    """Print a saved snapshot. Publish a new file only after successful encoding."""
    if target not in FORMATS:
        raise ValueError('Unknown mix format.')
    output = Path(output).absolute()
    if output.suffix.lower() != extension(target):
        raise ValueError('Use a filename ending in ' + extension(target))
    if os.path.lexists(output):
        raise ValueError('Choose a new filename. The output already exists.')
    if target == 'movie' and not doc.get('video'):
        raise ValueError('Attach a picture for the binaural movie export.')
    if target == 'apple' and not apple.available():
        raise ValueError('Apple Spatial Audio needs macOS 26 or later with access to system codecs.')
    picture = (project.safe_path(root, doc['video']['source'])
               if doc.get('video') and target in ('movie', 'apple') else None)
    pcm, meta = collect(root, doc)
    layout = {'apple': '7.1.4', 'movie': 'binaural'}.get(target, target)
    if layout != 'adm':
        pcm = spatial.render(pcm, meta['objects'], layout)
    if not np.isfinite(pcm).all():
        raise ValueError('Mix produced invalid samples. Check levels and source media.')
    peak = max(abs(float(pcm.min())), float(pcm.max()))
    # Preserve the whole mix, including its dynamics, if an overload would clip.
    trim = -1. - 20 * math.log10(peak) if peak > 1. else 0.
    if trim:
        pcm *= amplitude(trim)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix='.mix-') as directory:
        result = Path(directory) / ('print' + extension(target))
        if target == 'adm':
            adm.write(result, pcm, meta)
        elif target in ('apple', 'movie'):
            wave = Path(directory) / 'print.wav'
            media.write_wave(wave, pcm, apple_order=target == 'apple')
            if target == 'apple':
                apple.encode(wave, result, video=picture)
            else:
                media.movie(picture, wave, result)
        else:
            media.write_wave(result, pcm)
        os.link(result, output)
    return dict(file=output.name, format=target, channels=pcm.shape[1], frames=len(pcm),
                sampleRate=RATE, duration=len(pcm) / RATE, revision=doc['revision'],
                peakDb=round(20 * math.log10(peak) + trim, 3) if peak else None,
                trimDb=round(trim, 3), bytes=output.stat().st_size,
                timebase=meta['fps'] if target == 'adm' else None)
