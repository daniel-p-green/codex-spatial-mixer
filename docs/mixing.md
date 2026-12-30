# Mixing a scene

Run the commands from the repository root with the environment activated as shown in the [quick start](../README.md). Replace the example filenames with local files you have permission to use. Create a fresh session for comparisons and keep the original sources.

## Start with picture and separate stems

```sh
python mix.py new Sessions/Pass --title "The pass" --picture scene.mp4
python mix.py add Sessions/Pass engine.wav --name Engine --xyz -1 .75 .1
python mix.py add Sessions/Pass rain.flac --gain -8
python mix.py add Sessions/Pass step.wav --name Footstep --at 2.4 --xyz .3 -.6 0
python mix.py inspect Sessions/Pass
```

Use an MP4 or MOV up to two minutes long. Soundstage copies the picture file for delivery and makes a muted H.264 monitor proxy. The guide track in the original video stays out of the mix. To use it as a stem, extract it separately. For HDR, use `--proxy review-sdr.mp4` with a matching SDR picture for a more accurate browser preview. The default preview does no specific HDR tone mapping. Picture exports copy the first video stream. The source codec must be compatible with the chosen container. Subtitles and extra tracks are omitted.

For audio alone use `python mix.py new Sessions/Pass --duration 12 --fps 24`. The timeline can grow to fit longer stems. With picture attached, move or trim a stem that extends beyond the end. Attach or replace video of matching length with `python mix.py picture Sessions/Pass scene.mov`. Picture duration must match within one frame. The editor accepts up to 1 GiB per upload.

The stem importer accepts mono or stereo WAV, AIFF, FLAC, Ogg, Opus, MP3, M4A and AAC via FFmpeg. Stereo becomes two independent objects at front left and right. Rename with `set DIR TRACK --name "New name"`. Where names repeat, use a unique track ID from `inspect`. A conventional stereo mix cannot be separated into its original sound objects by importing it.

## Position, movement and gain

| Axis | −1 | 0 | +1 |
| --- | --- | --- | --- |
| X | Left | Center | Right |
| Y | Behind | Listener | Screen |
| Z | Outside range | Ear level | Overhead |

Positions use normalized room coordinates. All key times are seconds from the start of the project. Moving a clip changes its audio start and leaves automation at its existing timeline times. Movement is linear between keys and holds before the first and after the last. Speaker panning and headphone cues are described in [the renderer notes](../spatial/README.md).

```sh
python mix.py move Sessions/Pass Engine --at 3 --xyz -.85 .7 .25
python mix.py move Sessions/Pass Engine --at 5 --xyz .05 .1 .95
python mix.py move Sessions/Pass Engine --at 7 --xyz .8 -.8 .25
python mix.py set Sessions/Pass Engine --gain -4 --size .14 --mode mid
python mix.py level Sessions/Pass Engine --at 3 --db -8
python mix.py level Sessions/Pass Engine --at 5 --db 0
python mix.py level Sessions/Pass Engine --at 7 --db -10
python mix.py master Sessions/Pass --gain -1
```

For a dense ADM import, use `path` with repeated `--key SECONDS X Y Z` arguments to replace the keys inside the specified interval. Keys outside that range remain in place. Add `--replace-all` only to draw a new path for the entire object. The editor thins the displayed diamonds at low zoom. All underlying keys remain in the session.

A fader sets a baseline between −60 and +12 dB. Level keys add a linearly interpolated offset in dB from −96 to +12. Object size ranges from 0 to 1. Distance modes are `near`, `mid`, `far` and `off`. Off uses the stereo pan in the headphone preview. The CLI also supports `--mute`, `--no-mute`, `--solo` and `--no-solo`. Mute takes precedence. Muted or excluded tracks retain their channel assignments as silence in ADM.

## Listen back

Press **L** in the editor to follow the mix without moving any objects. Choose **Binaural** for headphones or **Stereo** to compare the speaker mix. Click the project title to switch sessions. With an expanded picture, the first **Esc** closes the picture and the second returns to the mixer.

Moving pins follow position keys. A line down to the floor shows height. The outer ring represents the fixed 7.1.2 bed, if present. Pin pulses follow individual track levels, including the effect of mute and solo. The bars around the headphones show the left and right frequency content of the whole mix. Like the output meters, these indicators read the signal before the monitor volume control.

## Open a master and print a mix

```sh
python mix.py import-adm Sessions/FromMaster scene.wav --picture scene.mp4
python mix.py inspect Sessions/FromMaster --full
python mix.py render Sessions/FromMaster --format 7.1.4 --output exports/speakers.wav
python mix.py render Sessions/FromMaster --format movie --output exports/headphones.mp4
python mix.py render Sessions/FromMaster --format apple --output exports/apple-spatial.mp4
```

The last command needs the [Apple codec and platform tools](../apple/README.md). See [the ADM profile and limits](../adm/README.md) before sending a production master. ADM carries the bed and each source after track and master gain. Fader and level edits are baked into sample values. Binaural modes and motion remain metadata. An empty bed is supplied for objects-only projects. ADM exports use a supported timecode base, halving or quartering high video rates when possible and falling back to 30 fps for other rates. Time in samples remains unchanged.

Every print reports frame count, channel count, source revision, pre-encode sample peak and applied trim. Overloads above full scale trigger a single constant trim to −1 dBFS. This does not measure true peak or loudness. The live meter shows the monitoring mix before the listening-volume slider. It may differ from a protected print or a playback decoder. A silent result has a null peak. Listen through after encoding.

| Format | Channel order |
| --- | --- |
| ADM bed | L R C LFE Lss Rss Lrs Rrs Lts Rts, then mono objects |
| 5.1 WAV | L R C LFE Ls Rs |
| 7.1.4 WAV | L R C LFE Lrs Rrs Ls Rs Ltf Rtf Ltr Rtr |
| Internal 7.1.4 and Apple input | L R C LFE Ls Rs Lrs Rrs Ltf Rtf Ltr Rtr |

The public speaker WAV uses WAVEFORMATEXTENSIBLE ordering. The Apple encoder gets a separate side-first intermediate. To check APAC use `afinfo` on macOS. For WAV or ordinary video use `ffprobe`. To check an ADM, reopen it in a fresh session and inspect the tracks and movement.

## Session files and recovery

`project.json` is a versioned UTF-8 mix document. `media/` holds immutable float32 WAV sources and optional pictures. `exports/` holds editor renders. Copy the whole directory to move a session. Give the directory a simple letter- or number-led name with letters, numbers, spaces, dashes or underscores so the editor can discover it.

Edit through the CLI or editor to preserve revision checks. The editor autosaves and picks up newer CLI revisions while paused. A stale write is rejected. If two people edit the same folder, record the unsaved adjustments before reloading. Undo history lasts for the current browser session. Removing a track keeps the original media available for undo. The app never uploads these files to a remote server. Review project contents before sharing.
