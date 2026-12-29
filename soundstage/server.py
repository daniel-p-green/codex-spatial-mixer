"""Loopback-only editor. Requests are scoped to a fresh, random launch URL."""
from __future__ import annotations

from datetime import datetime
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import tempfile
import threading
import webbrowser

from flask import Flask, Blueprint, Response, abort, jsonify, request, send_file, send_from_directory
from werkzeug.exceptions import HTTPException
from werkzeug.serving import make_server, WSGIRequestHandler

import apple
from . import engine, media, project

WEB = Path(__file__).resolve().parent / 'web'
SLUG = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9 _-]{0,95}')


def slug(value):
    return re.sub('[^a-zA-Z0-9_-]+', '-', value).strip('-_')[:68] or 'Session'


def folder(home, key):
    if not SLUG.fullmatch(key) or (home / key).is_symlink() or not (home / key).is_dir():
        abort(404)
    return home / key


def catalog(home):
    entries = []
    for path in home.iterdir():
        if not SLUG.fullmatch(path.name) or not path.is_dir() or path.is_symlink():
            continue
        try:
            doc = project.load(path)
        except (ValueError, OSError):
            continue
        entries.append(dict(key=path.name, title=doc['title'], revision=doc['revision']))
    return sorted(entries, key=lambda p: p['title'].casefold())


def upload(item, temp):
    name = Path(item.filename or '').name
    if Path(name).suffix.lower() not in media.DEMUX or not name.isprintable():
        raise ValueError('Select a supported local audio or picture file.')
    parent = Path(temp) / secrets.token_hex(8)
    parent.mkdir()
    dest = parent / name
    item.save(dest)
    return dest


def document():
    data = request.get_json()
    if not isinstance(data, dict):
        raise ValueError('Expected a JSON object.')
    return data


