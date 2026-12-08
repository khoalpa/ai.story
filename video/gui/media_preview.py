"""Resolved media and slideshow previews for the Video workspace."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Optional

import streamlit as st

from video.ffmpeg_runner import get_media_duration_seconds
from video.gui.panel_utils import render_json_summary_expander
from video.gui.slideshow_gallery import (
    _build_slideshow_gallery_items,
    _format_timeline_timestamp,
)
from video.gui.user_messages import show_missing_input
from video.scene_timeline import build_story_scene_timeline, has_scene_plan_inputs, resolve_slideshow_timeline_mode
from video.slideshow_concat import (
    append_outro_segment,
    build_slideshow_segments,
    prepend_cover_segment,
)
from video.validation import (
    ImageReadinessReport,
    build_zone_slideshow_images,
    collect_scene_images,
    resolve_slideshow_cover,
    resolve_slideshow_outro,
)
from video.zone_timeline import ZoneSegment, build_zone_segments


def _build_test_slideshow_segments(
    inputs: dict[str, Any],
    settings: dict[str, Any],
) -> tuple[list[ZoneSegment], Optional[str]]:
    scenes_dir = inputs.get("scenes_dir")
    if scenes_dir is None or not Path(scenes_dir).is_dir():
        return [], None

    cover = resolve_slideshow_cover(
        inputs.get("cover"),
        Path(scenes_dir),
        cover_first=bool(settings.get("cover_first", True)),
    )
    outro = resolve_slideshow_outro(
        Path(scenes_dir),
        outro_last=bool(settings.get("outro_last", True)),
    )
    try:
        timeline_mode = resolve_slideshow_timeline_mode(
            "zone" if settings.get("zone_aware_slideshow") and settings.get("slideshow_timeline_mode", "auto") == "auto" else str(settings.get("slideshow_timeline_mode", "auto")),
            inputs.get("visual_plan_json"),
        )
        if timeline_mode == "scene":
            audio = inputs.get("audio")
            return build_story_scene_timeline(
                timeline_json=inputs.get("story_json"),
                visual_plan_json=inputs.get("visual_plan_json"),
                subtitle=inputs.get("subtitle"),
                scenes_dir=Path(scenes_dir),
                cover=cover if cover and cover.is_file() else None,
                cover_duration=float(settings.get("cover_duration", 3.0)),
                outro=outro,
                outro_duration=float(settings.get("outro_duration", 5.0)),
                audio_duration=get_media_duration_seconds(audio) if audio and audio.is_file() else None,
            ), None
        if timeline_mode == "zone":
            story_json = inputs.get("story_json")
            subtitle = inputs.get("subtitle")
            if story_json and subtitle and Path(story_json).is_file() and Path(subtitle).is_file():
                segments = build_zone_segments(
                    timeline_json=Path(story_json),
                    subtitle=Path(subtitle),
                    scenes_dir=Path(scenes_dir),
                )
                segments = prepend_cover_segment(
                    segments,
                    cover if cover and Path(cover).is_file() else None,
                    float(settings.get("cover_duration", 3.0)),
                )
                return append_outro_segment(
                    segments,
                    outro,
                    float(settings.get("outro_duration", 5.0)),
                ), None
            return [], "By story zone requires existing story.json and subtitle .srt files."

        images = build_zone_slideshow_images(collect_scene_images(Path(scenes_dir)))
        if cover is not None and Path(cover).is_file():
            cover_resolved = Path(cover).resolve(strict=False)
            images = [
                image for image in images if image.resolve(strict=False) != cover_resolved
            ]
        if outro is not None:
            outro_resolved = outro.resolve(strict=False)
            images = [
                image for image in images if image.resolve(strict=False) != outro_resolved
            ]
        if not images:
            return [], None
        audio = inputs.get("audio")
        audio_duration = (
            get_media_duration_seconds(Path(audio))
            if audio and Path(audio).is_file()
            else None
        )
        segments = build_slideshow_segments(
            images,
            float(settings.get("duration_per_image", 60.0)),
            audio_duration=audio_duration,
            match_audio=bool(settings.get("slideshow_match_audio", True)),
            audio_match_epsilon=float(settings.get("audio_match_epsilon", 0.2)),
        )
        segments = prepend_cover_segment(
            segments,
            cover if cover and Path(cover).is_file() else None,
            float(settings.get("cover_duration", 3.0)),
        )
        return append_outro_segment(
            segments,
            outro,
            float(settings.get("outro_duration", 5.0)),
        ), None
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        return [], str(exc)


def _render_slideshow_order_gallery(
    inputs: dict[str, Any],
    settings: dict[str, Any],
) -> None:
    segments, error = _build_test_slideshow_segments(inputs, settings)
    st.subheader("Slideshow image order")
    if error:
        st.warning(f"Could not build the exact slideshow timeline: {error}")
    elif segments and resolve_slideshow_timeline_mode(
        str(settings.get("slideshow_timeline_mode", "auto")), inputs.get("visual_plan_json")
    ) == "scene":
        if has_scene_plan_inputs(inputs.get("story_json"), inputs.get("visual_plan_json")):
            st.caption("Nguồn mốc chuyển cảnh từ visual_plan.json và phụ đề SRT.")
        else:
            st.caption("Nguồn mốc chuyển cảnh từ phụ đề SRT ghép với ảnh theo số thứ tự.")
    gallery_items = _build_slideshow_gallery_items(inputs, settings, segments)
    if not gallery_items:
        st.info("No slideshow images are available yet.")
        return

    st.caption(
        f"Configured image order: {len(gallery_items)} image(s); "
        f"{len(segments)} effective timeline segment(s)."
    )
    for row_start in range(0, len(gallery_items), 4):
        columns = st.columns(4)
        for offset, (image_path, image_segments) in enumerate(
            gallery_items[row_start : row_start + 4]
        ):
            index = row_start + offset + 1
            columns[offset].image(str(image_path), width=160)
            if image_segments:
                timing = ", ".join(
                    f"{segment.zone} · {_format_timeline_timestamp(segment.start, milliseconds=True)}"
                    f"-{_format_timeline_timestamp(segment.end, milliseconds=True)}"
                    for segment in image_segments
                )
            elif error:
                timing = "timing unavailable"
            else:
                timing = "not visible with current timing"
            columns[offset].caption(f"#{index:02d} {image_path.name}\n{timing}")


def _render_test_media_inputs(inputs: dict[str, Any], summary: dict[str, Any]) -> None:
    """Render resolved test inputs around the audio preview without raw JSON blocks."""
    st.subheader("Audio & resolved inputs")
    audio_path = inputs.get("audio")
    if audio_path and Path(audio_path).is_file():
        st.audio(str(audio_path))
    else:
        st.info("No playable audio input is available yet.")

    rows = []
    for label, key, source_key in (
        ("Audio", "audio", None),
        ("Subtitle", "subtitle", None),
        ("Tệp kịch bản", "story_json", None),
        ("Video output", "output", None),
        ("Cover", "cover", "cover_source"),
        ("Scenes", "scenes_dir", "scenes_source"),
    ):
        value = inputs.get(key)
        path = Path(value) if value else None
        exists = bool(path and path.exists())
        rows.append(
            {
                "input": label,
                "status": "ready" if exists else ("pending" if key == "output" else "missing"),
                "file": path.name if path else "",
                "source": str(summary.get(source_key) or "") if source_key else "",
                "path": str(path or ""),
            }
        )
    st.dataframe(rows, width="stretch", hide_index=True, height=250)


def render_video_preview(
    settings: dict[str, Any], *, inputs: dict[str, Any],
    render_readiness: Callable[[ImageReadinessReport], None],
) -> None:
    summary = dict(inputs.get("summary") or {})

    if inputs.get("errors"):
        readiness = inputs.get("image_readiness")
        image_errors = readiness.errors if readiness is not None else ()
        for err in (error for error in inputs["errors"] if error not in image_errors):
            if err == inputs.get("package_error"):
                st.error(f"**Gói dự án không hợp lệ**\n\n{err}")
            else:
                show_missing_input("video input", hint=err, actions=["Check the selected source again in the Inputs tab."])
    else:
        st.success("Current video inputs resolve successfully.")

    _render_test_media_inputs(inputs, summary)

    st.subheader("Mức sẵn sàng của hình ảnh")
    render_readiness(inputs["image_readiness"])

    is_slideshow = str(settings.get("mode") or "") == "slideshow"
    scenes_dir = inputs.get("scenes_dir")
    if is_slideshow and scenes_dir and Path(scenes_dir).is_dir():
        _render_slideshow_order_gallery(inputs, settings)

    cover_path = inputs.get("cover")
    if not is_slideshow and cover_path and Path(cover_path).is_file():
        cover_caption = Path(cover_path).name
        st.image(str(cover_path), caption=cover_caption, width=240)

    render_json_summary_expander("Test input summary", summary, expanded=False)
