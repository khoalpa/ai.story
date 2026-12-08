"""Build an image timeline from the authoritative SCENE visual plan."""
from __future__ import annotations

import json
import re
import unicodedata
from hashlib import sha256
from pathlib import Path
from typing import Any

from video.zone_timeline import (
    SrtEntry,
    ZoneSegment,
    load_timeline_script,
    match_script_to_srt,
    parse_srt,
)

SCENE_IMAGE_PATTERN = re.compile(r"(?:s|scene_)(\d+)", re.IGNORECASE)


def _uses_narration_spans(plan: dict[str, Any]) -> bool:
    return plan.get("prompt_version") == "1.1.1" and isinstance(plan.get("scenes"), list)


def _spoken_words(text: str) -> str:
    return "".join(
        char for char in unicodedata.normalize("NFC", text).casefold() if char.isalnum()
    )


def _build_narration_scene_segments(
    plan: dict[str, Any], narration_path: Path, entries: list[SrtEntry], scenes_dir: Path,
) -> list[ZoneSegment]:
    raw = narration_path.read_bytes()
    if sha256(raw).hexdigest() != plan.get("narration_sha256"):
        raise ValueError("narration.txt does not match the SHA-256 in visual_plan.json.")
    narration = raw.decode("utf-8")
    cue_index = 0
    previous_end = 0
    segments: list[ZoneSegment] = []
    seen: set[str] = set()
    for scene in plan["scenes"]:
        if not isinstance(scene, dict):
            raise ValueError("Invalid scene in visual_plan.json.")
        scene_id = scene.get("scene_id")
        if not isinstance(scene_id, str) or not re.fullmatch(r"[\w-]+", scene_id) or scene_id.casefold() in seen:
            raise ValueError(f"Invalid or duplicate scene ID: {scene_id!r}.")
        seen.add(scene_id.casefold())
        start, end = scene.get("narration_start"), scene.get("narration_end")
        if type(start) is not int or type(end) is not int or not previous_end <= start < end <= len(narration):
            raise ValueError(f"Invalid narration span for scene {scene_id}.")
        if _spoken_words(narration[previous_end:start]):
            raise ValueError(f"Spoken text is outside the planned span before scene {scene_id}.")
        previous_end = end
        scene_text = _spoken_words(narration[start:end])
        image = scenes_dir / f"{scene_id}.png"
        if not image.is_file():
            raise FileNotFoundError(f"Scene image not found: {image}")
        first_cue = cue_index
        offset = 0
        while offset < len(scene_text) and cue_index < len(entries):
            cue_text = _spoken_words(entries[cue_index].text)
            if not cue_text or not scene_text.startswith(cue_text, offset):
                break
            offset += len(cue_text)
            cue_index += 1
        if first_cue == cue_index or offset != len(scene_text):
            raise ValueError(
                f"Could not map scene {scene_id} to SRT cue {cue_index + 1}. "
                "Use subtitles from this narration and split any cue that crosses a scene boundary."
            )
        segment_start = entries[first_cue].start
        if segments:
            previous = segments[-1]
            if segment_start < previous.end:
                raise ValueError(f"Overlapping subtitle cues at scene {scene_id}.")
            segments[-1] = ZoneSegment(previous.zone, previous.image, previous.start, segment_start)
        segments.append(ZoneSegment(scene_id, image, segment_start, entries[cue_index - 1].end))
    if not segments or cue_index != len(entries) or _spoken_words(narration[previous_end:]):
        raise ValueError("Scene plan does not cover all narration and SRT cues.")
    return segments


def _resolved_mode(plan: dict[str, Any]) -> str:
    return str(
        plan.get("resolved_image_generation_mode")
        or plan.get("resolved_mode")
        or plan.get("image_generation_mode")
        or plan.get("mode")
        or ""
    ).upper()


def _scene_assets(plan: dict[str, Any]) -> list[dict[str, Any]]:
    assets = plan.get("assets")
    if not isinstance(assets, list):
        raise ValueError("visual_plan.json must contain an assets array.")
    selected = [asset for asset in assets if isinstance(asset, dict) and str(asset.get("role", "")).upper() == "SCENE"]
    if not selected:
        raise ValueError("visual_plan.json contains no role=SCENE assets.")
    return selected


