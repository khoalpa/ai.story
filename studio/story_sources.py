"""Editable, traceable source grounding for documentary and adapted Story drafts."""
from __future__ import annotations

import json
import re
from copy import deepcopy
from pathlib import Path
from typing import Any, Mapping

from studio.summary_ingestion import ExtractedSource

GROUNDING_TYPES = ("FACT", "INFERENCE", "FICTIONALIZATION")
CITATION_STYLES = ("MARKDOWN", "APA", "MLA", "CHICAGO", "BIBTEX")
SOURCE_FIELDS = {"source_id", "name", "title", "authors", "published_at", "publisher", "url", "mime_type", "size_bytes", "sha256", "extraction_method"}
LOCATOR_FIELDS = {"locator_id", "source_id", "kind", "label", "page", "section", "timestamp_start_ms", "timestamp_end_ms"}
EXCERPT_FIELDS = {"excerpt_id", "locator_id", "text", "status", "grounding_type", "script_ids"}


def _script_rows(story: Mapping[str, Any] | None) -> list[Mapping[str, Any]]:
    rows = story.get("script") if isinstance(story, Mapping) else None
    return [row for row in rows if isinstance(row, Mapping)] if isinstance(rows, list) else []


def build_story_source_record(source: ExtractedSource, story: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Preserve provenance and bind imported script text back to source locators."""
    locators = [{
        "locator_id": f"loc_{index:04d}", "source_id": "src_001", "kind": block.kind,
        "label": block.label, "page": block.page, "section": block.section,
        "timestamp_start_ms": block.timestamp_start_ms, "timestamp_end_ms": block.timestamp_end_ms,
    } for index, block in enumerate(source.blocks, 1)]
    script = _script_rows(story)
    excerpts = []
    if script:
        for index, row in enumerate(script, 1):
            locator_index = min((index - 1) * len(locators) // len(script), len(locators) - 1)
            excerpts.append({
                "excerpt_id": f"excerpt_{index:04d}", "locator_id": locators[locator_index]["locator_id"],
                "text": str(row.get("text") or ""), "status": "SOURCE_EXCERPT_NOT_FACT_CHECKED",
                "grounding_type": "FACT", "script_ids": [str(row.get("id"))],
            })
    else:
        excerpts = [{
            "excerpt_id": f"excerpt_{index:04d}", "locator_id": f"loc_{index:04d}",
            "text": block.text, "status": "SOURCE_EXCERPT_NOT_FACT_CHECKED",
            "grounding_type": "FACT", "script_ids": [],
        } for index, block in enumerate(source.blocks, 1)]
    record = {
        "schema_version": "1.1.0",
        "source": {
            "source_id": "src_001", "name": source.name, "title": Path(source.name).stem,
            "authors": [], "published_at": None, "publisher": None, "url": None,
            "mime_type": source.mime_type, "size_bytes": source.size_bytes,
            "sha256": source.sha256, "extraction_method": source.extraction_method,
        },
        "locators": locators, "excerpts": excerpts,
        "limitations": [
            "FACT nghĩa là được liên kết với trích đoạn nguồn, không phải fact-check độc lập.",
            "INFERENCE và FICTIONALIZATION phải được công bố; sidecar không cấp publish status.",
        ],
    }
    validate_story_source_record(record, story)
    return record


def validate_story_source_record(value: Mapping[str, Any], story: Mapping[str, Any] | None = None) -> None:
    if set(value) != {"schema_version", "source", "locators", "excerpts", "limitations"} or value.get("schema_version") != "1.1.0":
        raise ValueError("story_sources.json không đúng closed schema 1.1.0")
    source = value.get("source")
    if not isinstance(source, Mapping) or set(source) != SOURCE_FIELDS:
        raise ValueError("story_sources.source không đúng closed schema")
    if source.get("source_id") != "src_001" or not isinstance(source.get("name"), str):
        raise ValueError("story_sources.source không hợp lệ")
    if not isinstance(source.get("authors"), list) or not all(isinstance(item, str) and item.strip() for item in source["authors"]):
        raise ValueError("story_sources.source.authors không hợp lệ")
    if not isinstance(source.get("sha256"), str) or re.fullmatch(r"[0-9a-f]{64}", source["sha256"]) is None:
        raise ValueError("story_sources.source.sha256 không hợp lệ")
    for field in ("name", "title", "mime_type", "extraction_method"):
        if not isinstance(source.get(field), str) or not source[field].strip():
            raise ValueError(f"story_sources.source.{field} không hợp lệ")
    for field in ("published_at", "publisher", "url"):
        if source.get(field) is not None and (
            not isinstance(source[field], str) or not source[field].strip()
        ):
            raise ValueError(f"story_sources.source.{field} không hợp lệ")
    if type(source.get("size_bytes")) is not int or source["size_bytes"] <= 0:
        raise ValueError("story_sources.source.size_bytes không hợp lệ")
    locators, excerpts = value.get("locators"), value.get("excerpts")
    if not isinstance(locators, list) or not locators:
        raise ValueError("story_sources.locators phải là array không rỗng")
    locator_ids: set[str] = set()
    for row in locators:
        if not isinstance(row, Mapping) or set(row) != LOCATOR_FIELDS:
            raise ValueError("story_sources.locators không đúng closed schema")
        locator_id = row.get("locator_id")
        if not isinstance(locator_id, str) or locator_id in locator_ids or row.get("source_id") != "src_001":
            raise ValueError("story_sources locator ID không hợp lệ hoặc trùng")
        if not isinstance(row.get("kind"), str) or not isinstance(row.get("label"), str):
            raise ValueError("story_sources locator kind/label không hợp lệ")
        if row.get("page") is not None and (
            type(row["page"]) is not int or row["page"] < 1
        ):
            raise ValueError("story_sources locator page không hợp lệ")
        start, end = row.get("timestamp_start_ms"), row.get("timestamp_end_ms")
        if (start is None) != (end is None) or (
            start is not None
            and (type(start) is not int or type(end) is not int or start < 0 or start >= end)
        ):
            raise ValueError("story_sources locator timestamp không hợp lệ")
        locator_ids.add(locator_id)
    if not isinstance(excerpts, list) or not excerpts:
        raise ValueError("story_sources.excerpts phải là array không rỗng")
    known_script_ids = {str(row.get("id")) for row in _script_rows(story) if isinstance(row.get("id"), str)}
    excerpt_ids: set[str] = set()
    for row in excerpts:
        links = row.get("script_ids") if isinstance(row, Mapping) else None
        if (
            not isinstance(row, Mapping) or set(row) != EXCERPT_FIELDS
            or not isinstance(row.get("excerpt_id"), str) or row["excerpt_id"] in excerpt_ids
            or row.get("locator_id") not in locator_ids
            or not isinstance(row.get("text"), str) or not row["text"].strip()
            or row.get("status") != "SOURCE_EXCERPT_NOT_FACT_CHECKED"
            or row.get("grounding_type") not in GROUNDING_TYPES
            or not isinstance(links, list) or not all(isinstance(item, str) for item in links)
            or len(links) != len(set(links))
            or (story is not None and not set(links) <= known_script_ids)
        ):
            raise ValueError("story_sources.excerpts không hợp lệ")
        excerpt_ids.add(row["excerpt_id"])
    if not isinstance(value.get("limitations"), list) or not value["limitations"]:
        raise ValueError("story_sources.limitations phải là array không rỗng")


def update_story_source(value: Mapping[str, Any], changes: Mapping[str, Any], story: Mapping[str, Any] | None = None) -> dict[str, Any]:
    if not set(changes) <= {"title", "authors", "published_at", "publisher", "url"}:
        raise ValueError("Source metadata chứa trường không được phép")
    candidate = deepcopy(dict(value))
    candidate["source"].update(changes)
    validate_story_source_record(candidate, story)
    return candidate


def replace_story_source_rows(value: Mapping[str, Any], field: str, rows: list[Mapping[str, Any]], story: Mapping[str, Any] | None = None) -> dict[str, Any]:
    if field not in {"locators", "excerpts"}:
        raise ValueError("Chỉ hỗ trợ locators hoặc excerpts")
    candidate = deepcopy(dict(value))
    candidate[field] = [dict(row) for row in rows]
    validate_story_source_record(candidate, story)
    return candidate


def story_grounding_audit(story: Mapping[str, Any], value: Mapping[str, Any]) -> list[dict[str, Any]]:
    validate_story_source_record(value, story)
    links: dict[str, list[Mapping[str, Any]]] = {}
    for excerpt in value["excerpts"]:
        for script_id in excerpt["script_ids"]:
            links.setdefault(script_id, []).append(excerpt)
    rows = []
    for script in _script_rows(story):
        script_id, grounded = str(script.get("id")), links.get(str(script.get("id")), [])
        types = sorted({str(item["grounding_type"]) for item in grounded})
        script_text = " ".join(str(script.get("text") or "").casefold().split())
        factual = [item for item in grounded if item["grounding_type"] == "FACT"]
        factual_match = any(
            script_text in " ".join(str(item["text"]).casefold().split())
            or " ".join(str(item["text"]).casefold().split()) in script_text
            for item in factual
        )
        status = (
            "UNSUPPORTED" if not grounded
            else "SOURCE_TEXT_MISMATCH" if factual and not factual_match
            else "FICTIONALIZED" if set(types) == {"FICTIONALIZATION"}
            else "INFERENCE_DISCLOSED" if "INFERENCE" in types and "FACT" not in types
            else "GROUNDED"
        )
        rows.append({
            "script_id": script_id, "scene_id": script.get("scene_id"), "text": script.get("text"),
            "status": status, "grounding_types": types,
            "excerpt_ids": [str(item["excerpt_id"]) for item in grounded],
        })
    return rows


def export_story_citation(value: Mapping[str, Any], style: str) -> str:
    validate_story_source_record(value)
    style = style.upper()
    if style not in CITATION_STYLES:
        raise ValueError("Citation style không được hỗ trợ")
    source = value["source"]
    authors = ", ".join(source["authors"]) or "Không rõ tác giả"
    title, year = source["title"] or source["name"], source["published_at"] or "n.d."
    publisher = source["publisher"] or "Không rõ nhà xuất bản"
    url = source["url"] or f"source:{source['sha256']}"
    if style == "MARKDOWN":
        return f"[{title}]({url}) — {authors}."
    if style == "APA":
        return f"{authors}. ({year}). *{title}*. {publisher}. {url}"
    if style == "MLA":
        return f'{authors}. "{title}." {publisher}, {year}. {url}.'
    if style == "CHICAGO":
        return f'{authors}. *{title}*. {publisher}, {year}. {url}.'
    key = re.sub(r"[^A-Za-z0-9]+", "", source["authors"][0] if source["authors"] else Path(source["name"]).stem) or "source"
    return f"@misc{{{key},\n  author = {{{authors}}},\n  title = {{{title}}},\n  year = {{{year}}},\n  publisher = {{{publisher}}},\n  url = {{{url}}}\n}}"


def story_source_bytes(value: Mapping[str, Any]) -> bytes:
    validate_story_source_record(value)
    return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")


__all__ = ["CITATION_STYLES", "GROUNDING_TYPES", "build_story_source_record", "export_story_citation", "replace_story_source_rows", "story_grounding_audit", "story_source_bytes", "update_story_source", "validate_story_source_record"]
