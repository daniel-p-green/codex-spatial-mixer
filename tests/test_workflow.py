"""Behavior across the real CLI, saved media, editor API and delivered files."""
import io
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import numpy as np
from scipy.io import wavfile

import adm
from soundstage import engine, media, project, server


class Session(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.home = Path(scratch.name)
        self.root = self.home / 'Example'
        self.dest = self.home / 'print.wav'

    def command(self, *args):
        result = subprocess.run([sys.executable, Path(__file__).resolve().parents[1] / 'mix.py',
                                 *map(str, args)], capture_output=True, text=True, timeout=45)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def source(self, samples):
        master = self.home / 'in.wav'
        adm.write(master, samples, dict(title='Original', bed='Ten', objects=[
            dict(name='Flyby', size=0., mode='near', keys=[[0, -1, 1, 0]])
        ]))
        return project.create(self.root, master=master)

    def browser(self):
        app = server.create_app(self.home, 'Example', 'test-launch')
        self.client = app.test_client()

    def request(self, endpoint, **kwargs):
        kwargs.setdefault('base_url', 'http://127.0.0.1:8765')
        kwargs.setdefault('headers', {'X-Soundstage': '1'})
        return self.client.open('/test-launch/api/Example' + endpoint, **kwargs)

    def test_cli_motion_gain_and_spatial_print(self):
        # Three sample markers prove absolute placement, interpolation, attenuation
        # and routing from the saved session, without duplicating the DSP code.
        x = np.zeros((48000, 11), np.float32)
        x[[0, 12000, 24000], 10] = .5
        x[:, 2] = .2
        self.source(x)
        self.command('set', self.root, 'Flyby', '--solo', '--gain', '-6')
        self.command('move', self.root, 'Flyby', '--at', '.5', '--xyz', 1, 1, 1)
        self.command('level', self.root, 'Flyby', '--at', '0', '--db', 0)
        self.command('level', self.root, 'Flyby', '--at', '.5', '--db', -12)
        self.command('render', self.root, '--format', 'adm', '--output', self.dest)
        data, meta = adm.read(self.dest)
        self.assertEqual(len(data), 48000)
        self.assertFalse(data[:, :10].any())
        np.testing.assert_allclose(data[[0, 12000, 24000], 10],
                                   [.25059362, .12559432, .06294627], atol=2e-7)
        self.assertEqual(meta['objects'][0]['keys'][-1], [.5, 1, 1, 1])
        out = self.home / 'surround.wav'
        info = self.command('render', self.root, '--format', '7.1.4', '--output', out)
        self.assertEqual((info['channels'], info['trimDb']), (12, 0))
        _, data = wavfile.read(out)
        self.assertEqual(int(np.argmax(data[0])), 0)  # left
        self.assertEqual(int(np.argmax(data[24000])), 9)  # top front right
        self.assertEqual(self.command('inspect', self.root)['revision'], 4)

    def test_path_punch_replaces_only_the_requested_window(self):
        self.source(np.zeros((48000, 11), np.float32))
        self.command('path', self.root, 'Flyby', '--replace-all', '--key', 0, -1, 1, 0,
                     '--key', .3, 0, 0, 0, '--key', .4, .5, .4, .2, '--key', .99, 1, 1, 0)
        self.command('path', self.root, 'Flyby', '--key', .3, 0, .4, .5, '--key', .7, 0, -.3, 1)
        obj = project.track_by(project.load(self.root), 'Flyby')
        self.assertEqual(obj['keys'], [[0, -1, 1, 0], [.3, 0, .4, .5], [.7, 0, -.3, 1], [.99, 1, 1, 0]])

    def test_wav_side_rear_assignment_and_clipping_protection(self):
        samples = np.zeros((480, 11), np.float32)
        samples[0, 4] = .8  # left side precedes backs in the ADM
        samples[1, 7] = .4  # right back
        doc = self.source(samples)
        doc['master'] = 12
        result = engine.export(self.root, doc, '7.1.4', self.dest)
        self.assertLess(result['trimDb'], 0)
        self.assertEqual(result['peakDb'], -1)
        header = self.dest.read_bytes()[:68]
        self.assertEqual(struct.unpack_from('<I', header, 40)[0], 0x2D63F)
        _, x = wavfile.read(self.dest)
        self.assertEqual(x[0].argmax(), 6)
        self.assertEqual(x[1].argmax(), 5)
        self.assertAlmostEqual(x[1, 5] / x[0, 6], .5, places=6)
        before = self.dest.read_bytes()
        with self.assertRaises(ValueError):
            engine.export(self.root, doc, 'stereo', self.dest)
        self.assertEqual(self.dest.read_bytes(), before)

    def test_no_silent_loss_when_repositioning(self):
        x = np.zeros((4800, 11), np.float32)
        x[-1, 10] = .3
        self.source(x)
        result = self.command('set', self.root, 'Flyby', '--at', .25)
        self.assertAlmostEqual(result['duration'], .35)
        doc = project.load(self.root)
        engine.export(self.root, doc, 'stereo', self.dest)
        rate, mix = wavfile.read(self.dest)
        self.assertEqual((len(mix), rate), (16800, 48000))
        self.assertGreater(mix[-1, 0], 0)
        self.assertFalse(mix[:-1].any())
        doc['duration'] = .3
        with self.assertRaises(ValueError):
            project.save(self.root, doc)
        self.assertEqual(project.load(self.root)['duration'], .35)

    def test_editor_live_monitor_print_and_stale_revision(self):
        x = np.zeros((9600, 11), np.float32)
        x[500, 10] = .5
        doc = self.source(x)
        self.browser()
        self.assertEqual(self.request('').status_code, 200)
        track = doc['tracks'][1]
        preview = self.request('/monitor', method='POST',
                               json=dict(track=track, target='binaural', duration=.2))
        self.assertEqual(preview.status_code, 200)
        ears = np.frombuffer(preview.data, '<f4').reshape(-1, 2)
        self.assertGreater(np.linalg.norm(ears[:, 0]), np.linalg.norm(ears[:, 1]))
        update = self.request('', method='PUT', json=dict(doc, master=-6))
        self.assertEqual(update.get_json()['revision'], 1)
        self.assertEqual(self.request('', method='PUT', json=doc).status_code, 409)
        self.assertEqual(self.request('/export', method='POST',
                                     json=dict(revision=0, format='binaural')).status_code, 409)
        receipt = self.request('/export', method='POST',
                               json=dict(revision=1, format='binaural')).get_json()
        with self.request('/export/' + receipt['file']) as download:
            self.assertEqual(download.status_code, 200)
            rate, result = wavfile.read(io.BytesIO(download.data))
        self.assertEqual(rate, 48000)
        np.testing.assert_allclose(result / 2**31, ears * 10**(-6 / 20), atol=2e-7)

    def test_local_origin_and_media_boundaries(self):
        doc = project.create(self.root)
        self.browser()
        self.assertEqual(self.request('', base_url='http://example.invalid:8765').status_code, 403)
        self.assertEqual(self.request('', headers={'Origin': 'https://example.invalid'}).status_code, 403)
        self.assertEqual(self.request('', method='PUT', headers={}, json=doc).status_code, 403)
        self.assertEqual(self.request('/export/project.json').status_code, 404)
        with self.assertRaises(ValueError):
            project.safe_path(self.root, '../secret.wav')
        if sys.platform != 'win32':
            linked = self.root / 'media' / 'linked.wav'
            linked.symlink_to(self.root / 'project.json')
            with self.assertRaises(ValueError):
                project.safe_path(self.root, 'media/linked.wav')

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'Needs FFmpeg')
    def test_import_commits_media_only_after_whole_batch_succeeds(self):
        doc = project.create(self.root, duration=.1)
        stem = self.home / 'two.wav'
        wavfile.write(stem, 24000, np.tile(np.array([.1, .2], np.float32), (4800, 1)))
        self.browser()
        response = self.request('/import', method='POST', data={
            'revision': '0', 'file': [(io.BytesIO(stem.read_bytes()), 'two.wav'),
                                     (io.BytesIO(b'broken'), 'bad.wav')]})
        self.assertEqual(response.status_code, 400)
        self.assertFalse(list((self.root / 'media').iterdir()))
        self.assertEqual(project.load(self.root), doc)
        added = project.import_media(self.root, doc, [stem])
        self.assertEqual([t['name'] for t in added['tracks']], ['two L', 'two R'])
        self.assertEqual([t['keys'][0][1] for t in added['tracks']], [-1, 1])
        self.assertEqual(added['tracks'][0]['frames'], 9600)
        with self.assertRaises(project.Conflict):
            project.import_media(self.root, doc, [stem])
        self.assertEqual(len(list((self.root / 'media').iterdir())), 2)

    def test_demo_and_editor_support_non_ascii_titles(self):
        doc = project.create(self.root, demo=True, title='Traversée de nuit')
        self.assertEqual(project.load(self.root)['title'], 'Traversée de nuit')
        self.assertEqual(len(doc['tracks']), 6)
        report = engine.export(self.root, doc, 'binaural', self.dest)
        self.assertEqual(report['frames'], 768000)
        self.assertEqual(report['trimDb'], 0)
        self.assertTrue(-25 < report['peakDb'] < 0)
        self.assertTrue((server.WEB / 'index.html').is_file())
