"""Optional Apple Positional Audio Codec (APAC) export for a 7.1.4 speaker mix."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

__all__ = ["available", "encode"]

# kAudioChannelLayoutTag_Atmos_7_1_4. Pass it twice to afconvert to specify both
# sides of the conversion, overriding a missing or ambiguous WAVE speaker mask.
_LAYOUT = "0xC0000C"


def available() -> bool:
    """Can this process see Apple's APAC codec? Video also requires Swift."""
    if sys.platform != "darwin":
        return False
    try:
        # The help command returns 2 even on success and may print to stderr.
        result = subprocess.run(
            ["/usr/bin/afconvert", "-hf"], stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, timeout=10, check=False,
        )
        return b"'apac'" in result.stdout
    except (OSError, subprocess.TimeoutExpired):
        return False


def _run(*args):
    proc = subprocess.run(args, capture_output=True, text=True, errors="replace")
    if proc.returncode:
        message = (proc.stderr or proc.stdout).strip()
        raise RuntimeError(f"{Path(args[0]).name} failed ({proc.returncode}): {message}")
    return proc.stdout


def _track(path: Path):
    """Read format and sample count with Apple's own MP4/CAF parser."""
    try:
        root = ET.fromstring(_run("/usr/bin/afinfo", "-x", path))
    except ET.ParseError as exc:
        raise RuntimeError(f"Could not read audio information for {path.name}") from exc
    track = root.find(".//{*}track")
    if track is None:
        raise RuntimeError(f"Core Audio could not open an audio track in {path.name}")
    info = {node.tag.split("}")[-1]: node.text for node in track}
    info["valid_frames"] = track.findtext("{*}packet_table_info/{*}valid_frames")
    return info


def _mux(picture: Path, audio: Path, output: Path):
    if subprocess.run(["/usr/bin/xcode-select", "-p"], capture_output=True).returncode:
        raise RuntimeError("Video export needs Xcode Command Line Tools with Swift.")
    # Keep compiled code out of the source tree and never run a shared,
    # predictable binary from a public temp directory.
    with tempfile.TemporaryDirectory(prefix="apac-swift-") as temp:
        helper = Path(temp) / "mux"
        _run("/usr/bin/xcrun", "swiftc", "-module-cache-path", Path(temp) / "cache",
             Path(__file__).with_name("Mux.swift"), "-o", helper)
        _run(helper, picture, audio, output)


def encode(wav_path: Path, output_path: Path, video: Path | None = None) -> Path:
    """Create a new APAC MP4, optionally copying the first picture track.

    Supply 48 kHz, 24-bit interleaved PCM in the order L R C LFE Ls Rs Lrs
    Rrs Ltf Rtf Ltr Rtr. Speaker positions are baked into the mix. No Dolby
    object metadata is carried over. Existing destinations are never replaced.
    """
    source = Path(wav_path).absolute()
    output = Path(output_path).absolute()
    picture = Path(video).absolute() if video is not None else None
    if output.suffix.lower() != ".mp4" or os.path.lexists(output):
        raise ValueError("Choose a new .mp4 output path.")
    if not source.is_file():
        raise ValueError("The input WAV does not exist.")
    if picture is not None and (not picture.is_file() or picture.suffix.lower() not in {".mp4", ".mov"}):
        raise ValueError("Specify an existing MP4 or MOV picture file.")
    if not available():
        raise RuntimeError("Apple APAC encoding requires macOS 26 or later with access to the system audio codecs.")
    try:
        with source.open("rb") as stream:
            if stream.read(12)[8:] != b"WAVE":
                raise ValueError("Supply a PCM WAV file.")
        pcm = _track(source)
        if (pcm.get("format_type"), pcm.get("bit_depth"), pcm.get("sample_rate"),
                pcm.get("num_channels")) != ("lpcm", "24", "48000", "12"):
            raise ValueError("Expected a 48 kHz, 24-bit, 12-channel 7.1.4 PCM WAV.")
        output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=output.parent, prefix=".apac-") as temp:
            audio = Path(temp) / "audio.mp4"
            # Spatial AV offline, movie DRC, synchronization every 1.6 seconds.
            _run("/usr/bin/afconvert", source, audio, "-f", "mp4f", "-d", "apac",
                 "-l", _LAYOUT, "-l", _LAYOUT, "-u", "csrc", "39",
                 "-u", "cdrc", "3", "-u", "aspf", "75", "-b", "768000")
            result = audio
            if picture is not None:
                result = Path(temp) / "movie.mp4"
                _mux(picture, audio, result)
            info = _track(result)
            if (info.get("format_type") != "apac" or info.get("num_channels") != "12"
                    or info.get("sample_rate") != "48000"
                    or not (info.get("channel_layout") or "").startswith("7.1.4")
                    or not pcm.get("audio_packets")
                    or info.get("valid_frames") != pcm["audio_packets"]):
                raise RuntimeError("APAC verification failed. Check the output layout and duration.")
            # Atomic no-overwrite publication, including concurrent callers.
            os.link(result, output)
    except OSError as exc:
        raise RuntimeError(f"Apple APAC export failed: {exc}") from exc
    return output
