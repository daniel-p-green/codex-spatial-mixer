#!/usr/bin/env python3
"""Soundstage. One local session shared by the command line and the editor."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

from soundstage import engine, media, project


def parser():
    top = argparse.ArgumentParser(description=__doc__)
    commands = top.add_subparsers(dest='command', required=True)

    def command(name, help_text, *, track=False):
        p = commands.add_parser(name, help=help_text)
        p.add_argument('directory', type=Path, help='Session directory containing project.json')
        if track:
            p.add_argument('track', help='Exact name or unique track ID')
        return p

    def video(p):
        p.add_argument('--picture', type=Path, help='MP4 or MOV source. Existing audio is ignored.')
        p.add_argument('--proxy', type=Path, help='Optional SDR monitor picture of identical length')

    new = command('new', 'Create an empty project')
    new.add_argument('--title')
    new.add_argument('--duration', type=float, default=16., help='Seconds, up to 120')
    new.add_argument('--fps', type=float, default=24.)
    video(new)
    command('demo', 'Create the Night Crossing sound design demo')
    master = command('import-adm', 'Open a 7.1.2-plus-objects ADM BWF as a new project')
    master.add_argument('source', type=Path)
    master.add_argument('--title')
    video(master)
    show = command('inspect', 'List track IDs, levels and motion')
    show.add_argument('--full', action='store_true', help='Include all keys and media references')
    add = command('add', 'Import a mono object or a stereo L and R pair')
    add.add_argument('source', type=Path)
    add.add_argument('--name')
    add.add_argument('--at', type=float, default=0., help='Clip start in seconds')
    add.add_argument('--gain', type=float, default=0.)
    add.add_argument('--xyz', type=float, nargs=3, help='Override default position', metavar=('X', 'Y', 'Z'))
    pic = command('picture', 'Attach or change the picture')
    pic.add_argument('source', type=Path)
    pic.add_argument('--proxy', type=Path)
    set_track = command('set', 'Change track properties', track=True)
    for key in ('gain', 'at', 'size'):
        set_track.add_argument('--' + key, type=float)
    set_track.add_argument('--mode', choices=project.MODES)
    set_track.add_argument('--name')
    for flag in ('mute', 'solo'):
        set_track.add_argument('--' + flag, action=argparse.BooleanOptionalAction)
    trim = command('master', 'Set the master trim in dB')
    trim.add_argument('--gain', type=float, required=True)
    move = command('move', 'Set a position key in absolute session time', track=True)
    move.add_argument('--at', type=float, required=True, help='Time in seconds')
    move.add_argument('--xyz', type=float, nargs=3, required=True, metavar=('X', 'Y', 'Z'),
                      help='X right and Y front from -1 to 1, Z up from 0 to 1')
    path = command('path', 'Replace the motion between the first and last supplied key', track=True)
    path.add_argument('--key', dest='keys', type=float, nargs=4, action='append', required=True,
                      metavar=('SECONDS', 'X', 'Y', 'Z'), help='Repeat in chronological order')
    path.add_argument('--replace-all', action='store_true', help='Remove all former motion on this object')
    level = command('level', 'Automate a gain offset relative to the track fader', track=True)
    level.add_argument('--at', type=float, required=True)
    level.add_argument('--db', type=float, required=True)
    out = command('render', 'Write a new mix, protecting existing files')
    out.add_argument('--format', choices=engine.FORMATS, required=True)
    out.add_argument('--output', type=Path, required=True)
    serve = commands.add_parser('serve', help='Launch the loopback-only browser editor')
    serve.add_argument('--home', type=Path,
                       default=Path(os.getenv('SOUNDSTAGE_HOME', Path.home() / 'Music' / 'Soundstage')),
                       help='Parent directory of the projects to show in the editor')
    serve.add_argument('--project', help='Open this project folder under --home')
    serve.add_argument('--port', type=int, default=0, help='Default: a free local port')
    serve.add_argument('--no-browser', action='store_true')
    return top


def summary(doc):
    return dict(title=doc['title'], revision=doc['revision'], duration=doc['duration'],
                fps=doc['fps'], master=doc['master'], picture=bool(doc['video']),
                tracks=[{**{k: t[k] for k in ('id', 'name', 'kind', 'gain', 'at', 'mute', 'solo')},
                         'positions': len(t['keys']), 'levels': len(t['levels']),
                         'seconds': t['frames'] / media.RATE} for t in doc['tracks']])


def run(args):
    cmd = args.command
    if cmd == 'serve':
        from soundstage.server import serve
        return serve(args.home.expanduser(), args.project, args.port, not args.no_browser)
    root = args.directory.expanduser()
    if cmd in ('demo', 'new', 'import-adm'):
        if getattr(args, 'proxy', None) and not args.picture:
            raise ValueError('Use --proxy with --picture.')
        doc = project.create(root, demo=cmd == 'demo', title=getattr(args, 'title', None),
                             duration=getattr(args, 'duration', 16.), fps=getattr(args, 'fps', 24.),
                             master=getattr(args, 'source', None),
                             picture=getattr(args, 'picture', None), proxy=getattr(args, 'proxy', None))
        return summary(doc)
    doc = project.load(root)
    if cmd == 'inspect':
        return doc if args.full else summary(doc)
    if cmd == 'render':
        return engine.export(root, doc, args.format, args.output)
    if cmd == 'add':
        if args.source.suffix.lower() in media.VIDEO:
            raise ValueError('Use the picture command to attach video.')
        return summary(project.import_media(root, doc, [args.source], at=args.at,
                                            xyz=args.xyz, name=args.name, gain=args.gain))
    elif cmd == 'picture':
        if args.source.suffix.lower() not in media.VIDEO:
            raise ValueError('Use an MP4 or MOV picture.')
        return summary(project.import_media(root, doc, [args.source], preview=args.proxy))
    elif cmd == 'master':
        doc['master'] = args.gain
    else:
        track = project.track_by(doc, args.track)
        if cmd == 'set':
            values = {k: v for k, v in vars(args).items() if k in (
                'gain', 'at', 'size', 'mode', 'mute', 'solo', 'name') and v is not None}
            if not values:
                raise ValueError('Choose a track property. See set --help.')
            if track['kind'] == 'bed' and ('size' in values or 'mode' in values):
                raise ValueError('Choose a mono object for size or distance controls.')
            track.update(values)
            if not doc['video'] and 'at' in values:
                end = (round(track['at'] * media.RATE) + track['frames']) / media.RATE
                doc['duration'] = max(doc['duration'], end)
        elif cmd == 'path':
            if track['kind'] != 'object':
                raise ValueError('Only mono objects can move.')
            first = round(args.keys[0][0] * media.RATE)
            last = round(args.keys[-1][0] * media.RATE)
            before, after = [], []
            if not args.replace_all:
                before = [k for k in track['keys'] if round(k[0] * media.RATE) < first]
                after = [k for k in track['keys'] if round(k[0] * media.RATE) > last]
            track['keys'] = before + args.keys + after
        elif cmd == 'level':
            project.set_key(track, args.at, [args.db], level=True)
        elif cmd == 'move':
            project.set_key(track, args.at, args.xyz)
    return summary(project.save(root, doc))


def main():
    args = parser().parse_args()
    try:
        value = run(args)
    except (OSError, ValueError, RuntimeError, OverflowError, subprocess.SubprocessError) as error:
        print(f'Soundstage: {error}', file=sys.stderr)
        return 1
    if value is not None:
        print(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
