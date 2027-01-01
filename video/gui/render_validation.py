from __future__ import annotations

from pathlib import Path
from typing import Optional

from video.scene_timeline import (
    resolve_slideshow_timeline_mode,
)


def validate_runtime_settings(*, ffmpeg_exe: str, ffprobe_exe: str) -> list[str]:
    errors: list[str] = []
    if not str(ffmpeg_exe or "").strip():
        errors.append("ffmpeg executable must not be empty.")
    if not str(ffprobe_exe or "").strip():
        errors.append("ffprobe executable must not be empty.")
    return errors


def validate_inputs(
    *,
    audio: Optional[Path],
    output: Optional[Path],
    mode: str,
    cover: Optional[Path],
    scenes_dir: Optional[Path],
    subtitle: Optional[Path],
    story_json: Optional[Path],
    zone_aware_slideshow: bool = False,
    slideshow_timeline_mode: str = "auto",
    visual_plan_json: Optional[Path] = None,
) -> list[str]:
    errors: list[str] = []
    if audio is None:
        errors.append("Enter an Audio file.")
    elif not audio.is_file():
        errors.append(f"Audio file not found: {audio}")

    if subtitle is not None and not subtitle.is_file():
        errors.append(f"Subtitle file not found: {subtitle}")

    if story_json is not None and not story_json.is_file():
        errors.append(f"Script file not found: {story_json}")

    if mode == "static":
        if cover is None:
            errors.append("Static mode requires a cover image or an asset profile with default_cover.")
        elif not cover.is_file():
            errors.append(f"Opening image not found: {cover}")

    if mode == "slideshow":
        if scenes_dir is None:
            errors.append(
                "Slideshow mode requires a scenes directory or an asset profile with default_scenes_dir."
            )
        elif not scenes_dir.is_dir():
            errors.append(f"Scenes directory not found: {scenes_dir}")
        timeline_mode = resolve_slideshow_timeline_mode(
            "zone" if zone_aware_slideshow and slideshow_timeline_mode == "auto" else slideshow_timeline_mode,
            visual_plan_json,
        )
        if timeline_mode in {"zone", "scene"}:
            if timeline_mode == "zone" and story_json is None:
                errors.append(f"{timeline_mode.title()}-aware slideshow requires a story.json file.")
            if subtitle is None:
                errors.append(f"{timeline_mode.title()}-aware slideshow requires a subtitle .srt file with timestamps.")

    if output is None:
        errors.append("Enter an output MP4 path.")
    else:
        parent = output.parent
        if output.is_dir() or (parent.exists() and not parent.is_dir()):
            errors.append(f"Invalid output file path: {output}")
        elif str(parent) and not parent.exists():
            try:
                parent.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                errors.append(f"Could not create output directory {parent}: {exc}")

    return errors


def _extend_unique(items: list[str], additions: list[str]) -> None:
    for addition in additions:
        if addition not in items:
            items.append(addition)
