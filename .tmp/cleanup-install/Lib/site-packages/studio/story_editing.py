"""Validated structured edits for an in-session Story draft."""

from __future__ import annotations

from copy import deepcopy
from typing import Any, Mapping

from studio.story_schema import validate_story_document

EDITABLE_META_FIELDS = {
    "title", "series", "episode", "author", "channel", "profile", "age_band",
    "language", "genre", "tone", "target_minutes", "tags",
}


def _validated(document: dict[str, Any]) -> dict[str, Any]:
    errors = validate_story_document(document)
    if errors:
        raise ValueError("; ".join(errors))
    return document


def update_story_meta(
    document: Mapping[str, Any], changes: Mapping[str, Any]
) -> dict[str, Any]:
    if not set(changes) <= EDITABLE_META_FIELDS:
        raise ValueError("Thay đổi metadata chứa trường không được phép")
    candidate = deepcopy(dict(document))
    meta = candidate.get("meta")
    if not isinstance(meta, dict):
        raise ValueError("story.meta không hợp lệ")
    meta.update(changes)
    return _validated(candidate)


def replace_story_rows(
    document: Mapping[str, Any], field: str, rows: list[Mapping[str, Any]]
) -> dict[str, Any]:
    if field not in {"characters", "outline"}:
        raise ValueError("Chỉ hỗ trợ bảng characters hoặc outline")
    candidate = deepcopy(dict(document))
    candidate[field] = [dict(row) for row in rows]
    return _validated(candidate)


__all__ = ["replace_story_rows", "update_story_meta"]
