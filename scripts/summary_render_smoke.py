"""Run a short local SUMMARY render with real speech in an isolated directory."""

import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from audio.summary_script import (
    canonical_summary_rows,
    read_character_voices,
    render_summary_rows,
)
from studio.unified_package import inspect_unified
from studio.workflow_package import read_archive


def run(*args):
    start = time.monotonic()
    subprocess.run([sys.executable, "-m", *args], check=True, timeout=600)
    print(args[0], args[-1], round(time.monotonic() - start, 2), "seconds", flush=True)


def main():
    source = Path(sys.argv[1])
    profile = sys.argv[2]
    if not profile.isidentifier():
        raise ValueError("Invalid preset name")
    files = read_archive(source)
    package, errors = inspect_unified(files, "SUMMARY")
    if errors or package["stage"] != 3 or package["status"] != "COMPLETE":
        raise ValueError(errors or "Expected a complete Stage 3 package")
    rows = canonical_summary_rows(
        json.loads(files["content.json"]), files["narration.txt"].decode("utf8")
    )
    if not rows:
        raise ValueError("Expected canonical SUMMARY script")
    voices = read_character_voices(
        str(Path(__file__).resolve().parents[1] / "audio/assets/profiles"), profile
    )
    plain, warnings = render_summary_rows(rows[:2], "Smoke test", voices)
    print(warnings, flush=True)
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        script = root / "story.txt"
        script.write_text("# SUMMARY_SPEAKERS\n" + plain, encoding="utf8")
        wav = root / "story.wav"
        run(
            "audio",
            "render-audio",
            "-i",
            script,
            "--asset-profile",
            profile,
            "--tts-provider",
            "vieneu",
            "-o",
            root,
        )
        for aspect, folder in (("16x9", "landscape"), ("9x16", "portrait")):
            scenes = root / folder
            scenes.mkdir()
            for name in sorted(n for n in files if n.startswith(folder + "/"))[:2]:
                (scenes / Path(name).name).write_bytes(files[name])
            out = root / (folder + ".mp4")
            run(
                "video",
                "render-video",
                "--audio",
                wav,
                "--mode",
                "slideshow",
                "--aspect",
                aspect,
                "--encoding-profile",
                "youtube_1080p" if aspect == "16x9" else "tiktok",
                "--scenes-dir",
                scenes,
                "--no-cover-first",
                "--no-outro-last",
                "--slideshow-timeline",
                "fixed",
                "--duration-per-image",
                "5",
                "--output",
                out,
            )
            data = json.loads(
                subprocess.check_output(
                    ["ffprobe", "-v", "error", "-show_streams", "-of", "json", out]
                )
            )
            streams = {s["codec_type"]: s for s in data["streams"]}
            video = streams["video"]
            w, h = video["width"], video["height"]
            x, y = map(int, aspect.split("x"))
            if w * y != h * x:
                raise ValueError("Unexpected dimensions")
            if (
                abs(float(video["duration"]) - float(streams["audio"]["duration"]))
                > 0.1
            ):
                raise ValueError("Duration mismatch")
            print(w, h, video["duration"], flush=True)


if __name__ == "__main__":
    main()
