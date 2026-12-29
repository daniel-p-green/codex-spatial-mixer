"""Linear 48 kHz bed and object renders for headphones and speakers.

The headphone renderer uses measured SADIE II D2 responses. See NOTICE.md.
Audio has shape [samples, channels] except for the 1-D render_object input.
"""
from functools import lru_cache
import json
from pathlib import Path

import numpy as np
from scipy.fft import rfft, irfft
from scipy.signal import oaconvolve


__all__ = ['render', 'render_bed', 'render_object']

_RATE = 48000
_HOP = 192                         # 4 ms updates
_FFT = 640                         # 384-sample frame + 256-tap HRIR - 1
_WIDTH = {'stereo': 2, 'binaural': 2, '5.1': 6, '7.1.4': 12}
_PAIR = np.float32(np.sqrt(.5))
_OMEGA = np.linspace(0, np.pi, _FFT//2+1, dtype=np.float32)
_WINDOW = np.sin(np.arange(2*_HOP)*np.pi/(2*_HOP))**2
_WINDOW = _WINDOW.astype(np.float32)


def _width(target):
    if target not in _WIDTH:
        raise ValueError('Expected stereo, binaural, 5.1 or 7.1.4')
    return _WIDTH[target]


def _audio(pcm, channels=None):
    a = np.asarray(pcm, dtype=np.float32)
    if channels is None:
        if a.ndim != 1:
            raise ValueError('Expected a one-dimensional mono object')
    elif a.ndim != 2 or a.shape[1] != channels:
        raise ValueError(f'Expected {channels} channels with samples on the first axis')
    if not np.isfinite(a).all():
        raise ValueError('Audio contains a non-finite sample')
    return a


def _path(obj, n):
    keys = np.asarray(obj.get('keys', ()), dtype=np.float64)
    if keys.ndim != 2 or keys.shape[1] != 4 or not len(keys):
        raise ValueError('Each object needs [seconds, x, y, z] keys')
    if not np.isfinite(keys).all() or np.any(np.diff(keys[:, 0]) < 0):
        raise ValueError('Expected finite keys in chronological order')
    if np.any(keys[:, 1:] < (-1, -1, 0)) or np.any(keys[:, 1:] > 1):
        raise ValueError('x and y must be in [-1, 1], z in [0, 1]')
    # Keep the last edit at coincident times. Outside the key span hold
    # the endpoint position rather than extrapolating into another quadrant.
    keys = keys[np.r_[keys[:-1, 0] != keys[1:, 0], True]]
    ticks = np.arange((n+_HOP-1)//_HOP + 1)*(_HOP/_RATE)
    xyz = np.column_stack([np.interp(ticks, keys[:, 0], column)
                           for column in keys[:, 1:].T])
    return xyz


def _speaker_gains(xyz, size, target):
    x, y, z = xyz.T
    if target == 'stereo':
        angle = np.pi/4 * (1 + x*(1-size))
        return np.column_stack((np.cos(angle), np.sin(angle))).astype(np.float32)

    # Horizontal ring in room coordinates, with corners at ±45 and ±135.
    # On 5.1 the side and rear position on each wall share one speaker.
    angles = np.array([-135., -90., -45., 0., 45., 90., 135., 225.])
    channels = np.array([6,4,0,2,1,5,7,6] if target == '7.1.4' else [4,4,0,2,1,5,5,4])
    az = np.degrees(np.arctan2(x, y))
    az = np.where(az < -135, az + 360, az)
    left = np.searchsorted(angles, az, side='right') - 1
    right = left + 1
    phase = (az-angles[left]) / (angles[right]-angles[left]) * (np.pi/2)
    g = np.zeros((len(x), _WIDTH[target]))
    i = np.arange(len(x))
    g[i, channels[left]] = np.cos(phase)
    g[i, channels[right]] += np.sin(phase)
    g /= np.linalg.norm(g, axis=1)[:, None]
    # At room center the azimuth is undefined. Spread over the horizontal
    # ring before reaching that point so trajectories through it stay smooth.
    radial = np.minimum(1, np.hypot(x, y)/.28)
    spread = 1-(1-size)*radial**2*(3-2*radial)
    floor = np.unique(channels)
    g *= (1-spread[:, None])
    g[:, floor] += spread[:, None] / np.sqrt(len(floor))
    g /= np.linalg.norm(g, axis=1)[:, None]
    if target == '7.1.4':
        top = np.sin(z*np.pi/2)
        g *= np.cos(z*np.pi/2)[:, None]
        width = np.pi/4*(1+x*(1-size))
        depth = np.pi/4*(1-y*(1-size))
        g[:, 8] = top*np.cos(depth)*np.cos(width)
        g[:, 9] = top*np.cos(depth)*np.sin(width)
        g[:, 10] = top*np.sin(depth)*np.cos(width)
        g[:, 11] = top*np.sin(depth)*np.sin(width)
    g[np.abs(g) < 1e-12] = 0
    return g.astype(np.float32)


def _pan(x, xyz, size, target):
    gains = _speaker_gains(xyz, size, target)
    output = np.empty((len(x), gains.shape[1]), np.float32)
    # Interpolate gains between control points without allocating a second
    # full-length multichannel track. Adjacent gains have unit energy.
    ramp = np.arange(_HOP, dtype=np.float32)[None, :, None]/_HOP
    for i in range(0, len(gains)-1, 512):
        j = min(i+512, len(gains)-1)
        g = gains[i:j, None, :] + ramp*(gains[i+1:j+1]-gains[i:j])[:, None, :]
        segment = slice(i*_HOP, j*_HOP)
        src = x[segment]
        output[segment] = src[:, None] * g.reshape(-1, gains.shape[1])[:len(src)]
    return output


@lru_cache(maxsize=1)
def _bank():
    root = Path(__file__).parent
    meta = json.loads((root/'kemar.json').read_text(encoding='utf-8'))
    if meta['sampleRate'] != _RATE or meta['taps'] != 256:
        raise ValueError('Incompatible KEMAR sample rate or filter length')
    angles = np.asarray(meta['directions'])
    elevations = np.unique(angles[:, 1])
    ir = np.fromfile(root/'kemar.bin', '<f4').reshape(len(angles), 2, 256)
    delay = np.asarray(meta['delayDifferences'], dtype=np.float32)
    # Align left and right arrivals before spatial interpolation. Otherwise
    # neighboring measurements partially cancel each other at high frequencies.
    phase = np.exp((.5j*delay[:, None])*_OMEGA)
    spectra = rfft(ir, n=_FFT)
    spectra[:, 0] *= phase
    spectra[:, 1] *= phase.conj()
    return elevations, spectra, delay, meta['centerDelaySamples']


def _filters(xyz, size):
    elevations, bank, delays, _ = _bank()
    x, y, z = xyz.T
    radius = np.linalg.norm(xyz, axis=1)
    az = np.degrees(np.arctan2(x, y))
    el = np.degrees(np.arctan2(z, np.hypot(x, y)))
    # Each 5-degree azimuth row has 37 points. Zenith is a single point.
    a = np.abs(az)/5
    a0 = np.minimum(35, a.astype(int))
    e0 = np.clip(np.searchsorted(elevations, el)-1, 0, len(elevations)-2)
    u = (a-a0).astype(np.float32)
    v = ((el-elevations[e0])/(elevations[e0+1]-elevations[e0])).astype(np.float32)
    spec = np.zeros((len(xyz), 2, _FFT//2+1), np.complex64)
    time = np.zeros(len(xyz), np.float32)
    for row, row_weight in ((e0, 1-v), (e0+1, v)):
        for col, col_weight in ((a0, 1-u), (a0+1, u)):
            idx = np.minimum(row*37+col, len(bank)-1)
            weight = row_weight*col_weight
            spec += bank[idx]*weight[:, None, None]
            time += delays[idx]*weight
    # Symmetric measurements make the rear wrap and the pole continuous.
    negative = az < 0
    spec[negative] = spec[negative, ::-1]
    time[negative] *= -1
    if size:
        # Broader objects blend the aligned ears and reduce the time cue.
        blend = np.float32(.36*size)
        spec = spec*(1-blend) + spec[:, ::-1]*blend
        time *= (1 - .60*size)
    if np.any(radius < .23):
        t = np.minimum(1, radius/.23).astype(np.float32)
        t = t*t*(3-2*t)
        spec *= t[:, None, None]
        spec += (1-t)[:, None, None]*bank[0]
        time *= t
    phase = np.exp((-.5j*time[:, None])*_OMEGA)
    spec[:, 0] *= phase
    spec[:, 1] *= phase.conj()
    return spec


def _moving_ears(x, xyz, size):
    # Each source sample belongs to two raised-cosine frames whose weights
    # sum to one. Add the complete filtered tails, including across batches.
    count = len(xyz)
    padded = np.pad(x, (_HOP, count*_HOP - len(x)))
    frames = np.lib.stride_tricks.sliding_window_view(padded, 2*_HOP)[::_HOP]
    result = np.zeros((count+3, _HOP, 2), np.float32)
    for i in range(0, count, 256):
        j = min(i+256, count)
        filters = _filters(xyz[i:j], size)
        src = rfft(frames[i:j] * _WINDOW, n=_FFT)
        blocks = irfft(filters*src[:, None, :], n=_FFT)
        for k, start in enumerate(range(0, _FFT, _HOP)):
            segment = blocks[:, :, start:start+_HOP].transpose(0, 2, 1)
            result[i+k:j+k, :segment.shape[1]] += segment
    return result[1:].reshape(-1, 2)[:len(x)]


def _perspective(direct, mode, size):
    """Short cross-channel room reflections and gentle high-frequency loss."""
    if mode == 'near':
        return direct
    # Fixed distance colors only. Never infer a new fader gain from radius.
    level, air, wet = (.96, .07, .095) if mode == 'mid' else (.88, .20, .19)
    soft = direct.copy()
    soft[1:] = .5*(direct[1:] + direct[:-1])
    out = level*((1-air)*direct + air*soft)
    # Irregular reflection times keep the direct sound legible. Opposite
    # signs avoid building up gain in the bass on sustained material.
    for delay, amplitude, cross in ((337, .72, True), (509, -.51, False),
                                    (733, .41, True), (1061, -.32, True),
                                    (1517, .23, False), (2221, -.16, True)):
        if delay >= len(out):
            break
        source = soft[:-delay, ::-1] if cross else soft[:-delay]
        out[delay:] += (wet*(1+.25*size)*amplitude)*source
    return out


def render_object(mono, obj, target):
    """Render one gain-adjusted mono source and its room-coordinate motion."""
    width = _width(target)
    x = _audio(mono)
    size = float(obj.get('size', 0))
    mode = obj.get('mode', 'mid')
    if not 0 <= size <= 1:
        raise ValueError('Object size must be in [0, 1]')
    if mode not in ('near', 'mid', 'far', 'off'):
        raise ValueError('Expected near, mid, far or off')
    xyz = _path(obj, len(x))
    if not len(x) or not np.any(x):
        return np.zeros((len(x), width), np.float32)
    if target != 'binaural' or mode == 'off':
        return _pan(x, xyz, size, 'stereo' if target == 'binaural' else target)
    direct = _moving_ears(x, xyz, size)
    return _perspective(direct, mode, size).astype(np.float32, copy=False)


def _ear_bed(bed, out):
    directions = ((-30, 0), (30, 0), (0, 0), None, (-90, 0), (90, 0),
                  (-145, 0), (145, 0), (-90, 45), (90, 45))
    for i, direction in enumerate(directions):
        x = bed[:, i]
        if not np.any(x):
            continue
        if direction is None:
            delay = _bank()[-1]
            out[delay:] += .31622777*x[:-delay, None]
            continue
        a, e = np.radians(direction)
        pos = np.array([[np.sin(a)*np.cos(e), np.cos(a)*np.cos(e), np.sin(e)]])
        h = irfft(_filters(pos, 0)[0], n=_FFT)[:, :256]
        for ear in range(2):
            out[:, ear] += oaconvolve(x, h[ear], mode='full')[:len(x)]


def render_bed(pcm, target):
    """Render the 7.1.2 bed ordered L R C LFE Lss Rss Lrs Rrs Lts Rts."""
    bed = _audio(pcm, 10)
    out = np.zeros((len(bed), _width(target)), np.float32)
    if target == 'binaural':
        _ear_bed(bed, out)
    elif target == 'stereo':
        out[:] = bed[:, :2]
        out += _PAIR*bed[:, 2:3] + .31622777*bed[:, 3:4]
        out += .5*(bed[:, 4:6]+bed[:, 6:8]+bed[:, 8:10])
    elif target == '5.1':
        out[:, :4] = bed[:, :4]
        out[:, :2] += .5*bed[:, 8:10]
        out[:, 4:6] = _PAIR*(bed[:, 4:6]+bed[:, 6:8]) + .5*bed[:, 8:10]
    else:
        out[:, :8] = bed[:, :8]
        out[:, 8:10] = out[:, 10:12] = _PAIR*bed[:, 8:10]
    return out


def render(pcm, objects, target):
    """Sum the bed and gain-adjusted object tracks, with no peak management."""
    objects = list(objects)
    pcm = _audio(pcm, 10 + len(objects))
    output = render_bed(pcm[:, :10], target)
    for i, obj in enumerate(objects):
        output += render_object(pcm[:, 10+i], obj, target)
    return output
