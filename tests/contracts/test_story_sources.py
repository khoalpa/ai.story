from __future__ import annotations

import json

import pytest

from studio.story_ingestion import build_story_draft_from_source
from studio.story_sources import (
    CITATION_STYLES,
    build_story_source_record,
    export_story_citation,
    replace_story_source_rows,
    story_grounding_audit,
    story_source_bytes,
    update_story_source,
    validate_story_source_record,
)
from studio.summary_ingestion import extract_source


def _grounded() -> tuple[dict, dict]:
    source = extract_source(
        "manuscript.md",
        " ".join(f"Đoạn nguồn thứ {index}." for index in range(1, 9)).encode("utf-8"),
    )
    story = build_story_draft_from_source(source, title="Tư liệu")
    return story, build_story_source_record(source, story)


def test_sidecar_links_each_imported_script_to_locator_and_excerpt() -> None:
    story, record = _grounded()

    validate_story_source_record(record, story)

    assert record["schema_version"] == "1.1.0"
    assert len(record["excerpts"]) == len(story["script"])
    assert record["excerpts"][0]["script_ids"] == ["s0001"]
    assert record["excerpts"][0]["grounding_type"] == "FACT"
    assert json.loads(story_source_bytes(record))["source"]["sha256"]


def test_sidecar_rejects_unknown_script_or_locator_reference() -> None:
    story, record = _grounded()
    record["excerpts"][0]["locator_id"] = "loc_missing"
    with pytest.raises(ValueError, match="excerpts"):
        validate_story_source_record(record, story)

    story, record = _grounded()
    record["excerpts"][0]["script_ids"] = ["s9999"]
    with pytest.raises(ValueError, match="excerpts"):
        validate_story_source_record(record, story)


def test_grounding_audit_reports_unsupported_inference_and_fictionalization() -> None:
    story, record = _grounded()
    record["excerpts"][0]["grounding_type"] = "INFERENCE"
    record["excerpts"][1]["grounding_type"] = "FICTIONALIZATION"
    record["excerpts"][2]["script_ids"] = []

    audit = story_grounding_audit(story, record)

    assert audit[0]["status"] == "INFERENCE_DISCLOSED"
    assert audit[1]["status"] == "FICTIONALIZED"
    assert audit[2]["status"] == "UNSUPPORTED"
    assert audit[3]["status"] == "GROUNDED"


def test_fact_link_with_changed_script_text_is_not_treated_as_grounded() -> None:
    story, record = _grounded()
    story["script"][0]["text"] = "Một khẳng định mới không có trong trích đoạn."

    audit = story_grounding_audit(story, record)

    assert audit[0]["status"] == "SOURCE_TEXT_MISMATCH"


def test_source_locator_and_excerpt_editors_validate_closed_schema() -> None:
    story, record = _grounded()
    updated = update_story_source(
        record,
        {"title": "Nguồn đã sửa", "authors": ["Tác giả A"], "publisher": "NXB", "published_at": "2026", "url": "https://example.test"},
        story,
    )
    assert updated["source"]["authors"] == ["Tác giả A"]
    excerpt_rows = [dict(row) for row in updated["excerpts"]]
    excerpt_rows[0]["grounding_type"] = "INFERENCE"
    updated = replace_story_source_rows(updated, "excerpts", excerpt_rows, story)
    assert updated["excerpts"][0]["grounding_type"] == "INFERENCE"
    with pytest.raises(ValueError, match="locators hoặc excerpts"):
        replace_story_source_rows(updated, "claims", [], story)


def test_all_citation_styles_are_exported_from_source_metadata() -> None:
    story, record = _grounded()
    record = update_story_source(
        record,
        {"title": "Tài liệu", "authors": ["Nguyễn Văn A"], "publisher": "NXB Mẫu", "published_at": "2026", "url": "https://example.test/source"},
        story,
    )

    citations = {style: export_story_citation(record, style) for style in CITATION_STYLES}

    assert citations["MARKDOWN"].startswith("[Tài liệu](https://")
    assert "(2026)" in citations["APA"]
    assert '"Tài liệu."' in citations["MLA"]
    assert "*Tài liệu*" in citations["CHICAGO"]
    assert citations["BIBTEX"].startswith("@misc{")
