"""Public API checks. All test audio is generated in memory."""
import json
from pathlib import Path
import unittest

import numpy as np

from spatial import render, render_bed, render_object


def stationary(x, y, z, mode='near', size=0.):
    return dict(name='Probe', mode=mode, size=size, keys=[[0., x, y, z]])


class ListeningTests(unittest.TestCase):
    def test_side_arrival_and_elevation(self):
        pulse = np.zeros(960, np.float32)
        pulse[0] = 1

        def response(x, y, z):
            return render_object(pulse, stationary(x, y, z), 'binaural')

        left, right = response(-1, 0, 0), response(1, 0, 0)
        np.testing.assert_allclose(left, right[:, ::-1], atol=2e-6)
        peaks = np.argmax(abs(right), axis=0)
        # Rightward arrival should lead the left by about 0.5-0.85 ms.
        self.assertTrue(23 <= peaks[0]-peaks[1] <= 41)
        self.assertGreater(np.linalg.norm(right[:, 1]), 2*np.linalg.norm(right[:, 0]))
        above, ahead = response(0, 0, 1), response(0, 1, 0)
        np.testing.assert_allclose(above[:, 0], above[:, 1], atol=1e-6)
        self.assertGreater(np.linalg.norm(ahead-above), .12)

    def test_offline_matches_static_bank_across_batches(self):
        # Independent direct FIR convolution detects missing and duplicated
        # frames, off-by-one truncation and incompatible Web Audio layouts.
        root = Path(__file__).resolve().parents[1]
        info = json.loads((root/'kemar.json').read_text(encoding='utf-8'))
        bank = np.fromfile(root/'kemar.bin', '<f4').reshape(-1, 2, info['taps'])
        h = bank[info['directions'].index([30, 0])]
        source = np.random.default_rng(13).normal(0, .16, 110127).astype(np.float32)
        y = render_object(source, stationary(.5, np.sqrt(.75), 0), 'binaural')
        for i in (0, 1):
            expected = np.convolve(source, h[i])[:len(source)]
            np.testing.assert_allclose(y[:, i], expected, atol=1e-6, rtol=1e-5)

    def test_moving_tone_crosses_rear_pole_and_center_without_dropouts(self):
        time = np.arange(20*48000)/48000
        source = np.sin(2*np.pi*240*time).astype(np.float32)
        obj = dict(mode='near', size=0, keys=[
            [0,-1,0,0], [3,-1,0,0], [4,0,1,.4], [5,1,0,0], [7,0,-1,.2],
            [8,-1,0,.5], [9,0,0,1], [11,1,0,.2], [12,0,0,0], [13,-1,0,0],
            [16,1,0,1], [17,1,0,0], [20,1,0,0]])
        for target in ('binaural', 'stereo', '5.1', '7.1.4'):
            with self.subTest(target=target):
                y = render_object(source, obj, target)
                self.assertEqual(len(y), len(source))
                # A unit 240 Hz sine changes by about 0.0314/sample. Sudden
                # panning jumps and gaps should stand out against this bound.
                self.assertLess(float(np.max(abs(np.diff(y, axis=0)))), .045)
                power = np.sum(y*y, axis=1).reshape(-1, 960).mean(axis=1)
                self.assertGreater(float(power.min()), .24)
                if target in ('stereo', 'binaural'):
                    self.assertGreater(np.std(y[:48000, 0]), np.std(y[:48000, 1]))
                    self.assertLess(np.std(y[-48000:, 0]), np.std(y[-48000:, 1]))

    def test_headphone_distance_size_and_bypass(self):
        x = np.zeros(3000, np.float32)
        x[0] = 1
        dry = render_object(x, stationary(1,0,0,'off'), 'binaural')
        np.testing.assert_allclose(dry[:, 1], x, atol=1e-7)
        np.testing.assert_allclose(dry[:, 0], 0, atol=1e-7)
        near, mid, far = [render_object(x, stationary(1,0,0,mode), 'binaural')
                          for mode in ('near', 'mid', 'far')]
        tails = [np.linalg.norm(y[300:]) for y in (near, mid, far)]
        self.assertTrue(tails[0] < tails[1] < tails[2])
        wide = render_object(x, stationary(1,0,0,size=.9), 'binaural')
        self.assertGreater(np.linalg.norm(wide[:, 0]), np.linalg.norm(near[:, 0]))
        self.assertLess(np.linalg.norm(wide[:, 1]), np.linalg.norm(near[:, 1]))


