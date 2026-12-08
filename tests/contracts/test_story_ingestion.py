from __future__ import annotations

import pytest

from studio.story_ingestion import (
    build_story_draft_from_source,
    build_story_draft_from_text,
)
from studio.story_schema import validate_story_document
from studio.summary_ingestion import extract_source


def test_manuscript_ingestion_builds_explicitly_unverified_story_draft() -> None:
    text = "\n\n".join(f"Đoạn nội dung thứ {index}." for index in range(1, 9))

    draft = build_story_draft_from_text(text, title="Bản thảo")

    assert validate_story_document(draft) == []
    assert draft["meta"]["genre"] == "MANUSCRIPT_DRAFT"
    assert draft["meta"]["tags"] == ["imported-draft"]
    assert len(draft["outline"]) == 8
    assert len(draft["script"]) == 8
    assert [row["zone"] for row in draft["script"]] == [
        "GREETING", "OPENING", "INTRODUCTION", "DEVELOPMENT",
        "CLIMAX", "FALLING", "ENDING", "FAREWELL",
    ]


def test_manuscript_ingestion_distributes_more_than_eight_units_without_loss() -> None:
    units = [f"Câu số {index}." for index in range(1, 17)]

    draft = build_story_draft_from_text(" ".join(units), title="Nhiều câu")

    combined = " ".join(row["text"] for row in draft["script"])
    assert all(unit in combined for unit in units)
    assert all(row["text"] for row in draft["script"])


def test_manuscript_ingestion_rejects_content_too_short_for_eight_zones() -> None:
    with pytest.raises(ValueError, match="ít nhất 8"):
        build_story_draft_from_text("Một câu. Hai câu.", title="Ngắn")


def test_story_draft_accepts_locally_extracted_subtitle_source() -> None:
    cues = "\n\n".join(
        f"{index}\n00:00:{index:02d},000 --> 00:00:{index:02d},900\nNội dung cue {index}."
        for index in range(1, 9)
    )
    source = extract_source("episode.srt", cues.encode("utf-8"))

    draft = build_story_draft_from_source(source, title="Transcript")

    assert validate_story_document(draft) == []
    assert source.extraction_method == "SUBTITLE_CUES"
    assert draft["script"][0]["text"] == "Nội dung cue 1."
    assert draft["script"][-1]["text"] == "Nội dung cue 8."
