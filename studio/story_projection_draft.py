"""Deterministic image/video draft projections from an in-session Story document."""
from __future__ import annotations

import hashlib
import json
from typing import Any, Mapping

from studio.image_prompt_validation import validate_image_prompt_plan
from studio.story_schema import validate_story_document
from studio.video_prompt_v4 import validate_v5_plan

PROJECTION_PROMPT_VERSION = "5.2.2"


def story_draft_bytes(story: Mapping[str, Any]) -> bytes:
    return json.dumps(
        story, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def build_draft_image_plan(
    story: Mapping[str, Any], story_raw: bytes
) -> dict[str, Any]:
    script = [row for row in story["script"] if isinstance(row, Mapping)]
    by_scene: dict[str, list[Mapping[str, Any]]] = {}
    for row in script:
        by_scene.setdefault(str(row["scene_id"]), []).append(row)
    characters = [row for row in story["characters"] if isinstance(row, Mapping)]
    character_ids = {str(row["character_id"]) for row in characters}

    def asset(
        asset_id: str,
        basename: str,
        role: str,
        rows: list[Mapping[str, Any]],
        brief: str,
    ) -> dict[str, Any]:
        linked_characters = sorted({
            str(row["speaker"]) for row in rows if str(row.get("speaker")) in character_ids
        })
        excerpt = " ".join(str(row.get("text") or "") for row in rows)
        return {
            "asset_id": asset_id, "basename": basename, "role": role,
            "source_script_ids": [str(row["id"]) for row in rows],
            "character_ids": linked_characters, "brief": brief,
            "landscape_prompt": f"Cinematic landscape illustration, {brief}. Story context: {excerpt}",
            "portrait_prompt": f"Cinematic portrait illustration, {brief}. Story context: {excerpt}",
            "must_show": [], "must_avoid": ["watermark", "unreadable text"],
        }

    first, last = [script[0]], [script[-1]]
    assets = [
        asset("cover", "cover.png", "COVER", first, f"Bìa truyện {story['meta']['title']}"),
        asset("greeting", "greeting.png", "GREETING", first, "Khung chào mở đầu"),
    ]
    for index, outline in enumerate(story["outline"], 1):
        rows = by_scene[str(outline["scene_id"])]
        assets.append(asset(
            f"scene_{index:04d}", f"scene_{index:04d}.png", "SCENE", rows,
            str(outline["summary"]),
        ))
    assets.extend([
        asset("farewell", "farewell.png", "FAREWELL", last, "Khung kết thúc lời kể"),
        asset("outro", "outro.png", "OUTRO", last, f"Khung outro {story['meta']['title']}"),
    ])
    return {
        "image_prompt_version": "1.1", "prompt_version": PROJECTION_PROMPT_VERSION,
        "source_story": {"schema_version": "4.1.3", "sha256": hashlib.sha256(story_raw).hexdigest()},
        "image_mode": "SCENE",
        "prompt_encoding": {
            "standard": "T5-512", "tokenizer_id": "google/t5-v1_1-xxl",
            "max_tokens": 512, "count_scope": "RESOLVED_IMAGE_PROMPT",
            "overflow_policy": "REWRITE",
        },
        "style_lock": "Cinematic illustration; preserve character identity, setting and palette across assets.",
        "characters_prompt": "; ".join(
            f"{row['name']}: {row['appearance']}" for row in characters
        ) or "No visible named character required.",
        "character_locks": [{
            "character_id": row["character_id"],
            "description_lock": f"{row['name']}: {row['appearance']}",
            "planned_reference_path": None,
        } for row in characters],
        "assets": assets,
        "limitations": [
            "Projection nháp deterministic; prompt hình ảnh cần biên tập mỹ thuật trước khi render."
        ],
    }


def build_draft_video_plan(story: Mapping[str, Any]) -> dict[str, Any]:
    clips = []
    for index, row in enumerate(story["script"], 1):
        text = str(row["text"])
        seconds = max(round(len(text.split()) / 150 * 60, 3), 0.5)
        clips.append({
            "clip_id": f"clip_{index:04d}",
            "source_spans": [{"script_id": row["id"], "start_char": 0, "end_char": len(text)}],
            "estimated_seconds": seconds, "aspect_ratio": "16:9", "reference_paths": [],
            "prompt": f"Scene {row['scene_id']}, {row['zone']}: visualize exactly this beat — {text}",
            "narration": text, "audio_note": f"Speaker {row['speaker']}; emotion {row['emotion']}",
            "transition": "CUT",
        })
    return {
        "schema_version": "4.1.3", "source_mode": "STORY_ONLY", "target_model": None,
        "coverage": "FULL_STORY", "timing_basis": "ESTIMATED",
        "timing_config": {
            "method_id": "WHITESPACE_RATE_V1", "rate_per_minute": 150,
            "evidence_locator": None,
        },
        "clips": clips,
        "limitations": [
            "Timing chỉ ước tính; continuity và tính khả thi hình ảnh cần review trước khi render."
        ],
    }


def build_story_draft_projections(story: Mapping[str, Any]) -> dict[str, Any]:
    story_errors = validate_story_document(story)
    if story_errors:
        raise ValueError("Story draft chưa hợp lệ: " + "; ".join(story_errors))
    raw = story_draft_bytes(story)
    image = build_draft_image_plan(story, raw)
    video = build_draft_video_plan(story)
    image_errors = validate_image_prompt_plan(
        image, story, raw, expected_prompt_version=PROJECTION_PROMPT_VERSION
    )
    video_result = validate_v5_plan(video, members={"story.json": raw})
    return {
        "story_sha256": hashlib.sha256(raw).hexdigest(),
        "story_bytes": raw,
        "image_plan": image,
        "video_plan": video,
        "image_errors": image_errors,
        "video_errors": list(video_result["errors"]),
        "video_preview": list(video_result["clips"]),
        "status": "PASS" if not image_errors and not video_result["errors"] else "FAIL",
    }


def revalidate_story_draft_projections(
    result: Mapping[str, Any], story: Mapping[str, Any]
) -> dict[str, Any]:
    raw = story_draft_bytes(story)
    image = result.get("image_plan")
    video = result.get("video_plan")
    if not isinstance(image, Mapping) or not isinstance(video, Mapping):
        return {"image_errors": ["Thiếu image plan"], "video_errors": ["Thiếu video plan"], "status": "FAIL", "stale": True}
    image_errors = validate_image_prompt_plan(
        image, story, raw, expected_prompt_version=PROJECTION_PROMPT_VERSION
    )
    video_result = validate_v5_plan(video, members={"story.json": raw})
    stale = result.get("story_sha256") != hashlib.sha256(raw).hexdigest()
    return {
        "image_errors": image_errors, "video_errors": list(video_result["errors"]),
        "video_preview": list(video_result["clips"]),
        "status": "PASS" if not image_errors and not video_result["errors"] else "FAIL",
        "stale": stale,
    }


__all__ = [
    "build_draft_image_plan", "build_draft_video_plan", "build_story_draft_projections",
    "revalidate_story_draft_projections", "story_draft_bytes",
]
