"""Cross-artifact mapping preview for Story Studio."""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Mapping, Sequence

STORY_DEPENDENCIES = {
    "meta": (
        "validation_report.json",
        "workflow_manifest.json",
        "audio metadata",
        "video_prompts.json",
        "video output",
    ),
    "script": (
        "validation_report.json",
        "image_prompts.json",
        "visual_plan.json",
        "audio",
        "subtitle",
        "video_prompts.json",
        "video output",
    ),
    "character": (
        "validation_report.json",
        "visual_bible.json",
        "character image pack",
        "image_prompts.json",
        "visual_plan.json",
        "video_prompts.json",
        "video output",
    ),
    "outline": (
        "validation_report.json",
        "image_prompts.json",
        "visual_plan.json",
        "video_prompts.json",
        "video output",
    ),
    "visual": ("rendered images", "video_prompts.json", "video output"),
}


def story_affected_artifacts(changes: list[str] | tuple[str, ...]) -> list[str]:
    """Return deterministic downstream invalidation for Story canonical edits."""
    affected: list[str] = []
    for change in changes:
        for artifact in STORY_DEPENDENCIES.get(change, ()):
            if artifact not in affected:
                affected.append(artifact)
    return affected


def story_projection_mapping(
    story: Mapping[str, Any],
    image_plan: Mapping[str, Any] | None = None,
    video_plan: Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Map every canonical script item to its scene, image assets and video clips."""
    script = story.get("script")
    if not isinstance(script, list):
        return []
    images: dict[str, list[str]] = defaultdict(list)
    for asset in (image_plan or {}).get("assets", []):
        if not isinstance(asset, Mapping):
            continue
        label = str(asset.get("asset_id") or asset.get("basename") or "UNKNOWN")
        for script_id in asset.get("source_script_ids", []):
            if isinstance(script_id, str):
                images[script_id].append(label)

    clips: dict[int, list[str]] = defaultdict(list)
    script_index = {
        str(row.get("id")): index for index, row in enumerate(script)
        if isinstance(row, Mapping) and row.get("id")
    }
    for position, clip in enumerate((video_plan or {}).get("clips", []), 1):
        if not isinstance(clip, Mapping):
            continue
        label = str(clip.get("clip_id") or f"clip_{position:04d}")
        source = clip.get("source_script")
        if isinstance(source, Mapping):
            start = source.get("start_item_index")
            end = source.get("end_item_index")
            if type(start) is int and type(end) is int and 0 <= start <= end:
                for index in range(start, min(end + 1, len(script))):
                    clips[index].append(label)
        for span in clip.get("source_spans", []):
            if not isinstance(span, Mapping):
                continue
            span_script_id = span.get("script_id")
            if isinstance(span_script_id, str) and span_script_id in script_index:
                clips[script_index[span_script_id]].append(label)
                continue
            start = span.get("start_item_index", span.get("start"))
            end = span.get("end_item_index", span.get("end", start))
            if type(start) is int and type(end) is int and 0 <= start <= end:
                for index in range(start, min(end + 1, len(script))):
                    clips[index].append(label)

    rows: list[dict[str, Any]] = []
    for index, item in enumerate(script):
        if not isinstance(item, Mapping):
            continue
        script_id = str(item.get("id") or f"#{index + 1}")
        image_ids = list(dict.fromkeys(images.get(script_id, [])))
        clip_ids = list(dict.fromkeys(clips.get(index, [])))
        rows.append({
            "index": index,
            "script_id": script_id,
            "zone": item.get("zone"),
            "scene_id": item.get("scene_id"),
            "speaker": item.get("speaker"),
            "text": item.get("text"),
            "image_assets": image_ids,
            "video_clips": clip_ids,
            "image_status": "LINKED" if image_ids else "UNLINKED",
            "video_status": "LINKED" if clip_ids else "UNLINKED",
        })
    return rows


def story_mapping_issues(rows: Sequence[Mapping[str, Any]]) -> list[str]:
    """Summarize missing downstream links without claiming the package is invalid."""
    issues: list[str] = []
    missing_images = [str(row.get("script_id")) for row in rows if row.get("image_status") == "UNLINKED"]
    missing_video = [str(row.get("script_id")) for row in rows if row.get("video_status") == "UNLINKED"]
    if missing_images:
        issues.append(f"{len(missing_images)} mục script chưa liên kết image asset")
    if missing_video:
        issues.append(f"{len(missing_video)} mục script chưa liên kết video clip")
    return issues


__all__ = [
    "story_affected_artifacts",
    "story_mapping_issues",
    "story_projection_mapping",
]
