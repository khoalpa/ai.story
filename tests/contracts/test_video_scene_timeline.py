from __future__ import annotations

import json
from hashlib import sha256
from pathlib import Path

import pytest

from video.scene_timeline import (
    build_scene_segments,
    build_story_scene_timeline,
    resolve_slideshow_timeline_mode,
)
from video.validation import collect_scene_images


def _write_fixture(root: Path, *, mode: str = "SCENE") -> tuple[Path, Path, Path, Path]:
    story = root / "story.json"
    plan = root / "visual_plan.json"
    subtitle = root / "story.srt"
    scenes = root / "landscape"
    scenes.mkdir()
    story.write_text(
        json.dumps({"script": [
            {"zone": "OPENING", "text": "First scene."},
            {"zone": "DEVELOPMENT", "text": "Second scene."},
        ]}),
        encoding="utf-8",
    )
    plan.write_text(
        json.dumps({
            "resolved_mode": mode,
            "assets": [
                {"basename": "cover.png", "role": "COVER"},
                {"basename": "scene_0001.png", "role": "SCENE", "zone": "OPENING", "script_item_start": 0, "script_item_end": 0},
                {"basename": "scene_0002.png", "role": "SCENE", "zone": "DEVELOPMENT", "script_item_start": 1, "script_item_end": 1},
            ],
        }),
        encoding="utf-8",
    )
    subtitle.write_text(
        "1\n00:00:00,000 --> 00:00:02,000\nFirst scene.\n\n"
        "2\n00:00:02,000 --> 00:00:05,000\nSecond scene.\n",
        encoding="utf-8",
    )
    (scenes / "scene_0001.png").write_bytes(b"scene-one")
    (scenes / "scene_0002.png").write_bytes(b"scene-two")
    return story, plan, subtitle, scenes


def test_scene_images_are_current_assets_not_removed_legacy_files(tmp_path: Path) -> None:
    _, _, _, scenes = _write_fixture(tmp_path)
    (scenes / "scene.png").write_bytes(b"legacy")

    assert [path.name for path in collect_scene_images(scenes)] == [
        "scene_0001.png",
        "scene_0002.png",
    ]


def test_build_scene_segments_uses_visual_plan_script_spans(tmp_path: Path) -> None:
    story, plan, subtitle, scenes = _write_fixture(tmp_path)

    segments = build_scene_segments(
        timeline_json=story,
        visual_plan_json=plan,
        subtitle=subtitle,
        scenes_dir=scenes,
    )

    assert [(item.image.name, item.start, item.end) for item in segments] == [
        ("scene_0001.png", 0.0, 2.0),
        ("scene_0002.png", 2.0, 5.0),
    ]


def test_scene_timeline_rejects_zone_visual_plan(tmp_path: Path) -> None:
    story, plan, subtitle, scenes = _write_fixture(tmp_path, mode="ZONE")

    with pytest.raises(ValueError, match="mode SCENE"):
        build_scene_segments(
            timeline_json=story,
            visual_plan_json=plan,
            subtitle=subtitle,
            scenes_dir=scenes,
        )


def test_auto_timeline_uses_scene_plan_and_otherwise_preserves_fixed_mode(tmp_path: Path) -> None:
    _, plan, _, _ = _write_fixture(tmp_path)

    assert resolve_slideshow_timeline_mode("auto", plan) == "scene"
    assert resolve_slideshow_timeline_mode("auto", None) == "fixed"


def test_numbered_images_follow_srt_and_outro_uses_audio_tail(tmp_path: Path) -> None:
    _, _, subtitle, scenes = _write_fixture(tmp_path)
    for number in (1, 2):
        (scenes / f"scene_{number:04d}.png").rename(scenes / f"s{number:02d}.png")
    subtitle.write_text(
        "1\n00:00:09,000 --> 00:00:28,960\nFirst scene.\n\n"
        "2\n00:00:29,690 --> 00:00:49,650\nSecond scene.\n",
        encoding="utf-8",
    )

    def build(audio_duration: float):
        return build_story_scene_timeline(
            timeline_json=None, visual_plan_json=None, subtitle=subtitle,
            scenes_dir=scenes, cover=scenes / "cover.png", cover_duration=9,
            outro=scenes / "outro.png", outro_duration=9, audio_duration=audio_duration,
        )

    assert [(item.image.name, item.start, item.end) for item in build(53)] == [
        ("cover.png", 0, 9),
        ("s01.png", 9, 29.69),
        ("s02.png", 29.69, 49.65),
        ("outro.png", 49.65, 58.65),
    ]
    assert build(65)[-1].start == 56
    subtitle.with_suffix(".audio_quality.json").write_text(
        '{"duration":{"output_seconds":65},"mix":{"intro_seconds":9,"outro_seconds":15.35}}',
        encoding="utf-8",
    )
    assert (build(65)[-1].start, build(65)[-1].end) == (49.65, 65)
    assert build(66)[-1].start == 57
    (scenes / "s02.png").rename(scenes / "s03.png")
    with pytest.raises(ValueError, match="contiguous scene numbers"):
        build(53)


