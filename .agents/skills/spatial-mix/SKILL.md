---
name: spatial-mix
description: Use Soundstage in this repository to mix local stems or an ADM BWF, automate position and gain, preview over headphones, or export spatial audio for picture.
---

# Mix spatial audio

Work from the Soundstage repository root. The editor and CLI share a local session folder. If needed, run `python3 start.py --setup-only`. Use `.venv/bin/python mix.py` on macOS or Linux, or `.venv\Scripts\python.exe mix.py` on Windows. The commands below assume the environment is active.

- Inspect the requested session with `python mix.py inspect DIR`. Match by exact name or track ID. Check duration, mutes, solos, trim and whether picture is attached. Session media is private. Keep working files outside version control.
- For new work, use a fresh directory with `new`, `demo` or `import-adm`. Attach a picture of matching length or start a project from picture with `new DIR --picture film.mp4`. The editor mutes the existing soundtrack. Extract any guide track to a separate stem if requested.
- Add stems with `add DIR sound.wav --at 1.5`. Stereo splits into two mono objects. A bed has ten fixed channels and cannot move.
- Interpret times in seconds from session zero, even for offset clips. X runs left to right from −1 to 1. Y runs rear to screen from −1 to 1. Z runs from ear level at 0 to overhead at 1. Coordinates are normalized room positions. Size runs from 0 to 1.
- Use `move DIR NAME --at T --xyz X Y Z` for one key. For dense automation, replace an interval in one edit with `path DIR NAME --key T X Y Z --key T X Y Z`. Set boundary points deliberately. `--replace-all` discards prior motion on that object. Preserve unaffected keys. Gain automation uses `level DIR NAME --at T --db DB` and adds to the fader in dB.
- Work in a fresh session or a separate copy when comparing directions. Use the CLI so revisions stay synchronized. If the editor reports a conflict, preserve the edits and compare before retrying.
- Export with `render DIR --format binaural --output NEW.wav`, using a new filename each time. Check the report for duration, channels, silence and any automatic trim. Listen through when assessing a mix. Verify picture timing when present. Distinguish measured checks from listening and physical playback.

Use `adm` for editable 7.1.2 plus object masters, `7.1.4` or `5.1` for speaker WAVs, `movie` for binaural AAC with the original picture and `apple` for an Apple APAC 7.1.4 MP4 on a supported Mac. A Dolby Atmos streaming bitstream requires a separate licensed encoder. See [the guide](../../../README.md) for format limits and examples.
