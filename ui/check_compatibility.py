"""Exercise the installed launcher from the repository root with synthetic media."""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import numpy as np
from playwright.sync_api import expect, sync_playwright
from scipy.io import wavfile

from ui import test_listen


class InstalledMixer(unittest.TestCase):
    def test_import_move_listen_and_reopen(self):
        with TemporaryDirectory() as folder:
            home = Path(folder)
            source = home / 'Passing sound.wav'
            rng = np.random.default_rng(42)
            wavfile.write(source, 44100, rng.normal(0, .05, 44100 * 5).astype('float32'))
            session = home / 'Flyby'
            ears, master = home / 'ears.wav', home / 'scene.wav'

            def mix(*args):
                subprocess.run([sys.executable, 'mix.py', *args], check=True, timeout=90)

            mix('new', session, '--duration', '5')
            mix('add', session, source, '--name', 'Pass', '--xyz', '-1', '0', '0')
            mix('move', session, 'Pass', '--at', '2.5', '--xyz', '0', '0', '1')
            mix('move', session, 'Pass', '--at', '4', '--xyz', '1', '0', '0')
            mix('render', session, '--format', 'binaural', '--output', ears)
            rate, audio = wavfile.read(ears)
            self.assertEqual((rate, audio.shape), (48000, (240000, 2)))
            # Independent of filter implementation, the near ear should receive
            # at least twice the power of the far ear at each side of the pass.
            power = audio.astype(float) ** 2
            for window, near in [(power[:24000], 0), (power[-24000:], 1)]:
                self.assertGreater(window[:, near].mean(), 2 * window[:, 1 - near].mean())
            mix('render', session, '--format', 'adm', '--output', master)
            mix('import-adm', home / 'Reopened', master)
            self.listen(home)

    def listen(self, home):
        proc = subprocess.Popen([sys.executable, 'start.py', '--home', home,
                                 '--project', 'Reopened', '--no-browser'],
                                stdout=subprocess.PIPE, text=True)
        try:
            url = next((s.strip() for s in proc.stdout if s.startswith('http://127.0.0.1:')), None)
            self.assertIsNotNone(url, 'Launcher exited before starting the editor')
            with sync_playwright() as driver:
                browser = driver.chromium.launch()
                page = browser.new_page()
                try:
                    page.goto(url)
                    page.get_by_role('button', name='Listen', exact=True).click()
                    page.get_by_role('button', name='Follow Pass', exact=True).press('Enter')
                    focus = page.locator('.listening-focus span')
                    expect(focus).to_have_text('Left')
                    page.get_by_role('button', name='Play', exact=True).click()
                    expect(focus).to_have_text('Right', timeout=15000)
                    expect(page.locator('.clock strong')).to_have_text('00:05.00')
                except Exception:
                    capture(page, 'reopened')
                    raise
                finally:
                    browser.close()
        finally:
            proc.terminate()
            proc.wait(timeout=10)
            proc.stdout.close()


def capture(page, name):
    try:
        page.screenshot(path=f'browser-failures/{name}.png', timeout=5000)
    except Exception as error:
        print('Screenshot unavailable', error, file=sys.stderr)


class BrowserResult(unittest.TextTestResult):
    def addError(self, test, err):
        if hasattr(test, 'page'):
            capture(test.page, test._testMethodName)
        super().addError(test, err)

    def addFailure(self, test, err):
        if hasattr(test, 'page'):
            capture(test.page, test._testMethodName)
        super().addFailure(test, err)


if __name__ == '__main__':
    suite = unittest.defaultTestLoader.loadTestsFromModule(test_listen)
    suite.addTests(unittest.defaultTestLoader.loadTestsFromTestCase(InstalledMixer))
    result = unittest.TextTestRunner(verbosity=2, resultclass=BrowserResult).run(suite)
    sys.exit(not result.wasSuccessful() or bool(result.skipped))
