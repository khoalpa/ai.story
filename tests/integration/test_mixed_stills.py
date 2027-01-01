"""Regression for frames lost when FFmpeg reinitializes the fps filter."""
import hashlib
import shutil
import subprocess

import pytest
from PIL import Image

from video import config
from video.media_quality import sample_visual_ssim
from video.slideshow_concat import write_timeline_concat_list
from video.still_frames import normalize_stills
from video.zone_timeline import ZoneSegment


@pytest.mark.parametrize("aspect,size", [("16x9", (160, 90)), ("9x16", (90, 160))])
def test_mixed_stills_preserve_each_scene(tmp_path, monkeypatch, aspect, size):
    exe = config.get_ffmpeg_exe()
    if not shutil.which(exe):
        pytest.skip("FFmpeg is unavailable")
    monkeypatch.setattr(config, "get_output_resolution", lambda _: size)
    width, height = size
    scenes = []
    for i, (mode, color) in enumerate([("RGB", "red"), ("RGB", "blue"), ("RGBA", "green"), ("RGB", "white")]):
        image = tmp_path / f"scene{i}.png"
        Image.new(mode, (width, height - int(i == 0)), color).save(image)
        scenes.append(ZoneSegment(str(i), image, i, i + 1))
    listing = tmp_path / "scenes.ffconcat"
    output = tmp_path / "test.mp4"
    normalized = normalize_stills(scenes, tmp_path, aspect)
    write_timeline_concat_list(normalized, listing, timeline_fps=10)
    subprocess.run([exe, "-v", "error", "-f", "concat", "-safe", "0", "-i", str(listing),
                    "-vf", "format=yuv420p,fps=10", "-c:v", "mpeg4", str(output)], check=True, timeout=30)
    samples = sample_visual_ssim(output, [(s.image, s.start + .5) for s in scenes],
                                 width=width, height=height, duration=4, ffmpeg_exe=exe)
    assert len(samples) == len(scenes)
    for sample, scene in zip(samples, scenes):
        assert sample["ssim"] >= .90
        assert sample["reference_sha256"] == hashlib.sha256(scene.image.read_bytes()).hexdigest()


def test_render_without_outro_survives_unwritable_history(tmp_path, monkeypatch):
    import math
    import struct
    import wave

    from video import app_api

    if not all(shutil.which(tool) for tool in (config.get_ffmpeg_exe(), config.get_ffprobe_exe())):
        pytest.skip("FFmpeg or FFprobe unavailable")
    scenes = tmp_path / "landscape"
    scenes.mkdir()
    Image.new("RGB", (640, 360), "navy").save(scenes / "s01.png")
    audio = tmp_path / "story.wav"
    with wave.open(str(audio), "wb") as wav:
        wav.setparams((1, 2, 24000, 0, "NONE", ""))
        wav.writeframes(b"".join(struct.pack("<h", int(7000 * math.sin(i * math.pi / 30))) for i in range(48000)))

    def unavailable(**kwargs):
        raise PermissionError("history unavailable")

    monkeypatch.setattr(app_api, "write_run_log", unavailable)
    output = tmp_path / "test.mp4"
    result = app_api.execute_render_request(app_api.RenderVideoRequest(
        audio, output, "slideshow", "16x9", 2, scenes_dir=scenes, cover_first=False,
        outro_last=True, slideshow_timeline_mode="fixed", quality_gate=False,
        video_preset="ultrafast",
    ))
    assert result["status"] == "ok"
    assert "history unavailable" in result["history_warning"]
    assert abs(app_api.get_media_duration_seconds(output) - 2) < 0.2


def test_silent_audio_is_rejected_before_normalization(monkeypatch, tmp_path):
    from video import media_quality

    monkeypatch.setattr(media_quality, "analyze_loudness", lambda *_: {"input_i": float("-inf")})
    with pytest.raises(ValueError, match="im lặng"):
        media_quality.prepare_audio_for_video(tmp_path / "silent.wav", tmp_path / "out.flac",
                                              ffmpeg_exe="ffmpeg", loudness_profile="narration")
