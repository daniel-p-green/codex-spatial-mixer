# Apple spatial playback

This optional export produces a 7.1.4 Apple Positional Audio Codec (APAC) track in an MP4 file. Moving sounds are rendered into twelve speaker channels before encoding. Keep the original ADM BWF for editable objects. This file does not contain Dolby Digital Plus JOC or Dolby Atmos metadata.

Use macOS 26 or later with access to the system audio codecs. The video option also needs Swift from Xcode Command Line Tools. On unsupported systems, `apple.available()` returns `False` and the other mix targets remain independent.

```python
from pathlib import Path
import apple

if apple.available():
    apple.encode(Path("bed.wav"), Path("spatial.mp4"))
    apple.encode(Path("bed.wav"), Path("film.mp4"), video=Path("picture.mov"))
```

Supply 48 kHz, 24-bit PCM WAV in this order.

| Front | Surround | Rear | Top front | Top rear |
| --- | --- | --- | --- | --- |
| L R C LFE | Ls Rs | Lrs Rrs | Ltf Rtf | Ltr Rtr |

This ordering takes precedence over any WAV speaker mask. If the source uses the Microsoft order with rear channels before the side channels, reorder those channels first.

The audio encoder requests 768 kb/s, spatial offline AV content, movie dynamic range control and 75 packets between synchronization points. Actual bitrate varies. For video, the first picture track is copied with its orientation. Existing audio, subtitles and other tracks are omitted. Use an MP4-compatible picture codec such as HEVC or H.264 in a local MP4 or MOV. Both tracks start at zero. Their original durations are retained and must agree within one video frame. Use equal lengths for an exact common end.

The exporter checks Apple's reported channel layout and sample count after muxing, then publishes the result using a hard link on the destination volume. Choose a new filename on a volume that supports hard links, such as APFS. A Swift helper and its module cache are built inside a private temporary directory for each video export.

## Verify a file

```sh
afinfo film.mp4
afconvert film.mp4 headphones.caf -d LEI24 -l Binaural
```

Look for `12 ch`, `apac`, and `7.1.4` in the first command's output. Some third-party probes report two channels for a valid APAC track. The second command renders an actual two-channel headphone check. Avoid remuxing this file with a tool that discards the APAC configuration.

From the repository root, run `python3 -m unittest -v apple.test_apple` to verify all twelve positions and a video passthrough on generated media. The video test uses FFmpeg with libx264 and ffprobe. On a restricted process that cannot see the Apple codecs, the tests report a skip.

See Apple's [APAC platform guide](https://developer.apple.com/av-foundation/Apple-Positional-Audio-Codec.pdf) and [AVFoundation passthrough documentation](https://developer.apple.com/documentation/avfoundation/avassetexportpresetpassthrough).
