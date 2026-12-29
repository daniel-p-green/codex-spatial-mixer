"""Local file conversion and speaker-labelled WAV output."""
from fractions import Fraction
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess

import numpy as np

RATE = 48000
MAX_SECONDS = 120
VIDEO = {'.mp4', '.mov'}
DEMUX = {'.wav': 'wav', '.bwf': 'wav', '.aif': 'aiff', '.aiff': 'aiff',
         '.flac': 'flac', '.ogg': 'ogg', '.opus': 'ogg', '.mp3': 'mp3',
         '.m4a': 'mov', '.aac': 'aac', **{ext: 'mov' for ext in VIDEO}}


def _input(path):
    fmt = DEMUX.get(path.suffix.lower())
    if not fmt:
        raise ValueError('Choose a WAV, AIFF, FLAC, Ogg, MP3, AAC, M4A, MOV or MP4 file.')
    if not path.is_file():
        raise ValueError('The input file does not exist.')
    return ['-protocol_whitelist', 'file', '-f', fmt, '-i', str(path.absolute())]


def _run(tool, *args):
    if not shutil.which(tool):
        raise ValueError(f'Install FFmpeg with {tool} to use this format.')
    cmd = [tool, '-v', 'error']
    if tool == 'ffmpeg':
        cmd.extend(['-nostdin', '-n', '-xerror'])
    result = subprocess.run([*cmd, *args], capture_output=True, timeout=240)
    if result.returncode:
        error = result.stderr.decode(errors='replace').strip()
        raise ValueError(f'{tool} could not process this media. {error[:500]}')
    return result.stdout


def probe(path, stream):
    raw = _run('ffprobe', '-select_streams', stream, '-show_entries',
               'stream=channels,codec_name,avg_frame_rate,duration,width,height:format=duration',
               '-of', 'json', *_input(path))
    data = json.loads(raw)
    if not data.get('streams'):
        raise ValueError('Missing ' + ('picture' if stream.startswith('v') else 'audio') + ' track.')
    info = data['streams'][0]
    duration = float(info.get('duration') or data.get('format', {}).get('duration') or 0)
    if not 0 <= duration <= MAX_SECONDS + .05:
        raise ValueError(f'Use a clip of up to {MAX_SECONDS} seconds.')
    info['duration'] = duration
    return info


def decode(path):
    """Decode a local mono or stereo stem, preserving separate stereo channels."""
    channels = probe(path, 'a:0')['channels']
    if channels not in (1, 2):
        raise ValueError('Use a mono or stereo stem. Open a multichannel ADM as a new project.')
    raw = _run('ffmpeg', *_input(path), '-map', '0:a:0', '-ar', str(RATE),
               '-t', str(MAX_SECONDS + .1), '-f', 'f32le', 'pipe:1')
    samples = np.frombuffer(raw, dtype='<f4').reshape(-1, channels)
    if not 0 < len(samples) <= RATE * MAX_SECONDS or not np.isfinite(samples).all():
        raise ValueError(f'Expected valid audio up to {MAX_SECONDS} seconds.')
    return samples


def picture(path, destination, proxy, preview=None):
    """Keep the source for delivery and a silent, seekable H.264 monitor copy."""
    if path.suffix.lower() not in VIDEO:
        raise ValueError('Use an MP4 or MOV picture.')
    info = probe(path, 'v:0')
    seconds = info['duration']
    if not 0 < seconds <= MAX_SECONDS:
        raise ValueError('The picture must have a known duration of up to two minutes.')
    try:
        fps = float(Fraction(info['avg_frame_rate']))
    except (KeyError, ValueError, ZeroDivisionError):
        fps = 0
    if not .5 <= fps <= 240:
        raise ValueError('Missing or unsupported picture frame rate.')
    watch = preview or path
    if preview:
        other = probe(watch, 'v:0')
        if abs(other['duration'] - seconds) > 1 / fps:
            raise ValueError('The preview length must match the source video.')
    shutil.copyfile(path, destination)
    options = ['-c:v', 'copy'] if preview and other['codec_name'] == 'h264' else [
        '-vf', "scale=w='min(1280,iw)':h=-2:flags=bilinear,format=yuv420p",
        '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '19', '-g', '24']
    _run('ffmpeg', *_input(watch), '-map', '0:v:0', '-an', '-map_metadata', '-1',
         *options, '-movflags', '+faststart', str(proxy.absolute()))
    return seconds, fps


def movie(picture_path, audio, output):
    """Copy the first video stream and replace all audio with a headphone print."""
    _run('ffmpeg', *_input(picture_path), *_input(audio), '-map', '0:v:0', '-map', '1:a:0',
         '-map_metadata', '-1', '-map_chapters', '-1', '-c:v', 'copy', '-c:a', 'aac',
         '-b:a', '320k', '-movflags', '+faststart', str(output.absolute()))


def write_wave(path, samples, *, apple_order=False):
    """24-bit PCM. Public WAV uses WAVEFORMATEXTENSIBLE mask order.

    The private Apple intermediate keeps side channels before backs. Its
    explicit layout is supplied by apple.encode, independent of WAVE masks.
    """
    frames, channels = samples.shape
    if channels not in (2, 6, 12) or not frames:
        raise ValueError('Expected stereo, 5.1 or 7.1.4 samples.')
    byte_count = frames * channels * 3
    extension = channels != 2 and not apple_order
    fmt = struct.pack('<HHIIHH', 0xfffe if extension else 1, channels, RATE,
                      RATE * channels * 3, channels * 3, 24)
    if extension:
        mask = {6: 0x60f, 12: 0x2d63f}[channels]
        fmt += struct.pack('<HHI', 22, 24, mask) + bytes.fromhex('0100000000001000800000aa00389b71')
    with open(path, 'xb') as f:
        f.write(struct.pack('<4sI8sI', b'RIFF', byte_count + 20 + len(fmt), b'WAVEfmt ', len(fmt)))
        f.write(fmt)
        f.write(struct.pack('<4sI', b'data', byte_count))
        for index in range(0, frames, 32768):
            block = samples[index:index + 32768]
            if extension and channels == 12:
                block = block[:, [0, 1, 2, 3, 6, 7, 4, 5, 8, 9, 10, 11]]
            if not np.isfinite(block).all() or np.max(np.abs(block)) > 1:
                raise ValueError('PCM must be finite and within full scale.')
            pcm = np.minimum(np.rint(block * 8388608.), 8388607).astype('<i4', order='C')
            f.write(pcm.view('u1').reshape(-1, 4)[:, :3].tobytes())
        f.flush()
        os.fsync(f.fileno())