class RoutingTests(unittest.TestCase):
    def test_bed_and_lfe_routing(self):
        pulses = np.eye(10, dtype=np.float32)
        full = render_bed(pulses, '7.1.4')
        np.testing.assert_array_equal(full[:8, :8], np.eye(8))
        np.testing.assert_allclose(full[8:, 8:], np.tile(np.eye(2), 2)/np.sqrt(2), atol=1e-7)
        surround = render_bed(pulses, '5.1')
        self.assertEqual(np.flatnonzero(surround[3]).tolist(), [3])
        for src, dst in ((4,4), (5,5), (6,4), (7,5)):
            self.assertEqual(np.flatnonzero(surround[src]).tolist(), [dst])
        stereo = render_bed(pulses, 'stereo')
        np.testing.assert_array_equal(stereo[:2], np.eye(2))
        np.testing.assert_allclose(stereo[2], np.sqrt(.5), atol=1e-7)
        self.assertEqual(stereo[3, 0], stereo[3, 1])

    def test_object_speaker_anchors(self):
        points = [(0,1,0), (-1,1,0), (1,0,0), (-1,-1,0), (1,-1,0),
                  (-1,1,1), (1,1,1), (-1,-1,1), (1,-1,1)]
        for target, indices in [('5.1',[2,0,5,4,5,0,1,4,5]),
                                ('7.1.4',[2,0,5,6,7,8,9,10,11])]:
            for xyz, expected in zip(points, indices):
                with self.subTest(target=target, xyz=xyz):
                    y = render_object(np.ones(31), stationary(*xyz), target)
                    self.assertEqual(np.flatnonzero(y[0]).tolist(), [expected])
                    np.testing.assert_allclose(y[:, expected], 1, atol=1e-7)
                    np.testing.assert_array_equal(y[:, 3], 0)

    def test_cache_recomposition_without_limiter(self):
        objects = [stationary(-.4,-.1,.8,'mid',.2), stationary(.6,.36,0,'far',.1)]
        src = np.random.default_rng(8).normal(0, 1, (991,12)).astype(np.float32)
        for target, channels in [('stereo',2), ('binaural',2), ('5.1',6), ('7.1.4',12)]:
            with self.subTest(target=target):
                mixed = render(src, objects, target)
                self.assertEqual(mixed.shape, (991, channels))
                self.assertEqual(mixed.dtype, np.float32)
                self.assertGreater(abs(mixed).max(), 1)
                recomposed = render_bed(src[:, :10], target)
                for i, obj in enumerate(objects):
                    recomposed += render_object(src[:, 10+i], obj, target)
                np.testing.assert_array_equal(mixed, recomposed)
                np.testing.assert_allclose(render(src*.25, objects, target), mixed*.25,
                                           rtol=2e-5, atol=1e-6)
                for n in (0, 1):
                    self.assertEqual(render(src[:n], objects, target).shape, (n, channels))

    def test_invalid_motion_and_track_count(self):
        x = np.ones(960, np.float32)
        for keys in ([], [[0,0,0]], [[0,np.nan,1,0]], [[0,0,0,-.2]],
                     [[1,.3,.1,0], [0,0,0,0]]):
            with self.assertRaises(ValueError):
                render_object(x, dict(keys=keys), 'stereo')
        with self.assertRaises(ValueError):
            render(np.ones((960,11)), [], '5.1')
        with self.assertRaises(ValueError):
            render_bed(np.zeros((960,10)), 'unsupported')


if __name__ == '__main__':
    unittest.main()