def _asset_basename(asset: dict[str, Any]) -> str:
    raw = asset.get("basename") or asset.get("file_name") or asset.get("filename") or asset.get("path")
    return Path(str(raw or "")).name


def build_scene_segments(
    *,
    timeline_json: Path,
    visual_plan_json: Path,
    subtitle: Path,
    scenes_dir: Path,
    start_at_zero: bool = True,
) -> list[ZoneSegment]:
    plan = json.loads(Path(visual_plan_json).read_text(encoding="utf-8"))
    if not isinstance(plan, dict):
        raise ValueError("visual_plan.json root must be an object.")
    if _uses_narration_spans(plan):
        segments = _build_narration_scene_segments(
            plan, timeline_json.with_name("narration.txt"), parse_srt(subtitle), scenes_dir,
        )
        if start_at_zero:
            first = segments[0]
            segments[0] = ZoneSegment(first.zone, first.image, 0.0, first.end)
        return segments
    if _resolved_mode(plan) != "SCENE":
        raise ValueError("Scene-aware slideshow requires visual_plan image mode SCENE.")

    script = load_timeline_script(Path(timeline_json))
    entries = parse_srt(Path(subtitle))
    pairs = match_script_to_srt(script, entries)
    entry_by_index = {index: entry for index, (_, entry) in enumerate(pairs)} if len(pairs) == len(script) else {}
    if not entry_by_index:
        # Preserve the source indices even when matching skipped unrelated SRT rows.
        for index, item in enumerate(script):
            for paired_item, entry in pairs:
                if paired_item is item:
                    entry_by_index[index] = entry
                    break
    required_matches = max(1, (len(script) + 1) // 2)
    if len(entry_by_index) < required_matches:
        raise ValueError(
            "Timeline JSON and subtitles appear to describe different scripts: "
            f"matched only {len(entry_by_index)}/{len(script)} timeline item(s)."
        )

    segments: list[ZoneSegment] = []
    used_names: set[str] = set()
    previous_end = 0.0
    for asset in _scene_assets(plan):
        basename = _asset_basename(asset)
        if not basename or basename.casefold() in used_names:
            raise ValueError(f"Invalid or duplicate SCENE asset: {basename!r}.")
        used_names.add(basename.casefold())
        start = asset.get("script_item_start", asset.get("item_start", asset.get("start_item_index")))
        end = asset.get("script_item_end", asset.get("item_end", asset.get("end_item_index")))
        if not isinstance(start, int) or not isinstance(end, int) or start < 0 or end < start or end >= len(script):
            raise ValueError(f"Invalid script span for {basename}: {start!r}..{end!r}.")
        if start not in entry_by_index or end not in entry_by_index:
            raise ValueError(f"Could not map the complete script span for {basename} to subtitles.")
        image = Path(scenes_dir) / basename
        if not image.is_file():
            raise FileNotFoundError(f"Scene image not found: {image}")
        segment_start = entry_by_index[start].start
        segment_end = entry_by_index[end].end
        if segment_start < previous_end or segment_end <= segment_start:
            raise ValueError(f"Overlapping or out-of-order scene span at {basename}.")
        if segment_start > previous_end and segments:
            segments[-1] = ZoneSegment(
                zone=segments[-1].zone,
                image=segments[-1].image,
                start=segments[-1].start,
                end=segment_start,
            )
        zone = str(asset.get("zone") or script[start].get("zone") or "SCENE")
        segments.append(ZoneSegment(zone=zone, image=image, start=segment_start, end=segment_end))
        previous_end = segment_end
    if segments and start_at_zero:
        first = segments[0]
        segments[0] = ZoneSegment(zone=first.zone, image=first.image, start=0.0, end=first.end)
    return segments


def has_scene_plan_inputs(timeline_json: Path | None, visual_plan_json: Path | None) -> bool:
    if timeline_json is None or visual_plan_json is None:
        return False
    if not timeline_json.is_file() or not visual_plan_json.is_file():
        return False
    return timeline_json.name.casefold() != "content.json" or timeline_json.with_name("narration.txt").is_file()


def build_story_scene_timeline(
    *,
    timeline_json: Path | None,
    visual_plan_json: Path | None,
    subtitle: Path | None,
    scenes_dir: Path,
    cover: Path | None,
    cover_duration: float,
    outro: Path | None,
    outro_duration: float,
    audio_duration: float | None,
) -> list[ZoneSegment]:
    from video.slideshow_concat import prepend_cover_segment
    from video.validation import collect_scene_images

    if subtitle is None or not subtitle.is_file():
        raise ValueError("By story scene requires an existing subtitle .srt file.")
    entries = parse_srt(subtitle)
    if not entries or any(entry.end <= entry.start for entry in entries) or any(
        previous.end > current.start for previous, current in zip(entries, entries[1:])
    ):
        raise ValueError("The SRT must contain ordered, non-overlapping cues with positive durations.")

    if has_scene_plan_inputs(timeline_json, visual_plan_json):
        assert timeline_json is not None and visual_plan_json is not None
        scenes = build_scene_segments(
            timeline_json=timeline_json, visual_plan_json=visual_plan_json,
            subtitle=subtitle, scenes_dir=scenes_dir, start_at_zero=False,
        )
    else:
        images = [
            image for image in collect_scene_images(scenes_dir)
            if image.stem.casefold() not in {"cover", "default_cover", "outro"}
            and (cover is None or image.resolve() != cover.resolve())
        ]
        numbered = []
        for image in images:
            match = SCENE_IMAGE_PATTERN.fullmatch(image.stem)
            if match:
                numbered.append((int(match.group(1)), image))
        numbered.sort(key=lambda item: item[0])
        if len(numbered) != len(images) or [number for number, _ in numbered] != list(range(1, len(entries) + 1)):
            raise ValueError(
                f"Found {len(images)} scene images ({len(numbered)} numbered) for {len(entries)} SRT cues. "
                "Use contiguous scene numbers starting at 1 or provide the script and visual_plan.json."
            )
        scenes = [
            ZoneSegment(f"scene_{number}", image, entry.start, end)
            for (number, image), entry, end in zip(
                numbered, entries, [next_entry.start for next_entry in entries[1:]] + [entries[-1].end]
            )
        ]

    first = scenes[0]
    scenes[0] = ZoneSegment(first.zone, first.image, 0.0, first.end)
    if cover is not None and first.start > 0:
        scenes = prepend_cover_segment(scenes, cover, min(cover_duration, first.start))
    last = scenes[-1]
    spoken_end = max(last.end, entries[-1].end)
    end = max(spoken_end, audio_duration or 0.0)
    if outro is not None:
        outro_start = max(spoken_end, end - outro_duration)
        scenes[-1] = ZoneSegment(last.zone, last.image, last.start, outro_start)
        scenes.append(ZoneSegment("end_screen", outro, outro_start, outro_start + outro_duration))
    else:
        scenes[-1] = ZoneSegment(last.zone, last.image, last.start, end)
    return scenes


def resolve_slideshow_timeline_mode(requested: str, visual_plan_json: Path | None) -> str:
    mode = str(requested or "auto").lower()
    if mode not in {"auto", "fixed", "zone", "scene"}:
        raise ValueError("slideshow_timeline_mode must be auto, fixed, zone, or scene.")
    if mode != "auto":
        return mode
    if visual_plan_json is not None and Path(visual_plan_json).is_file():
        try:
            plan = json.loads(Path(visual_plan_json).read_text(encoding="utf-8"))
            if isinstance(plan, dict) and (_resolved_mode(plan) == "SCENE" or _uses_narration_spans(plan)):
                return "scene"
        except (OSError, ValueError, json.JSONDecodeError):
            pass
    # Without an authoritative SCENE plan, preserve the historical regular
    # slideshow behavior.  The legacy zone-aware flag still resolves to zone.
    return "fixed"
