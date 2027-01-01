"""Regression for CFR duplication past the last audio packet in a fixed slideshow."""

import pytest

from video import render_slideshow as renderer


@pytest.mark.parametrize("match,duration", [(True, 73.31), (True, None), (False, 73.31)])
def test_fixed_slideshow_audio_limit(monkeypatch, tmp_path, match, duration):
    cmd = []
    monkeypatch.setattr(renderer.config, "SLIDESHOW_MATCH_AUDIO", match)
    monkeypatch.setattr(renderer, "get_media_duration_seconds", lambda _: duration)
    monkeypatch.setattr(renderer, "validate_slideshow_inputs", lambda *_: [tmp_path / "s01.png"])
    monkeypatch.setattr(renderer, "normalize_stills", lambda segments, *_: segments)
    monkeypatch.setattr(renderer, "run_ffmpeg", lambda args, **kwargs: cmd.extend(args))
    renderer.make_slideshow_video(
        tmp_path / "audio.wav", tmp_path, "16x9", tmp_path / "video.mp4",
        cover_first=False, outro_last=False, duration_per_image=5.0,
        timeline_mode="fixed", environment_overlays=False,
    )
    if match and duration:
        assert cmd[cmd.index("-t") + 1] == "73.310000"
    else:
        assert "-t" not in cmd
