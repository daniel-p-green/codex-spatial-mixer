# Soundstage

[![Compatibility](https://github.com/daniel-p-green/codex-spatial-mixer/actions/workflows/compatibility.yml/badge.svg?branch=main)](https://github.com/daniel-p-green/codex-spatial-mixer/actions/workflows/compatibility.yml)

Mix moving sounds with Codex or a local browser editor. Both work on the same session. Place a train in front of you, send it past your right shoulder, then listen to the result on headphones. No Logic Pro, cloud audio service or API key is required.

**[Listen to Night Crossing on headphones](https://raw.githubusercontent.com/daniel-p-green/codex-spatial-mixer/main/docs/night-crossing.mp3)** · 16 seconds · [See listening mode](#listening-mode) · [Download the source](https://github.com/daniel-p-green/codex-spatial-mixer/archive/refs/heads/main.zip)

![Soundstage playing Night Crossing. Six track faders sit beside a perspective view of the train’s route, a picture monitor, a position editor and six waveform lanes.](docs/soundstage.jpg)

## Try it with Codex

Open this repository as a Codex project. Paste this into a new conversation.

> Use $spatial-mix to create a fresh Night Crossing demo. Make the train climb overhead at 8.3 seconds, then go behind my right shoulder at 11 seconds. Bring the rain down 3 dB. Export a headphone WAV and an editable ADM master. Check both files and open the mix in Soundstage so I can adjust it.

The [repository skill](.agents/skills/spatial-mix/SKILL.md) explains the coordinates, track IDs, automation and output checks. If the skill picker is unavailable, ask Codex to read that file directly. The CLI and editor also work without Codex.

## Run it locally

Use Python 3.10 or newer with `venv`. Python 3.12 is a good starting point. The editor is already built.

```sh
git clone https://github.com/daniel-p-green/codex-spatial-mixer.git
cd codex-spatial-mixer
python3 start.py
```

On Windows use `py -3.12 start.py`. The first launch installs NumPy, SciPy, Flask, filelock and their dependencies into a local `.venv`. It starts a server on `127.0.0.1`, opens a private launch URL and creates **Night Crossing** in `~/Music/Soundstage` if the folder is empty. To choose another folder use `python3 start.py --home ./Sessions`. Stop the server with Ctrl+C. Reopen with the same command.

- **Play** with Space. Home returns to the start. Click or drag the ruler to seek. The demo opens at the train’s approach, 6.5 seconds in.
- **Move a sound** by dragging its dot in Room or Top. Front changes height. Place another key later in the timeline and listen to the move. Use the diamonds to jump between keys.
- **Compare** the binaural headphone monitor with stereo. M and S mute and solo tracks. Click the meters for master trim. The speaker slider changes listening volume only.
- **Bring your own media** with Import. Install [FFmpeg and ffprobe](https://ffmpeg.org/download.html) on your PATH for ordinary audio and video imports or an AAC movie. A build with libx264 is needed for video preview generation. The demo, supported ADM imports and PCM mix exports work without FFmpeg.

The train, station, brakes, footsteps, signal and rain are synthesized locally from [original sound effects code](soundstage/demo.py). The illustrated station is a still generated for this demo. A project with video shows its moving picture instead.

## Listening mode

Select **Listen** in the header or press **L**. In a narrow window, look for the headphones icon. For the full Night Crossing demo, press **Home** and then **Space**. Leave the monitor on **Binaural** and listen for the train passing your right ear.

![Night Crossing in listening mode. An orange train moves across the front of the listener. Its path curves to the right, above six synchronized waveforms.](docs/listening.jpg)

Click a pin or a track name to follow a sound. The solid line shows where it has been and the dotted line shows where it goes next. Selecting a track keeps the rest of the mix playing. For overlapping sounds, click a pin with a count again to cycle through the group, or choose a track by name.

Use **Mixer** or **Esc** to return to editing. Playback and the selected track carry over in both directions. This works with your own sessions, including projects with video.

## Choose an output

| Format | File | Use it for |
| --- | --- | --- |
| `binaural` | 2-channel WAV | Headphones. Moving filters use measured SADIE II mannequin responses. |
| `stereo` | 2-channel WAV | Conventional left/right speaker playback. |
| `5.1` | 6-channel WAV | Surround systems with a side pair. |
| `7.1.4` | 12-channel WAV | Immersive speakers with four overheads. |
| `adm` | ADM BWF | Editable 7.1.2 bed, up to 32 mono objects, position keys, size and binaural modes. |
| `movie` | MP4 | Original picture with binaural AAC stereo. |
| `apple` | MP4 | Apple Spatial Audio using APAC 7.1.4, with the original picture when attached. Requires macOS 26+ with the system codec. Video also needs Swift. |

**Dolby Atmos delivery** requires a separate licensed encoder for a consumer Dolby Digital Plus JOC stream. Soundstage writes [ADM production masters](adm/README.md) for interchange. [Apple APAC](apple/README.md) contains twelve rendered channels. The [headphone renderer](spatial/README.md) uses a generic mannequin and its own room cues. Check compatibility with your intended playback or mastering system.

## Mix from the terminal

```sh
python3 start.py --setup-only
source .venv/bin/activate
python mix.py demo Sessions/Rail
python mix.py inspect Sessions/Rail
python mix.py path Sessions/Rail Express --key 6.5 -.8 .6 .4 --key 8.3 0 .1 1 --key 11 .85 -.8 .2
python mix.py set Sessions/Rail Rain --gain -13
python mix.py render Sessions/Rail --format binaural --output exports/Rail.wav
python mix.py render Sessions/Rail --format adm --output exports/Rail-objects.wav
python mix.py serve --home Sessions --project Rail
```

On Windows PowerShell use `.venv\Scripts\Activate.ps1` or call `.venv\Scripts\python.exe` directly. Output filenames must be new. See [the mixing guide](docs/mixing.md) for stems, levels, picture sync, session files, channel order and verification. Run `python mix.py --help` for the command list.

## Limits and privacy

Soundstage is designed for short scenes. A project can run up to 120 seconds with at most 3,000 channel-seconds including ten bed channels. It renders in memory at 48 kHz. WAV exports use 24-bit PCM. Use a local drive that supports hard links. Projects and exports stay on your computer. The server has no account system or telemetry. Keep its launch URL private.

The project folder can contain full original picture files with their existing sound, converted stems, earlier media kept for undo and finished exports. Share a chosen export or a reviewed copy. A Git ignore file cannot protect media already committed to a repository.

## Development and credits

Run `python -m unittest discover -v` inside the environment. Tests use synthetic local media. Codec tests skip when the required tools are absent. To change the editor, use a current Node.js LTS release and run `cd ui && npm ci && npm run build`. Include the regenerated `soundstage/web` files with UI changes.

To check the built editor in Chromium, run these optional commands from the repository root inside the same Python environment. Each test starts a temporary local session. The picture check needs FFmpeg with libx264.

```sh
python -m pip install playwright
python -m playwright install chromium
python -m unittest -v ui.test_listen
```

[GitHub Actions](.github/workflows/compatibility.yml) runs on Windows, Ubuntu and macOS with Python 3.12 for pushes and pull requests. It installs Soundstage with the launcher and runs the core tests. Apple codec and Core Audio checks depend on native support. The browser job runs the tests above and imports a generated 44.1 kHz WAV, moves it across the listener, measures both channels of the binaural export and plays the reimported ADM file in Chromium. To reproduce that job locally, install the browser dependencies above and FFmpeg, then run `python -m ui.check_compatibility`. Failed browser checks save screenshots in `browser-failures/`.

The code is [MIT licensed](LICENSE). The measured headphone data is separately licensed under [Apache 2.0](spatial/LICENSE-SADIE.txt) by the University of York. Keep its [attribution and modification notice](spatial/NOTICE.md). Bundled UI dependencies retain [their own licenses](soundstage/web/third-party-licenses.txt). Soundstage is an independent project.
