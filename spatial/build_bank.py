"""Regenerate the 48 kHz SADIE II D2 bank from the official v2-2 archive.

This maintainer tool needs the HDF5 h5dump utility. The renderer uses only
the generated data, NumPy and SciPy. See NOTICE.md for attribution and terms.
"""
import hashlib
import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
SHA256 = '2561af2c09688c95f3909303cd2ac51cb8c15abb574903f17f635e1376cbce94'
SOFA = 'D2_HRIR_SOFA/D2_48K_24bit_256tap_FIR_SOFA.sofa'
RATE, TAPS, DELAY = 48000, 256, 48


def read_sofa(archive):
    if hashlib.sha256(archive.read_bytes()).hexdigest() != SHA256:
        raise ValueError('Expected the original SADIE II v2-2 D2_HRIR_SOFA.zip')
    with tempfile.TemporaryDirectory(dir=HERE) as tmp:
        path = Path(tmp) / 'D2.sofa'
        with zipfile.ZipFile(archive) as z:
            path.write_bytes(z.read(SOFA))

        def dataset(name):
            output = Path(tmp) / 'data.bin'
            subprocess.run(['h5dump', '-d', name, '-b', 'LE', '-o', str(output),
                            str(path)], check=True, stdout=subprocess.DEVNULL)
            return np.fromfile(output, '<f8')

        if dataset('Data.SamplingRate').item() != RATE or np.any(dataset('Data.Delay')):
            raise ValueError('Unexpected SOFA timing')
        return dataset('SourcePosition').reshape(-1, 3), dataset('Data.IR').reshape(-1, 2, TAPS)


def low_frequency_delay(spectrum, omega):
    """Relative arrival time in samples from the interaural phase slope."""
    phase = -np.unwrap(np.angle(spectrum[:, 0] * spectrum[:, 1].conj()), axis=-1)
    band = (omega >= 2*np.pi*300/RATE) & (omega <= 2*np.pi*1300/RATE)
    return (phase[:, band] * omega[band]).sum(axis=1) / np.sum(omega[band]**2)


def derive(positions, ir):
    # D2 has densely measured horizontal arcs. Average mirrored pairs in
    # energy, preserving spectral notches without phase cancellation.
    lookup = {(round(a, 1), round(e, 1)): i for i, (a, e, _) in enumerate(positions)}
    elevations = sorted({e for _, e in lookup if e >= 0})
    directions = [(a, float(e)) for e in elevations for a in
                  (range(0, 181, 5) if e < 90 else (0,))]
    # Original SOFA azimuth increases leftward. Public bank is rightward.
    right = ir[[lookup[(-a % 360, e)] for a, e in directions]]
    left = ir[[lookup[(a, e)] for a, e in directions], ::-1]
    fft_size = 2048
    freq = np.fft.rfftfreq(fft_size, 1/RATE)
    omega = 2*np.pi*freq/RATE
    r, l = (np.fft.rfft(x, fft_size) for x in (right, left))
    mag = np.sqrt(.5 * (np.abs(r)**2 + np.abs(l)**2))
    # Center very low bass and roll off near Nyquist before fractional delay.
    head_shadow = .5 - .5*np.cos(np.pi*np.clip((freq-70)/250, 0, 1))
    mag = .69 + (mag - .69) * head_shadow
    mag *= .505 + .495*np.cos(np.pi*np.clip((freq-20000)/3850, 0, 1))

    # Reconstruct minimum-phase spectral coloration. Restore the measured
    # interaural timing after accounting for the filter's own group delay.
    cep = np.fft.irfft(np.log(np.maximum(mag, 1e-6)), fft_size)
    cep[..., 1:fft_size//2] *= 2
    cep[..., fft_size//2+1:] = 0
    minimum = np.exp(np.fft.rfft(cep))
    time = .5*(low_frequency_delay(r, omega) + low_frequency_delay(l, omega))
    residual = time - low_frequency_delay(minimum, omega)
    delays = DELAY + residual[:, None]*np.array([.5, -.5])
    hrir = np.fft.irfft(minimum * np.exp(-1j*delays[..., None]*omega))[..., :TAPS]
    hrir[..., -36:] *= np.cos(np.linspace(0, np.pi/2, 36))**2
    hrir[..., :8] *= np.sin(np.linspace(0, np.pi/2, 8))**2
    manifest = {
        'sampleRate': RATE, 'taps': TAPS, 'centerDelaySamples': DELAY,
        'encoding': 'little-endian float32 [direction][left,right][sample]',
        'coordinates': 'degrees, [azimuth right from front, elevation up]; swap ears for left',
        'source': 'SADIE II D2 KEMAR, AudioLab, University of York, v2-2',
        'sourceURL': 'https://doi.org/10.5281/zenodo.12092466',
        'copyright': 'Copyright 2018, University of York',
        'license': 'Apache-2.0, see LICENSE-SADIE.txt and NOTICE.md',
        'modifications': 'Selected, mirrored, bass- and treble-conditioned, minimum-phase filters with measured interaural delay restored.',
        'directions': directions,
        'delayDifferences': residual.round(6).tolist(),
    }
    return manifest, hrir.astype('<f4')


if __name__ == '__main__':
    metadata, data = derive(*read_sofa(Path(sys.argv[1])))
    data.tofile(HERE / 'kemar.bin')
    (HERE / 'kemar.json').write_text(json.dumps(metadata, separators=(',', ':'))+'\n', encoding='utf-8')
    print(f'{len(data)} directions, {data.nbytes} bytes, {RATE} Hz')
