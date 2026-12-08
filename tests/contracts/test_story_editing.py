from __future__ import annotations

import pytest

from studio.story_editing import replace_story_rows, update_story_meta
from studio.story_ingestion import build_story_draft_from_text


def _draft() -> dict:
    text = "\n\n".join(f"Đoạn {index}." for index in range(1, 9))
    return build_story_draft_from_text(text, title="Bản đầu")


def test_story_meta_edit_is_validated_and_does_not_mutate_source() -> None:
    source = _draft()

    updated = update_story_meta(source, {
        "title": "Bản mới",
        "target_minutes": 7.5,
        "tags": ["draft", "review"],
    })

    assert source["meta"]["title"] == "Bản đầu"
    assert updated["meta"]["title"] == "Bản mới"
    assert updated["meta"]["target_minutes"] == 7.5


def test_story_meta_edit_rejects_invalid_or_unknown_fields() -> None:
    with pytest.raises(ValueError, match="không được phép"):
        update_story_meta(_draft(), {"estimated_minutes": 999})
    with pytest.raises(ValueError, match="meta.tags"):
        update_story_meta(_draft(), {"tags": []})


def test_character_and_outline_tables_must_keep_cross_references_valid() -> None:
    source = _draft()
    characters = [dict(source["characters"][0], name="Người dẫn")]

    updated = replace_story_rows(source, "characters", characters)

    assert updated["characters"][0]["name"] == "Người dẫn"
    broken_outline = source["outline"][:-1]
    with pytest.raises(ValueError, match="không tồn tại|Mỗi outline"):
        replace_story_rows(source, "outline", broken_outline)


def test_structured_editor_rejects_script_table() -> None:
    with pytest.raises(ValueError, match="characters hoặc outline"):
        replace_story_rows(_draft(), "script", [])
