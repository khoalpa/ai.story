import wave
from pathlib import Path

from studio.summary_media_review import summary_media_review


def _wav(path: Path, seconds: int = 10) -> None:
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(2)
        audio.setsampwidth(2)
        audio.setframerate(48_000)
        audio.writeframes(b"\0\0\0\0" * 48_000 * seconds)


def _probe(path: Path, _executable: str) -> dict:
    if path.suffix == ".mp4":
        return {
            "format": {"duration": "10.4"},
            "streams": [
                {"codec_type": "video", "codec_name": "h264", "width": 1920,
                 "height": 1080, "avg_frame_rate": "30000/1001"},
                {"codec_type": "audio", "codec_name": "aac", "channels": 2,
                 "channel_layout": "stereo", "sample_rate": "48000"},
            ],
        }
    return {
        "format": {"duration": "10.0"},
        "streams": [{"codec_type": "audio", "codec_name": "pcm_s16le", "channels": 2,
                     "channel_layout": "stereo", "sample_rate": "48000"}],
    }


def test_media_review_exposes_probe_details_and_duration_parity(tmp_path: Path) -> None:
    _wav(tmp_path / "narration.wav")
    (tmp_path / "captions.srt").write_text(
        "1\n00:00:00,000 --> 00:00:10,200\nXin chào\n", encoding="utf-8"
    )
    (tmp_path / "summary.mp4").write_bytes(b"video")

    review = summary_media_review(tmp_path, ffprobe_exe="ffprobe", probe=_probe)

    video = next(row for row in review["assets"] if row["kind"] == "VIDEO")
    audio = next(row for row in review["assets"] if row["kind"] == "AUDIO")
    assert video["video_codec"] == "h264"
    assert video["audio_codec"] == "aac"
    assert video["resolution"] == "1920×1080"
    assert round(video["frame_rate"], 3) == 29.97
    assert audio["channels"] == 2
    assert audio["sample_rate"] == 48_000
    assert len(review["parity"]) == 3
    assert all(row["status"] == "PASS" for row in review["parity"])


def test_media_review_flags_large_duration_drift(tmp_path: Path) -> None:
    _wav(tmp_path / "narration.wav")
    (tmp_path / "captions.vtt").write_text(
        "WEBVTT\n\n00:00:00.000 --> 00:00:15.000\nXin chào\n", encoding="utf-8"
    )

    review = summary_media_review(tmp_path, ffprobe_exe="ffprobe", probe=_probe)

    assert review["status"] == "FAIL"
    assert review["parity"][0]["status"] == "FAIL"
    assert review["parity"][0]["delta_seconds"] == 5.0
