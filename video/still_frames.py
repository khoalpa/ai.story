"""Keep the concat decoder and fps filter stable across heterogeneous stills."""
import subprocess
from dataclasses import replace
from pathlib import Path

from PIL import Image

from video import config
from video.zone_timeline import ZoneSegment


def normalize_stills(segments: list[ZoneSegment], directory: Path, aspect: config.AspectRatio) -> list[ZoneSegment]:
    paths = dict.fromkeys(segment.image for segment in segments)
    if len(paths) < 2:
        return segments
    formats = set()
    for path in paths:
        with Image.open(path) as image:
            formats.add((image.format, image.size, image.mode, "transparency" in image.info))
    if len(formats) <= 1:
        return segments

    # A filter reset discards buffered frames at a change of geometry/pixel format.
    # Use exactly the same resize and letterbox geometry as the SSIM reference.
    width, height = config.get_output_resolution(aspect)
    vf = (f"scale={width}:{height}:force_original_aspect_ratio=decrease:flags=lanczos,"
          f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,format=yuv420p,format=rgb24")
    normalized = {}
    for i, path in enumerate(paths):
        target = directory / f"frame_{i:05d}.png"
        subprocess.run([config.get_ffmpeg_exe(), "-nostdin", "-v", "error", "-i", str(path),
                        "-frames:v", "1", "-vf", vf, "-update", "1", str(target)],
                       check=True, timeout=120)
        normalized[path] = target
    return [replace(s, image=normalized[s.image]) for s in segments]
