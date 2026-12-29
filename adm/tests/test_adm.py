"""File-level interchange checks built from generated samples only."""

import shutil
import struct
import subprocess
import tempfile
import unittest
import wave
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np

from .. import read, write


def metadata(n=1):
    return {
        "title": 'Motion & depth "A" — Ω',
        "bed": "Room <1>",
        "fps": 24.0,
        "objects": [
            {
                "name": f"Emitter {i + 1}",
                "size": i / 32,
                "mode": ("near", "mid", "far", "off")[i % 4],
                "keys": [[0, 0.2, 0.5, 0.6]],
            }
            for i in range(n)
        ],
    }


def riff(path):
    """Walk the physical file independently, including padding on odd chunks."""
    raw = path.read_bytes()
    assert struct.unpack_from("<4sI4s", raw) == (b"RIFF", len(raw) - 8, b"WAVE")
    chunks = {}
    pos = 12
    while pos < len(raw):
        tag, n = struct.unpack_from("<4sI", raw, pos)
        chunks[tag] = raw[pos + 8 : pos + 8 + n]
        pos += 8 + n + (n & 1)
    assert pos == len(raw)
    return chunks


def repack(path, chunks):
    payload = b"".join(struct.pack("<4sI", k, len(v)) + v + bytes(len(v) & 1) for k, v in chunks.items())
    path.write_bytes(struct.pack("<4sI4s", b"RIFF", len(payload) + 4, b"WAVE") + payload)


