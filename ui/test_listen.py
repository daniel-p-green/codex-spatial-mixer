"""Optional browser checks against the shipped editor. See README for setup."""
from pathlib import Path
import re
import secrets
import shutil
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread
import unittest

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from soundstage import project, server


class Listening(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        home = Path(scratch.name)
        self.root = home / 'Train'
        project.create(self.root, demo=True)
        token = secrets.token_urlsafe(24)
        http = make_server('127.0.0.1', 0, server.create_app(home, 'Train', token),
                           threaded=True, request_handler=server.QuietHandler)
        self.addCleanup(http.server_close)
        thread = Thread(target=http.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(http.shutdown)
        driver = sync_playwright().start()
        self.addCleanup(driver.stop)
        browser = driver.chromium.launch()
        self.addCleanup(browser.close)
        self.page = browser.new_page()
        self.url = f'http://127.0.0.1:{http.server_port}/{token}/'

    def button(self, name):
        return self.page.get_by_role('button', name=name, exact=True)

    def test_follow_during_playback_without_restarting_or_editing(self):
        page = self.page
        before = project.load(self.root)
        page.goto(self.url)
        self.button('Top').click()
        self.button('Play').click()
        head = page.get_by_role('slider', name='Playhead')
        expect(head).to_have_attribute('aria-valuenow', re.compile(r'^(?:[7-9]|1[0-5])\b'))
        requests = []
        page.on('request', lambda r: requests.append(r.method) if r.method != 'GET' else None)
        self.button('Listen').click()
        expect(self.button('Pause')).to_be_visible()
        self.button('Follow Rain').press('Enter')
        expect(self.button('Rain')).to_have_attribute('aria-pressed', 'true')
        self.assertGreater(float(head.get_attribute('aria-valuenow')), 6.5)
        page.keyboard.press('Escape')
        expect(self.button('Top')).to_have_attribute('aria-pressed', 'true')
        self.button('Pause').click()
        self.assertGreater(float(head.get_attribute('aria-valuenow')), 6.5)
        page.set_viewport_size({'width': 390, 'height': 844})
        page.keyboard.press('l')
        self.button('Return to start').click()
        expect(head).to_have_attribute('aria-valuenow', '0')
        self.button('Express').click()
        expect(self.button('Follow Express')).to_have_attribute('aria-pressed', 'true')
        expect(page.get_by_text('Front left', exact=True)).to_be_visible()
        page.keyboard.press('End')
        expect(page.get_by_text('Rear right', exact=True)).to_be_visible()
        self.assertEqual(requests, [], 'Following a sound should neither save nor re-render the mix')
        self.assertEqual(project.load(self.root), before)

    def test_returning_mid_drag_does_not_leave_the_mixer_editing(self):
        page = self.page
        page.goto(self.url)
        self.button('Top').click()
        pin = self.button('Select Express in space').locator('circle').last.bounding_box()
        x, y = pin['x'] + pin['width'] / 2, pin['y'] + pin['height'] / 2
        page.mouse.move(x, y)
        page.mouse.down()
        page.keyboard.press('l')
        expect(self.button('Mixer')).to_be_visible()
        page.mouse.up()
        page.keyboard.press('Escape')
        expect(self.button('Top')).to_be_visible()
        page.mouse.move(x + 60, y + 40)
        expect(self.button('Undo')).to_be_disabled()
        # The next intentional drag should still place a key.
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + 60, y + 40)
        page.mouse.up()
        expect(self.button('Undo')).to_be_enabled()

    def test_overlapping_objects_can_be_followed_at_front_center(self):
        doc = project.load(self.root)
        for track in doc['tracks']:
            if track['kind'] == 'object':
                track['keys'] = [[0, 0, 1, 0]]
        project.save(self.root, doc)
        self.page.goto(self.url)
        self.button('Listen').click()
        self.button('Follow Air brakes').press('Enter')
        expect(self.button('Air brakes')).to_have_attribute('aria-pressed', 'true')
        self.button('Follow Air brakes').press('Enter')
        expect(self.button('Footsteps')).to_have_attribute('aria-pressed', 'true')
        self.button('Rain').click()
        expect(self.button('Follow Rain')).to_have_attribute('aria-pressed', 'true')

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'Needs FFmpeg with libx264')
    def test_escape_closes_picture_before_leaving_listen(self):
        clip = self.root.parent / 'color.mp4'
        subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=s=160x90:r=24:d=16',
                        '-c:v', 'libx264', str(clip)], check=True)
        project.import_media(self.root, project.load(self.root), [clip])
        self.page.goto(self.url)
        self.button('Listen').click()
        self.button('Expand preview').click()
        expect(self.button('Close preview')).to_be_visible()
        self.page.keyboard.press('Escape')
        expect(self.button('Expand preview')).to_be_visible()
        expect(self.button('Mixer')).to_be_visible()
        self.page.keyboard.press('Escape')
        expect(self.button('Listen')).to_be_visible()
