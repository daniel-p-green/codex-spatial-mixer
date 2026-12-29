"""Native codec integration tests. Only local, generated media is used."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import wave
import xml.etree.ElementTree as ET

import numpy as np

import apple


def markers(path):
    """Twelve consecutive sine bursts, each on its own output, including LFE."""
    t = np.arange(8000) / 48000
    pcm = np.zeros((12, 8000, 12), dtype="<i4")
    for ch in range(12):
        freq = 60 if ch == 3 else 720
        pcm[ch, :, ch] = 1_000_000 * np.hanning(t.size) * np.sin(2 * np.pi * freq * t)
    with wave.open(str(path), "wb") as out:
        out.setparams((12, 3, 48000, 0, "NONE", ""))
        out.writeframes(pcm.view("u1").reshape((-1, 4))[:, :3].tobytes())


@unittest.skipUnless(apple.available(), "Requires the macOS APAC codec")
class AppleExport(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "Channel markers.wav"
        markers(self.source)

    def test_speaker_order_and_no_overwrite(self):
        audio = self.root / "Spatial.mp4"
        apple.encode(self.source, audio)
        with self.assertRaises(ValueError):
            apple.encode(self.source, audio)
        decoded = self.root / "decoded.caf"
        subprocess.run(["afconvert", audio, decoded, "-d", "LEF32", "-l", "0xC0000C"], check=True)
        info = ET.fromstring(subprocess.check_output(["afinfo", "-x", decoded]))
        offset = int(info.findtext(".//{*}data_offset"))
        pcm = np.fromfile(decoded, "<f4", offset=offset).reshape((12, 8000, 12))
        rms = np.sqrt(np.mean(pcm ** 2, axis=1))
        np.testing.assert_array_equal(rms.argmax(axis=1), np.arange(12))
        self.assertTrue((rms.diagonal() > 0.001).all())

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "Requires FFmpeg")
    def test_passthrough_and_apple_decode(self):
        video = self.root / "fixture.mov"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                        "testsrc2=s=128x72:r=24:d=2", "-c:v", "libx264", video], check=True)
        movie = self.root / "spatial-video.mp4"
        apple.encode(self.source, movie, video)
        def picture(path):
            result = subprocess.check_output([
                "ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                "packet=pts_time,data_hash", "-show_data_hash", "sha256", "-of", "json", path,
            ])
            return json.loads(result)["packets"]
        before, after = picture(video), picture(movie)
        self.assertEqual(len(before), 48)
        self.assertEqual(before, after)
        binaural = self.root / "ears.wav"
        subprocess.run(["afconvert", movie, binaural, "-d", "LEI16", "-l", "Binaural"], check=True)
        with wave.open(str(binaural), "rb") as f:
            self.assertEqual((f.getnchannels(), f.getframerate(), f.getnframes()), (2, 48000, 96000))
            peaks = np.max(np.abs(np.frombuffer(f.readframes(96000), "<i2").reshape(-1, 2)), axis=0)
            self.assertTrue((peaks > 32).all())