class Interchange(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / "motion.wav"

    def test_pcm_codes_timecode_and_automation(self):
        # An odd audio byte count exercises RIFF padding. Use known signed PCM
        # codes so an inverse pair of writer/reader bugs cannot hide here.
        x = np.zeros((48001, 11), np.float32)
        x[0, :5] = [-1, -(2**-23), 0, 2**-23, 1]
        x[-1, -1] = -0.375
        meta = metadata()
        meta["start"] = 3599.75
        meta["objects"][0].update(
            size=0.25,
            diffuse=True,
            keys=[[0, -1, 0.3, 0.27], [0.5, 1, 0.8, 0.83], [0.73125, -0.5, 0.1, 0.5]],
        )
        write(self.file, x, meta)
        with wave.open(str(self.file), "rb") as w:
            self.assertEqual(
                (w.getframerate(), w.getsampwidth(), w.getnchannels(), w.getnframes()),
                (48000, 3, 11, 48001),
            )
            self.assertEqual(w.readframes(1)[:15], bytes.fromhex("000080 ffffff 000000 010000 ffff7f"))
        chunks = riff(self.file)
        self.assertEqual(struct.unpack_from("<Q", chunks[b"bext"], 338)[0], 3599.75 * 48000)
        root = ET.fromstring(chunks[b"axml"])
        prog = root.find(".//{*}audioProgramme")
        self.assertEqual(prog.get("end"), "01:00:00.75002")
        self.assertEqual(root.findall(".//{*}audioObject")[-1].get("audioObjectID"), "AO_100B")
        self.assertEqual(
            [e.text for e in root.findall(".//{*}speakerLabel")],
            [
                "RC_L",
                "RC_R",
                "RC_C",
                "RC_LFE",
                "RC_Lss",
                "RC_Rss",
                "RC_Lrs",
                "RC_Rrs",
                "RC_Lts",
                "RC_Rts",
            ],
        )
        y, loaded = read(self.file)
        self.assertEqual(y.dtype, np.float32)
        x[0, 4] = 1 - 2**-23
        np.testing.assert_array_equal(x, y)
        for field in ("title", "bed", "fps", "start"):
            self.assertEqual(loaded[field], meta[field])
        obj = loaded["objects"][0]
        self.assertTrue(obj["diffuse"])
        self.assertEqual(obj["size"], 0.25)
        keys = np.array(obj["keys"])
        self.assertLessEqual(np.diff(keys[:, 0]).max(), 0.010001)
        np.testing.assert_allclose(keys[25], [0.25, 0, 0.55, 0.55], atol=1e-7)
        np.testing.assert_allclose(keys[-1], [0.73125, -0.5, 0.1, 0.5])

    def test_motion_across_minute_and_nonzero_start(self):
        # Sparse source avoids allocating another copy of the whole programme.
        n = 60 * 48000 + 24000
        x = np.broadcast_to(np.float32(0), (n, 11))
        m = metadata()
        m.update(fps=30000 / 1001, drop_frame=True, start=3600.0)
        m["objects"][0]["keys"] = [[59.9, 0, 1, 0], [60.1, 1, 0, 1]]
        write(self.file, x, m)
        y, obj = read(self.file)
        self.assertEqual(y.shape, (n, 11))
        self.assertTrue(obj["drop_frame"])
        self.assertEqual(obj["fps"], 30000 / 1001)
        self.assertIn([60.0, 0.5, 0.5, 0.5], obj["objects"][0]["keys"])

    def test_bed_only_and_full_headphone_map(self):
        for n, fps in [(0, 23.976), (32, 25.0), (4, 30.0)]:
            with self.subTest(count=n):
                m = metadata(n)
                m["fps"] = fps
                m["bed_modes"] = ["near", "far", "mid", "off"] + ["mid"] * 6
                x = np.eye(10 + n, dtype=np.float32) * 0.5
                write(self.file, x, m, overwrite=True)
                y, loaded = read(self.file)
                np.testing.assert_array_equal(x, y)
                self.assertEqual(loaded["objects"], m["objects"])
                self.assertEqual(loaded["bed_modes"], m["bed_modes"])
                self.assertAlmostEqual(loaded["fps"], fps, places=4)
                md = riff(self.file)[b"dbmd"]
                offset = 4
                while md[offset]:
                    tag, sz = struct.unpack_from("<BH", md, offset)
                    self.assertEqual(sum(md[offset + 1 : offset + 4 + sz]) % 256, 0)
                    if tag == 10:
                        self.assertEqual(struct.unpack_from("<H", md, offset + 7)[0], 10 + n)
                        if n:
                            self.assertEqual(
                                md[offset + 3 + sz - n : offset + 7 + sz - n],
                                bytes([0x41, 0x43, 0x42, 0x40]),
                            )
                    offset += 4 + sz

    def test_sparse_jump_and_negative_import_height(self):
        # Two events separated by a long hold followed by a 250-sample jump.
        m = metadata()
        m["objects"][0]["keys"] = [[0, -1, 0, 0], [0.5, -1, 0, 0]]
        write(self.file, np.zeros((48000, 11)), m)
        chunks = riff(self.file)
        root = ET.fromstring(chunks[b"axml"])
        block = root.findall(".//{*}audioBlockFormat")[-1]
        block.find('{*}position[@coordinate="X"]').text = "1"
        block.find('{*}position[@coordinate="Z"]').text = "-0.4"
        chunks[b"axml"] = ET.tostring(root)
        repack(self.file, chunks)
        pcm, loaded = read(self.file)
        keys = loaded["objects"][0]["keys"]
        self.assertEqual(keys, [[0, -1, 0, 0], [0.5, -1, 0, 0], [24250 / 48000, 1, 0, -0.4]])
        with self.assertRaises(ValueError):
            write(self.file, pcm, loaded, overwrite=True)
        keys[-1][-1] = 0
        write(self.file, pcm, loaded, overwrite=True)
        self.assertEqual(read(self.file)[1], loaded)

    def test_shuffled_transport_and_omitted_zero_height(self):
        x = np.eye(11, dtype=np.float32) * 0.5
        m = metadata()
        m["objects"][0]["keys"] = [[0, -1, 1, 0]]
        write(self.file, x, m)
        chunks = riff(self.file)
        # Data track 1 is now the object. CHNA and modes follow it. XML order
        # stays unchanged. A reader that assumes bed-first data would misroute.
        perm = [10, *range(10)]
        data = np.frombuffer(chunks[b"data"], dtype="u1").reshape(11, 11, 3)
        chunks[b"data"] = data[:, perm].tobytes()
        c = chunks[b"chna"]
        chunks[b"chna"] = c[:4] + b"".join(
            struct.pack("<H", i + 1) + c[6 + j * 40 : 44 + j * 40] for i, j in enumerate(perm)
        )
        md = bytearray(chunks[b"dbmd"])
        offset = 4
        while md[offset]:
            tag, sz = struct.unpack_from("<BH", md, offset)
            if tag == 10:
                i = offset + 3 + sz - 11
                md[i : i + 11] = bytes(md[i + j] for j in perm)
            offset += sz + 4
        chunks[b"dbmd"] = md
        chunks[b"axml"] = chunks[b"axml"].replace(b'<position coordinate="Z">0</position>', b"")
        repack(self.file, chunks)
        pcm, loaded = read(self.file)
        np.testing.assert_array_equal(pcm, x)
        self.assertEqual(loaded["objects"], m["objects"])

    def test_extended_containers_and_corrupt_length(self):
        x = np.eye(10, dtype=np.float32) * 0.25
        write(self.file, x, metadata(0))
        chunks = riff(self.file)
        del chunks[b"JUNK"]
        # Extensible PCM with a valid-bits field and canonical PCM subtype.
        chunks[b"fmt "] = (
            b"\xfe\xff"
            + chunks[b"fmt "][2:]
            + struct.pack("<HHI", 22, 24, 0)
            + bytes.fromhex("0100000000001000800000aa00389b71")
        )
        repack(self.file, chunks)
        body = self.file.read_bytes()[12:].replace(
            b"data" + struct.pack("<I", x.size * 3), b"data" + bytes([255]) * 4, 1
        )
        for tag in (b"BW64", b"RF64"):
            buf = bytearray(
                struct.pack(
                    "<4sI4s4sIQQQI",
                    tag,
                    0xFFFFFFFF,
                    b"WAVE",
                    b"ds64",
                    28,
                    40 + len(body),
                    x.size * 3,
                    len(x),
                    0,
                )
                + body
            )
            self.file.write_bytes(buf)
            pcm, loaded = read(self.file)
            np.testing.assert_array_equal(pcm, x)
            self.assertEqual(loaded["objects"], [])
            struct.pack_into("<Q", buf, 36, len(x) + 1)
            self.file.write_bytes(buf)
            with self.assertRaises(ValueError):
                read(self.file)

    def test_invalid_sources_do_not_publish_or_destroy(self):
        m = metadata()
        x = np.zeros((512, 11), np.float32)
        for bad in [x[:0], x[:, :10], np.full_like(x, np.nan), np.full_like(x, 1.0001)]:
            with self.assertRaises(ValueError):
                write(self.file, bad, m)
            self.assertFalse(self.file.exists())
        self.file.write_bytes(b"prior")
        with self.assertRaises(FileExistsError):
            write(self.file, x, m)
        for bad in [
            {"size": 1.1},
            {"mode": "unknown"},
            {"keys": []},
            {"keys": [[0, 1, 0.5, 0.3], [0, 0, 0, 0]]},
            {"keys": [[1, 0, 0, 0]]},
            {"keys": [[0, -1.1, 1, 0]]},
            {"keys": [[0, 0, 1, np.inf]]},
        ]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                item = dict(m["objects"][0], **bad)
                write(self.file, x, dict(m, objects=[item]), overwrite=True)
        self.assertEqual(self.file.read_bytes(), b"prior")
        self.assertEqual(list(self.file.parent.iterdir()), [self.file])

    def test_reject_damaged_or_unsupported_files(self):
        write(self.file, np.zeros((480, 11)), metadata())
        chunks = riff(self.file)
        self.file.write_bytes(self.file.read_bytes()[:-1])
        with self.assertRaises(ValueError):
            read(self.file)
        for tag, bad in [
            (b"data", chunks[b"data"][:-33]),
            (b"bext", chunks[b"bext"][:338] + struct.pack("<Q", 43) + chunks[b"bext"][346:]),
            (b"chna", chunks[b"chna"][:-1]),
            (b"dbmd", chunks[b"dbmd"][:8] + b"\x93" + chunks[b"dbmd"][9:]),
            (b"axml", chunks[b"axml"].replace(b'rtime="00:00:00.00000"', b'rtime="00:00:00.00200"')),
            (b"axml", chunks[b"axml"].replace(b"ATU_0000000B", b"ATU_00000001")),
            (b"axml", b'<!DOCTYPE x [<!ENTITY e "a">]><x>&e;</x>'),
        ]:
            with self.subTest(tag=tag):
                self.assertNotEqual(bad, chunks[tag])
                repack(self.file, {**chunks, tag: bad})
                with self.assertRaises(ValueError):
                    read(self.file)

    @unittest.skipUnless(shutil.which("afinfo"), "Requires macOS Core Audio")
    def test_native_object_recognition(self):
        write(self.file, np.zeros((48000, 12)), metadata(2))
        info = subprocess.check_output(["afinfo", str(self.file)], text=True)
        self.assertIn("Obj Obj", info)
        self.assertIn("48000 Hz", info)


if __name__ == "__main__":
    unittest.main()
