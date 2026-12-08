"""Local manuscript ingestion for an explicitly unverified Story draft."""

from __future__ import annotations

import re
from typing import Any

from studio.story_schema import validate_story_document
from studio.summary_ingestion import ExtractedSource

ZONES = (
    "GREETING", "OPENING", "INTRODUCTION", "DEVELOPMENT",
    "CLIMAX", "FALLING", "ENDING", "FAREWELL",
)


def _units(text: str) -> list[str]:
    paragraphs = [" ".join(part.split()) for part in re.split(r"\n\s*\n", text) if part.strip()]
    if len(paragraphs) >= len(ZONES):
        return paragraphs
    return [
        " ".join(part.split())
        for part in re.split(r"(?<=[.!?…])\s+", " ".join(text.split()))
        if part.strip()
    ]


def build_story_draft_from_text(
    text: str,
    *,
    title: str,
    target_minutes: float = 5.0,
) -> dict[str, Any]:
    """Create a schema-valid narrator draft without claiming semantic validation."""
    if not title.strip():
        raise ValueError("Tiêu đề không được để trống")
    units = _units(text)
    if len(units) < len(ZONES):
        raise ValueError("Manuscript cần ít nhất 8 đoạn hoặc câu để ánh xạ đủ tám vùng truyện")
    buckets: list[list[str]] = [[] for _ in ZONES]
    for index, unit in enumerate(units):
        bucket = min(index * len(ZONES) // len(units), len(ZONES) - 1)
        buckets[bucket].append(unit)
    script: list[dict[str, Any]] = []
    outline = []
    for index, (zone, chunks) in enumerate(zip(ZONES, buckets), 1):
        scene_id = f"sc{index:03d}"
        content = " ".join(chunks)
        outline.append({
            "scene_id": scene_id,
            "summary": content[:240],
            "change": f"Hoàn thành phần {index} của manuscript nhập vào",
            "setup_or_payoff": None,
        })
        script.append({
            "id": f"s{index:04d}",
            "zone": zone,
            "scene_id": scene_id,
            "speaker": "narrator",
            "text": content,
            "emotion": "neutral",
            "speed": 1.0,
            "pause_ms": 500,
            "ambience": None,
        })
    word_count = sum(len(row["text"].split()) for row in script)
    document = {
        "schema_version": "4.1.3",
        "meta": {
            "title": title.strip(),
            "series": None,
            "episode": 1,
            "author": "Imported manuscript",
            "channel": "AI Story Studio",
            "profile": "ADULT_STANDARD",
            "age_band": "18+",
            "language": "vi",
            "genre": "MANUSCRIPT_DRAFT",
            "tone": "NEUTRAL",
            "target_minutes": float(target_minutes),
            "estimated_minutes": max(word_count / 150.0, 0.01),
            "timing_method": "WHITESPACE_RATE_V1",
            "tags": ["imported-draft"],
        },
        "characters": [{
            "character_id": "c001",
            "name": "Người kể chuyện",
            "age": None,
            "role": "Người dẫn chuyện bản nháp",
            "appearance": "Chưa xác định trong manuscript nhập vào",
            "personality": "Trung tính; cần biên tập",
            "voice_note": "Giọng đọc tạm thời; cần duyệt",
        }],
        "outline": outline,
        "script": script,
    }
    errors = validate_story_document(document)
    if errors:
        raise ValueError("Không thể tạo story draft: " + "; ".join(errors))
    return document


def build_story_draft_from_source(
    source: ExtractedSource,
    *,
    title: str,
    target_minutes: float = 5.0,
) -> dict[str, Any]:
    """Build a Story draft from locally extracted blocks without losing their order."""
    text = "\n\n".join(block.text for block in source.blocks)
    return build_story_draft_from_text(
        text,
        title=title,
        target_minutes=target_minutes,
    )


__all__ = ["build_story_draft_from_source", "build_story_draft_from_text"]