def create_app(home, first, token):
    app = Flask(__name__, static_folder=None)
    app.config.update(MAX_CONTENT_LENGTH=1024 ** 3, MAX_FORM_PARTS=40, MAX_FORM_MEMORY_SIZE=2**20)
    routes = Blueprint('soundstage', __name__, url_prefix='/' + token)
    workers = threading.BoundedSemaphore(3)
    prints = threading.Lock()
    available = apple.available()

    @app.before_request
    def local_only():
        host = '127.0.0.1:' + str(request.environ['SERVER_PORT'])
        if request.host != host or request.headers.get('Origin', 'http://' + host) != 'http://' + host:
            abort(403)
        if request.method in ('POST', 'PUT') and request.headers.get('X-Soundstage') != '1':
            abort(403)
        if request.is_json and (request.content_length or 0) > project.MAX_DOCUMENT:
            abort(413)

    @app.after_request
    def protect(response):
        response.headers.update({
            'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff',
            'Referrer-Policy': 'no-referrer', 'X-Frame-Options': 'DENY',
            'Content-Security-Policy': "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                                       "img-src 'self' data:; object-src 'none'; frame-ancestors 'none'; "
                                       "form-action 'none'; base-uri 'none'",
        })
        return response

    @app.errorhandler(Exception)
    def problem(error):
        if isinstance(error, HTTPException):
            return jsonify(error=error.description), error.code
        if isinstance(error, project.Conflict):
            return jsonify(error=str(error)), 409
        if isinstance(error, (ValueError, OSError, RuntimeError, subprocess.SubprocessError)):
            return jsonify(error=str(error)[:700]), 400
        app.logger.exception('Unexpected editor error')
        return jsonify(error='The mixer encountered an error. See the terminal for details.'), 500

    @routes.get('/')
    def index():
        return send_from_directory(WEB, 'index.html')

    @routes.get('/assets/<name>')
    def assets(name):
        return send_from_directory(WEB / 'assets', name)

    @routes.get('/night-crossing.png')
    def art():
        return send_from_directory(WEB.parents[1] / 'ui' / 'public', 'night-crossing.png')

    @routes.get('/api')
    def list_sessions():
        return jsonify(projects=catalog(home), first=first, apple=available,
                       ffmpeg=bool(shutil.which('ffmpeg') and shutil.which('ffprobe')))

    @routes.post('/api/projects')
    def create():
        kind = request.form.get('kind', 'blank')
        if kind not in ('demo', 'blank', 'adm', 'picture'):
            raise ValueError('Choose blank, demo, picture or ADM.')
        title = request.form.get('title', '').strip()
        if kind == 'demo':
            title = title or 'Night Crossing'
        if not title:
            raise ValueError('Enter a project name.')
        key = slug(title)
        if os.path.lexists(home / key):
            key += '-' + secrets.token_hex(3)
        with tempfile.TemporaryDirectory() as temp:
            path = upload(request.files['file'], temp) if kind in ('adm', 'picture') else None
            doc = project.create(home / key, title=title, demo=kind == 'demo',
                                 master=path if kind == 'adm' else None,
                                 picture=path if kind == 'picture' else None,
                                 duration=float(request.form.get('duration', '16')),
                                 fps=float(request.form.get('fps', '24')))
        return jsonify(key=key, doc=doc)

    @routes.get('/api/<key>')
    def get(key):
        return jsonify(project.load(folder(home, key)))

    @routes.get('/api/<key>/revision')
    def revision(key):
        return jsonify(revision=project.load(folder(home, key))['revision'])

    @routes.put('/api/<key>')
    def save(key):
        root = folder(home, key)
        doc = project.validate(document(), root)
        return jsonify(revision=project.save(root, doc)['revision'])

    @routes.post('/api/<key>/import')
    def add(key):
        root = folder(home, key)
        doc = project.load(root)
        if request.form.get('revision') != str(doc['revision']):
            raise project.Conflict('The project changed. Reload before importing.')
        files = request.files.getlist('file')
        if not 1 <= len(files) <= 32:
            raise ValueError('Select between 1 and 32 files.')
        with tempfile.TemporaryDirectory() as temp:
            paths = [upload(item, temp) for item in files]
            result = project.import_media(root, doc, paths, at=float(request.form.get('at', '0')))
        return jsonify(result)

    @routes.get('/api/<key>/picture/<name>')
    def picture(key, name):
        root = folder(home, key)
        # Only the committed silent preview is served.
        if not re.fullmatch(r'[a-f0-9]{16}\.mp4', name):
            abort(404)
        doc = project.load(root)
        if not doc.get('video') or doc['video']['proxy'] != 'media/' + name:
            abort(404)
        return send_file(project.safe_path(root, doc['video']['proxy']), conditional=True)

    @routes.get('/api/<key>/wave/<ident>')
    def wave(key, ident):
        root = folder(home, key)
        track = project.track_by(project.load(root), ident)
        return jsonify(engine.waveform(root, track))

    @routes.post('/api/<key>/monitor')
    def monitor(key):
        root = folder(home, key)
        data = document()
        with workers:
            doc = project.blank('Monitor', data.get('duration'))
            doc['tracks'] = [data.get('track')]
            project.validate(doc, root)
            pcm = engine.monitor(root, doc['tracks'][0], doc['duration'], data.get('target'))
            return Response(pcm.astype('<f4', copy=False).tobytes(), mimetype='application/octet-stream')

    @routes.post('/api/<key>/export')
    def export(key):
        if not prints.acquire(blocking=False):
            raise project.Conflict('Another export is running. Try again after it finishes.')
        try:
            data = document()
            root = folder(home, key)
            doc = project.load(root)
            if data.get('revision') != doc['revision']:
                raise project.Conflict('The project changed. Reload it before exporting.')
            target = data.get('format')
            if target not in engine.FORMATS:
                raise ValueError('Choose an export format.')
            dest = root / 'exports'
            if dest.is_symlink():
                raise ValueError('The export folder cannot be a link.')
            stamp = datetime.now().strftime('%Y%m%d-%H%M%S') + '-' + secrets.token_hex(2)
            name = f"{slug(doc['title'])}-{target}-{stamp}{engine.extension(target)}"
            return jsonify(engine.export(root, doc, target, dest / name))
        finally:
            prints.release()

    @routes.get('/api/<key>/export/<name>')
    def download(key, name):
        dest = folder(home, key) / 'exports'
        if (not re.fullmatch(r'[a-zA-Z0-9_.-]+\.(mp4|wav)', name)
                or dest.is_symlink() or (dest / name).is_symlink()):
            abort(404)
        return send_from_directory(dest, name, as_attachment=True)

    app.register_blueprint(routes)
    return app


class QuietHandler(WSGIRequestHandler):
    def log_request(self, *args, **kwargs):
        # The random launch path should not appear in access logs.
        pass


def serve(home, selected=None, port=0, open_browser=True):
    if not (WEB / 'index.html').is_file():
        raise ValueError('Build the editor first with "cd ui && npm ci && npm run build".')
    home = home.absolute()
    home.mkdir(parents=True, exist_ok=True)
    entries = catalog(home)
    if selected:
        if selected not in [e['key'] for e in entries]:
            raise ValueError('Specify a project folder under --home. Check its name and project.json.')
    elif entries:
        selected = entries[0]['key']
    else:
        selected = 'Night-Crossing'
        project.create(home / selected, demo=True)
    token = secrets.token_urlsafe(24)
    app = create_app(home, selected, token)
    with make_server('127.0.0.1', port, app, threaded=True, request_handler=QuietHandler) as server:
        url = f'http://127.0.0.1:{server.server_port}/{token}/'
        print(f'Soundstage is running locally.\n{url}\nSessions: {home}\nPress Ctrl+C to stop.', flush=True)
        if open_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
