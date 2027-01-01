"""Resolved media and slideshow previews for the Video workspace."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Optional

import streamlit as st

from video.ffmpeg_runner import get_media_duration_seconds
from video.gui.image_viewer import gallery_data, image_preview
from video.gui.panel_utils import render_json_summary_expander
from video.gui.slideshow_gallery import (
    _build_slideshow_gallery_items,
    _format_timeline_timestamp,
)
from video.gui.user_messages import show_missing_input
from video.scene_timeline import (
    build_story_scene_timeline,
    has_scene_plan_inputs,
    resolve_slideshow_timeline_mode,
)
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
from video.zone_timeline import ZoneSegment, build_zone_segments, parse_srt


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
        outro=inputs.get("outro"),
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
        selected_outro = inputs.get("outro") or outro
        if selected_outro is not None:
            outro_resolved = selected_outro.resolve(strict=False)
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
    st.subheader("Thứ tự trình chiếu ảnh")
    if error:
        st.warning(f"Không thể lập lịch chuyển cảnh: {error}")
    elif segments and resolve_slideshow_timeline_mode(
        str(settings.get("slideshow_timeline_mode", "auto")), inputs.get("visual_plan_json")
    ) == "scene":
        if has_scene_plan_inputs(inputs.get("story_json"), inputs.get("visual_plan_json")):
            st.caption(f"Đã tìm thấy kế hoạch hình ảnh tại {inputs['visual_plan_json']}")
            count = sum(segment.zone not in {"cover", "end_screen"} for segment in segments)
            st.success(f"Đã ánh xạ {count} cảnh với {len(parse_srt(inputs['subtitle']))} đoạn phụ đề theo visual_plan.json.")
        else:
            st.caption("Nguồn mốc chuyển cảnh từ phụ đề SRT ghép với ảnh theo số thứ tự.")
    gallery_items = _build_slideshow_gallery_items(inputs, settings, segments)
    if not gallery_items:
        st.info("Chưa có ảnh để trình chiếu.")
        return

    st.caption(
        f"Configured image order: {len(gallery_items)} image(s); "
        f"{len(segments)} effective timeline segment(s)."
    )
    slides = []
    captions = []
    for index, (image_path, image_segments) in enumerate(gallery_items, 1):
        title = f"#{index:02d} · {image_path.name}"
        if image_segments:
            title += " · " + ", ".join(dict.fromkeys(seg.zone for seg in image_segments))
            intervals = [
                f"{_format_timeline_timestamp(seg.start, milliseconds=True)} – "
                f"{_format_timeline_timestamp(seg.end, milliseconds=True)}"
                for seg in image_segments
            ]
            timing = ", ".join(
                f"{seg.zone} · {interval}" for seg, interval in zip(image_segments, intervals)
            )
            captions.append(f"{title}\n{', '.join(intervals)}")
        else:
            timing = "Chưa có thời gian" if error else "Không hiển thị với thời lượng hiện tại"
            captions.append(f"{title}\n{timing}")
        slides.append((image_path, timing))

    gallery = gallery_data(slides, "slideshow")
    for start in range(0, len(slides), 4):
        columns = st.columns(4)
        for offset, caption in enumerate(captions[start : start + 4]):
            index = start + offset
            with columns[offset]:
                image_preview(slides, index, f"gallery_{index}", caption, gallery=gallery)


def _render_test_media_inputs(inputs: dict[str, Any], summary: dict[str, Any]) -> None:
    """Render resolved test inputs around the audio preview without raw JSON blocks."""
    st.subheader("Âm thanh và dữ liệu đầu vào")
    audio_path = inputs.get("audio")
    if audio_path and Path(audio_path).is_file():
        st.audio(str(audio_path))
    else:
        st.info("Chưa có âm thanh để nghe thử.")

    rows = []
    for label, key, source_key in (
        ("Âm thanh", "audio", None),
        ("Phụ đề", "subtitle", None),
        ("Tệp kịch bản", "story_json", None),
        ("Video đầu ra", "output", None),
        ("Ảnh bìa", "cover", "cover_source"),
        ("Ảnh cảnh", "scenes_dir", "scenes_source"),
    ):
        value = inputs.get(key)
        path = Path(value) if value else None
        exists = bool(path and path.exists())
        rows.append(
            {
                "Hạng mục": label,
                "Trạng thái": "Không tương thích" if key in inputs.get("path_issues", {}) and exists else "Sẵn sàng" if exists else ("Chờ tạo" if key == "output" else "Thiếu"),
                "Tệp": path.name if path else "",
                "Nguồn": str(summary.get(source_key) or "") if source_key else "",
                "Đường dẫn": str(path or ""),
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
                st.error(f"**Cần kiểm tra đầu vào video**\n\n{err}")
            else:
                show_missing_input("đầu vào video", hint=err, actions=["Kiểm tra nguồn đã chọn trong mục Đầu vào."])
    else:
        st.success("Đã xác định đủ đầu vào cho video.")

    _render_test_media_inputs(inputs, summary)

    if inputs.get("package_image_mismatch"):
        return
    st.subheader("Mức sẵn sàng của hình ảnh")
    render_readiness(inputs["image_readiness"])

    is_slideshow = str(settings.get("mode") or "") == "slideshow"
    scenes_dir = inputs.get("scenes_dir")
    if is_slideshow and scenes_dir and Path(scenes_dir).is_dir():
        _render_slideshow_order_gallery(inputs, settings)

    cover_path = inputs.get("cover")
    if not is_slideshow and cover_path and Path(cover_path).is_file():
        cover_caption = Path(cover_path).name
        image_preview([(Path(cover_path), "")], 0, "cover", cover_caption)

    render_json_summary_expander("Test input summary", summary, expanded=False)
