# ADM BWF interchange

`adm` reads and writes uncompressed 48 kHz, 24-bit spatial production masters
using Python 3.10+ and NumPy. Each file contains one 7.1.2 room-centric bed and
up to 32 mono objects. The module generates the file structure and metadata
directly. It needs no sample master, workstation, media library or network.
Playback rendering, consumer bitstream encoding and certification are outside
its scope.

## Example

Run from the repository root. This creates a two-second moving noise source.

```python
from pathlib import Path
import numpy as np
from adm import read, write

pcm = np.zeros((96_000, 11), dtype=np.float32)
pcm[:, 10] = np.random.default_rng(7).uniform(-0.02, 0.02, len(pcm))
meta = {
    "title": "Motion test",
    "bed": "Room",
    "fps": 24.0,
    "objects": [
        {
            "name": "Pass",
            "size": 0.15,
            "mode": "near",
            "keys": [[0.0, -1, 1, 0], [1.0, 0, 0, 1], [1.9, 1, -1, 0]],
        }
    ],
}
path = Path("motion.wav")
write(path, pcm, meta)
audio, scene = read(path)
assert audio.shape == pcm.shape
assert scene["objects"][0]["mode"] == "near"
```

## Contract

- Supply a real array shaped `(frames, 10 + object_count)` in the range
  `[-1, 1]`. The first ten columns are **L R C LFE Lss Rss Lrs Rrs Lts Rts**.
  The remaining columns follow `objects` in list order. The writer rejects
  overloads and non-finite samples. It rounds to the nearest signed 24-bit
  code, mapping +1 to the highest positive code. Reads return float32.
- `title`, `bed` and each object’s `name` are display names. Use `objects=[]`
  for a bed-only file. The programme covers exactly the PCM duration.
  `start` is the start in seconds, defaulting to 3600. The BWF time reference
  uses the corresponding sample number.
- `fps` defaults to 24. Supported timecode rates are 23.976, 24, 25, 29.97
  and 30. Reads return the exact ratios 24000/1001 and 30000/1001 for the
  fractional rates. `drop_frame=True` is available at 29.97.
- Each object needs one or more `[seconds, x, y, z]` keys in increasing
  order on distinct samples. Times are relative to the first sample. A key
  at the duration targets the last sample. The first and last positions
  hold outside the keyed range. Positive X moves right, positive Y forward
  and positive Z up. X and Y range from −1 to 1, Z from 0 to 1. The reader
  also accepts negative Z down to −1. Remap these heights before export.
- Ramps are linear, sampled at intervals up to 10 ms with breakpoints retained.
  The writer uses the profile's 250-sample jump interpolation after the first
  block. Reads expose block starts as keys and expand sparse jumps at least
  30 ms apart into a hold and short transition, so key counts can increase.
- `size` is constant and equal on all axes, from 0 to 1, default 0.
  `diffuse` is a constant boolean, default false. Headphone `mode` accepts
  `off`, `near`, `mid` or `far`. The default is `mid` except for LFE, which
  is always `off`. Optional `bed_modes` lists ten modes in bed order.
- Writes publish a completed temporary file in the destination directory.
  The default uses a hard link to avoid clobbering an existing path. Passing
  `overwrite=True` explicitly enables replacement. Invalid audio or metadata
  raises `ValueError`. File and filesystem errors propagate as `OSError`.

## Interchange limits

The writer creates RIFF or RF64 with `bext`, `axml`, `chna` and `dbmd`. The
reader also accepts BW64 and extensible PCM. Extended `ds64` chunk tables,
alternative programmes, non-Cartesian motion, time-varying sizes and object
gain automation are outside this subset. Missing `dbmd` uses default modes
and timecode rate. The reader resolves channel order through the ADM track
links and checks frame counts, block continuity and segment checksums.
Re-export rebuilds supported metadata. Ancillary chunks, source identifiers,
custom trims and unknown extensions are not preserved.

The Dolby profile links both a channel and a pack to each stream and uses
room-centric speaker labels. Some generic ADM renderers expect different
stream references or speaker labels. Test the intended recipient before
using an export as a delivery master.

Run `python -m unittest -v adm.tests.test_adm` for synthetic file-level tests.
On macOS these include independent object recognition through `afinfo`.

## Format references

- [Dolby Atmos Master ADM Profile v1.0](https://developer.dolby.com/globalassets/documentation/technology/dolby_atmos_master_adm_profile_v1.0.pdf)
- [ITU-R BS.2076 Audio Definition Model](https://www.itu.int/rec/R-REC-BS.2076/en)
- [EBU Tech 3285 Broadcast Wave Format](https://tech.ebu.ch/publications/tech3285)
  and [Supplement 6 on Dolby metadata](https://tech.ebu.ch/files/live/sites/tech/files/shared/tech/tech3285s6.pdf)
- [EBU Tech 3306 RF64](https://tech.ebu.ch/publications/tech3306)
- [MediaInfo’s public DBMD parser](https://github.com/MediaArea/MediaInfoLib/blob/master/Source/MediaInfo/Audio/File_DolbyAudioMetadata.cpp)
  for the supplemental timecode, trim and headphone fields
