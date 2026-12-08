from __future__ import annotations

import copy

from studio.story_ingestion import build_story_draft_from_text
from studio.story_mapping import story_projection_mapping
from studio.story_projection_draft import (
    build_story_draft_projections,
    revalidate_story_draft_projections,
)


def _story() -> dict:
    return build_story_draft_from_text(
        " ".join(f"Đoạn nội dung thứ {index}." for index in range(1, 9)),
        title="Projection draft",
    )


def test_draft_projection_passes_image_and_video_target_validators() -> None:
    story = _story()

    result = build_story_draft_projections(story)

    assert result["status"] == "PASS"
    assert result["image_errors"] == []
    assert result["video_errors"] == []
    assert result["image_plan"]["prompt_version"] == "5.2.2"
    assert result["video_plan"]["source_mode"] == "STORY_ONLY"


def test_projection_preview_maps_every_script_to_image_and_video() -> None:
    story = _story()
    result = build_story_draft_projections(story)

    rows = story_projection_mapping(
        story, result["image_plan"], result["video_plan"]
    )

    assert len(rows) == len(story["script"])
    assert all(row["image_status"] == "LINKED" for row in rows)
    assert all(row["video_status"] == "LINKED" for row in rows)


def test_projection_becomes_stale_and_fails_binding_after_draft_edit() -> None:
    story = _story()
    result = build_story_draft_projections(story)
    changed = copy.deepcopy(story)
    changed["script"][0]["text"] = "Nội dung đã thay đổi sau projection."

    validation = revalidate_story_draft_projections(result, changed)

    assert validation["stale"] is True
    assert validation["status"] == "FAIL"
    assert any("source_story" in error for error in validation["image_errors"])


def test_invalid_story_draft_cannot_create_projection() -> None:
    story = _story()
    story["script"][0]["id"] = "broken"

    try:
        build_story_draft_projections(story)
    except ValueError as exc:
        assert "Story draft chưa hợp lệ" in str(exc)
    else:
        raise AssertionError("Draft sai schema phải bị từ chối")