def test_visual_plan_can_reference_existing_scene_names(tmp_path: Path) -> None:
    story, plan, subtitle, scenes = _write_fixture(tmp_path)
    (scenes / "scene_0001.png").rename(scenes / "s01.png")
    plan.write_text(plan.read_text(encoding="utf-8").replace("scene_0001.png", "s01.png"), encoding="utf-8")
    segments = build_scene_segments(
        timeline_json=story, visual_plan_json=plan, subtitle=subtitle, scenes_dir=scenes,
    )
    assert segments[0].image.name == "s01.png"


def test_scene_preview_reports_missing_srt_instead_of_using_fixed_timing(tmp_path: Path) -> None:
    from video.gui.media_preview import _build_test_slideshow_segments

    _, _, _, scenes = _write_fixture(tmp_path)
    segments, error = _build_test_slideshow_segments(
        {"scenes_dir": scenes}, {"slideshow_timeline_mode": "scene"},
    )
    assert segments == []
    assert error and "subtitle .srt" in error


def test_scene_preview_uses_numbered_images_when_detected_plan_has_no_story(tmp_path: Path) -> None:
    from video.gui.media_preview import _build_test_slideshow_segments

    story, plan, subtitle, scenes = _write_fixture(tmp_path)
    story.unlink()
    for number in (1, 2):
        (scenes / f"scene_{number:04d}.png").rename(scenes / f"s{number:02d}.png")
    segments, error = _build_test_slideshow_segments(
        {"scenes_dir": scenes, "story_json": story, "visual_plan_json": plan, "subtitle": subtitle},
        {"slideshow_timeline_mode": "scene"},
    )
    assert error is None
    assert [(segment.image.name, segment.start) for segment in segments] == [
        ("s01.png", 0.0), ("s02.png", 2.0),
    ]


@pytest.mark.parametrize("version", ["1.1.1", "1.1.6"])
def test_unified_summary_scene_spans_can_cover_multiple_srt_cues(tmp_path: Path, version: str) -> None:
    from video.environment_overlays import build_environment_segments
    from video.gui.tabs import _autodetect_story_json

    (tmp_path / "package.json").write_text("{}", encoding="utf-8")
    content = tmp_path / "content.json"
    content.write_text('{"package_type":"SUMMARY","sections":[]}', encoding="utf-8")
    narration = "Kim Thiền. Xuống trần.\nĐường Tăng."
    raw = narration.encode("utf-8")
    (tmp_path / "narration.txt").write_bytes(raw)
    boundary = narration.index("Đường")
    plan = tmp_path / "visual_plan.json"
    plan.write_text(json.dumps({
        "prompt_version": version,
        "narration_sha256": sha256(raw).hexdigest(),
        "scenes": [
            {"scene_id": "s01", "narration_start": 0, "narration_end": boundary},
            {"scene_id": "s02", "narration_start": boundary, "narration_end": len(narration)},
        ],
    }), encoding="utf-8")
    for name in ("s01.png", "s02.png"):
        (tmp_path / name).touch()
    subtitle = tmp_path / "story.srt"
    srt = (
        "1\n00:00:00,250 --> 00:00:00,900\nKim Thiền\n\n"
        "2\n00:00:01,000 --> 00:00:01,500\nXuống trần.\n\n"
        "3\n00:00:02,125 --> 00:00:03,000\nĐường Tăng.\n"
    )
    subtitle.write_text(srt, encoding="utf-8")

    from video.scene_timeline import discover_scene_inputs

    audio = tmp_path / "story.wav"
    assert discover_scene_inputs(audio, None, None) == (content, plan)
    assert _autodetect_story_json({"input_root": tmp_path / "other"}, audio) == content
    assert _autodetect_story_json({"input_root": tmp_path}, None) == content
    assert resolve_slideshow_timeline_mode("auto", plan) == "scene"
    assert build_environment_segments(timeline_json=content, subtitle=subtitle) == []

    def build():
        return build_scene_segments(
            timeline_json=content, visual_plan_json=plan, subtitle=subtitle,
            scenes_dir=tmp_path, start_at_zero=False,
        )

    assert [(item.image.name, item.start, item.end) for item in build()] == [
        ("s01.png", 0.25, 2.125), ("s02.png", 2.125, 3.0),
    ]
    subtitle.write_text(srt.replace("Đường Tăng.", "Wrong cue."), encoding="utf-8")
    with pytest.raises(ValueError, match="cảnh s02 với đoạn SRT số 3"):
        build()


@pytest.mark.parametrize("missing", ["content.json", "visual_plan.json", "narration.txt"])
def test_missing_summary_inputs_report_filename(tmp_path: Path, missing: str) -> None:
    content = tmp_path / "content.json"
    content.touch()
    plan = tmp_path / "visual_plan.json"
    plan.write_text('{"scenes": [], "narration_sha256": "abc"}', encoding="utf-8")
    (tmp_path / "narration.txt").touch()
    (tmp_path / missing).unlink()
    subtitle = tmp_path / "story.srt"
    subtitle.write_text("1\n00:00:00,100 --> 00:00:01,000\nTest\n", encoding="utf-8")
    with pytest.raises(ValueError, match=missing):
        build_story_scene_timeline(
            timeline_json=content, visual_plan_json=plan, subtitle=subtitle, scenes_dir=tmp_path,
            cover=None, cover_duration=0, outro=None, outro_duration=0, audio_duration=1,
        )
