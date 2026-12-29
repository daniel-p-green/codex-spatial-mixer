# Spatial renderer

Use `render` to audition a complete mix. Use `render_bed` and `render_object` to cache tracks and update one source at a time. The audio is 48 kHz. All three calls return an array of 32-bit floats with the original number of samples and the target channel count.

```python
import numpy as np
from spatial import render, render_bed, render_object

pcm = np.zeros((48000, 11), np.float32)
pcm[4800, 10] = 0.25
source = {
    "name": "Pulse", "mode": "near", "size": 0.05,
    "keys": [[0.0, -1, 0, 0], [1.0, 1, 0, 0]],
}
headphones = render(pcm, [source], "binaural")
bed = render_bed(pcm[:, :10], "binaural")
pulse = render_object(pcm[:, 10], source, "binaural")
np.testing.assert_allclose(headphones, bed + pulse)
```

Apply track gains before rendering or to each cached output. Mixing is linear. The caller manages headroom and any final limiting. To preserve a final impulse response or room reflection, include silence at the end of the input.

## Channel maps

Input uses one row per sample. The first ten columns are **L R C LFE Lss Rss Lrs Rrs Lts Rts**. Each remaining column is a mono object in the same order as the metadata list. `render_bed` accepts exactly ten channels. `render_object` accepts a one-dimensional array.

| Target | Output order | Rendering |
| --- | --- | --- |
| `stereo` | L R | Equal-power horizontal object panning. Center contributes at −3 dB to each ear, LFE at −10 dB and same-side surround and top channels at −6 dB. |
| `binaural` | Left ear, right ear | Measured head-related filters with moving direction, width and distance cues. LFE contributes at −10 dB to each ear. |
| `5.1` | L R C LFE Ls Rs | Same-side side and rear bed channels feed one surround at −3 dB each. Tops split between front and surround at −6 dB. Object height flattens onto the horizontal plane. |
| `7.1.4` | L R C LFE Ls Rs Lrs Rrs Ltf Rtf Ltr Rtr | The first eight bed channels pass through. Top sides split into front and rear heights at −3 dB each. Objects travel between the lower ring and four heights. |

## Motion and distance

Each key holds seconds, horizontal position, depth and height. Positive X goes right, positive Y goes forward, and Z rises from 0 to 1. X and Y range from −1 to 1. Coordinates interpolate linearly and hold at both ends. Size ranges from 0 for a point to 1 for a broad source. Only the bed supplies the LFE channel.

Headphone **near** uses the direct response. **Mid** and **far** progressively soften the highs and add short reflections. **Off** uses the dry stereo pan. These are local monitoring choices. The renderer does not encode Dolby Atmos or implement its proprietary headphone algorithms. A general-purpose mannequin cannot predict every listener's ear shape.

The headphone path aligns the measured interaural delays before interpolating adjacent azimuth and elevation responses. It restores the interpolated delays, then crossfades filtered frames every 4 ms with overlapping raised-cosine windows. The filter bank has a nominal center delay of 48 samples (1 ms). The stereo bypass has no filter delay.

For a static Web Audio preview, read `kemar.bin` as little-endian float32 values in direction, ear, sample order. The direction list in `kemar.json` gives azimuth and elevation in degrees. Each direction stores 256 left samples followed by 256 right samples. Swap ears for negative azimuth. Set the stereo impulse buffer to 48 kHz and set `ConvolverNode.normalize` to `false` before assigning the buffer. The Python renderer interpolates between measured directions.

See [data sources and licensing](NOTICE.md). To run the synthetic checks from the repository root, use `python3 -m unittest discover -s spatial/tests -v`.
