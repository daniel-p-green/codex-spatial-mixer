# Headphone response data

**Copyright 2018, University of York. Licensed under the [Apache License, Version 2.0](LICENSE-SADIE.txt).** This notice applies to the measured responses and the derived `kemar.bin` and `kemar.json` files. The original renderer code uses the [repository license](../LICENSE).

The measurements come from [SADIE II, release v2-2](https://doi.org/10.5281/zenodo.12092466), AudioLab, University of York. Cal Armstrong, Lewis Thresh and Gavin Kearney collected and developed the database. Subject D2 is a KEMAR mannequin. For measurement methods and listening evaluations, see [Armstrong, Thresh, Murphy and Kearney, Applied Sciences 8(11), 2029 (2018)](https://doi.org/10.3390/app8112029).

## Changes made for this renderer

The distributed bank is a modified subset of the D2 measurements. It uses the 48 kHz, 256-tap responses from `D2_HRIR_SOFA/D2_48K_24bit_256tap_FIR_SOFA.sofa`. The conversion selects 408 directions in the right upper hemisphere, switches to right-positive azimuth, and averages the spectral energy of corresponding left and right measurements. It centers low bass, rolls off frequencies above 20 kHz, and derives minimum-phase filters with the measured low-frequency interaural delays restored. The final tapered filters are stored as 32-bit floats. See [build_bank.py](build_bank.py) for the conversion.

The [license grants and distribution conditions](https://www.apache.org/licenses/LICENSE-2.0#redistribution) permit commercial use, modification and redistribution subject to their terms. Keep the license, attribution and modification notices with the data when redistributing it. These terms cover the impulse responses. The rights in source recordings used with the mixer remain with their respective owners.

## Rebuilding the data

The runtime reads the bundled files directly. To rebuild them, install the HDF5 `h5dump` command and download [D2_HRIR_SOFA.zip](https://zenodo.org/records/12092466/files/D2_HRIR_SOFA.zip?download=1) from the release above. From the repository root, run the following with the path to the archive.

```sh
python3 spatial/build_bank.py D2_HRIR_SOFA.zip
```

The converter verifies the archive SHA-256 digest `2561af2c09688c95f3909303cd2ac51cb8c15abb574903f17f635e1376cbce94`. The release lists the matching source archive under MD5 `f555491d1b6b1a108bb4d26b63ad84a4`. The [original release license](https://zenodo.org/records/12092466/files/LICENSE.txt?download=1) is reproduced here with normalized line endings.
