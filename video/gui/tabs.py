from __future__ import annotations

import json
import traceback
from pathlib import Path
from typing import Any, Optional

import streamlit as st

from video.app_api import RenderVideoRequest, VideoQualityGateError
from video.error_handling import (
    USER_FACING_EXCEPTIONS,
    format_unexpected_error,
    format_user_facing_error,
)
from video.ffmpeg_runner import get_media_duration_seconds
from video.gui.audio_panel import render_audio_panel
from video.gui.clip_concat_tab import _choose_local_path
from video.gui.clip_concat_tab import render_concat_tab as render_concat_tab
from video.gui.diagnostics_blocks import render_runtime_diagnostics_block
from video.gui.history_utils import append_capped_history_entry
from video.gui.image_panel import render_image_panel
from video.gui.image_readiness_panel import (
    _render_image_readiness_report,
)
from video.gui.media_preview import render_video_preview
from video.gui.panel_utils import (
    normalize_optional_path,
    render_download_button_from_path,
    render_json_summary_expander,
    render_session_history,
)
from video.gui.progress_details import (
    format_duration,
    format_progress_text,
    initial_video_progress,
)
from video.gui.project_inputs import (
    _autodetect_story_json as _autodetect_story_json,
)
from video.gui.project_inputs import (
    _collect_inputs,
    _mark_aspect_path,
    _mark_manual_path,
    _on_load_story_package,
    _pick_aspect_path,
    _reload_video_project,
)
from video.gui.project_inputs import (
    _inspect_video_package as _inspect_video_package,
)
from video.gui.project_inputs import (
    _load_story_package_directory as _load_story_package_directory,
)
from video.gui.project_inputs import (
    _reset_video_project as _reset_video_project,
)
from video.gui.project_inputs import (
    _resolve_scene_paths as _resolve_scene_paths,
)
from video.gui.project_inputs import (
    _resolve_story_json as _resolve_story_json,
)
from video.gui.project_paths import (
    _apply_audio_handoff_prefill as _apply_audio_handoff_prefill,
)
from video.gui.project_paths import (
    _ensure_video_input_defaults as _ensure_video_input_defaults,
)
from video.gui.project_paths import (
    _guess_mp4_output_from_audio as _guess_mp4_output_from_audio,
)
from video.gui.project_paths import (
    _prepare_video_inputs,
)
from video.gui.project_paths import (
    default_cover_path as default_cover_path,
)
from video.gui.project_paths import (
    default_scenes_directory as default_scenes_directory,
)
from video.gui.project_paths import (
    default_video_output as default_video_output,
)
from video.gui.project_paths import (
    should_update_cover_path as should_update_cover_path,
)
from video.gui.project_paths import (
    should_update_scenes_directory as should_update_scenes_directory,
)
from video.gui.project_paths import (
    should_update_video_output as should_update_video_output,
)
from video.gui.runtime_usage import render_runtime_usage_compact
from video.gui.service import run_video_job
from video.gui.shared_state import (
    append_global_run_event,
    get_workspace_target_field,
    set_video_handoff,
    update_global_run_monitor,
)
from video.gui.slideshow_gallery import (
    _build_slideshow_gallery_items as _build_slideshow_gallery_items,
)
from video.gui.slideshow_gallery import (
    _format_timeline_timestamp as _format_timeline_timestamp,
)
from video.gui.state import ensure_session_defaults
from video.gui.video_panel import render_video_panel
from video.gui.workspace_source_outputs import workspace_source_outputs
from video.runtime_tools import collect_runtime_diagnostics

VIDEO_RUN_PREVIEW_STYLE = """
<style>
.st-key-video_run_preview [data-testid="stImage"] img,
.st-key-video_run_preview img[data-testid="stImage"] {
    width: 100%;
    aspect-ratio: 16 / 9;
    object-fit: contain;
    background: #000;
}
</style>
"""


def _render_output_video(path: str, *, key: str) -> None:
    st.html(f"""
    <style>
    .st-key-{key} video {{
        display: block;
        width: 100%;
        height: auto;
        aspect-ratio: 16 / 9;
        object-fit: contain;
        background: #000;
    }}
    </style>
    """)
    with st.container(key=key):
        st.video(path)


def _append_history(summary: dict[str, Any]) -> None:
    output_path = Path(summary.get("output") or "") if summary.get("output") else None
    append_capped_history_entry(
        "video_run_history",
        {
            "output": str(output_path) if output_path else "",
            "output_name": output_path.name if output_path else "",
            "mode": summary.get("mode"),
            "aspect": summary.get("aspect"),
        },
        limit=12,
    )


def _render_preview_images(inputs: dict[str, Any]) -> list[Path]:
    if inputs.get("package_image_mismatch"):
        return []
    report = inputs.get("image_readiness")
    assets = list(getattr(report, "assets", []) or [])
    images = [
        Path(asset.path)
        for asset in assets
        if asset.level != "error" and Path(asset.path).is_file()
    ]
    if images:
        return images
    cover = inputs.get("cover")
    return [Path(cover)] if cover is not None and Path(cover).is_file() else []


def _preview_image_for_progress(images: list[Path], percent: float) -> tuple[int, Path] | None:
    if not images:
        return None
    fraction = max(0.0, min(1.0, float(percent) / 100.0))
    index = min(len(images) - 1, int(fraction * len(images)))
    return index, images[index]


def render_doctor_tab(settings: dict[str, Any]) -> None:
    ensure_session_defaults()
    st.subheader("Kiểm tra hệ thống")
    st.caption("Kiểm tra môi trường, đầu vào và hình ảnh trước khi dựng video.")
    inputs = _collect_inputs(settings)
    if inputs["package_error"]:
        st.error(inputs["package_error"])
    diagnostics = collect_runtime_diagnostics(
        ffmpeg_exe=str(settings.get("ffmpeg_exe") or ""),
        ffprobe_exe=str(settings.get("ffprobe_exe") or ""),
    )
    cover_path, scenes_dir = inputs["cover"], inputs["scenes_dir"]
    audio_path, subtitle_path = inputs["audio"], inputs["subtitle"]
    story_json_path = inputs["story_json"]

    c1, c2, c3 = st.columns(3)
    c1.metric("Chế độ", str(settings.get("mode") or "-"))
    c2.metric("Nguồn tài nguyên", "Direct input")
    c3.metric("Công cụ hệ thống", len(getattr(diagnostics, "tools", []) or []))

    statuses = _input_statuses(inputs, settings, None)
    rows = [
        {"check": label, "status": statuses[key], "detail": str(inputs[key] or "—")}
        for label, key in (("Audio", "audio"), ("Phụ đề", "subtitle"), ("Tệp kịch bản", "story_json"),
                           ("Ảnh mở đầu", "cover"), ("Thư mục ảnh", "scenes_dir"), ("Ảnh kết thúc", "outro"))
    ]
    st.dataframe(rows, width="stretch", height=240)
    if not inputs["package_image_mismatch"]:
        st.subheader("Tình trạng hình ảnh")
        _render_image_readiness_report(inputs["image_readiness"])
    render_runtime_diagnostics_block({
        "settings": {
            "mode": settings.get("mode"),
            "aspect": settings.get("aspect"),
            "duration_per_image": settings.get("duration_per_image"),
            "ffmpeg_exe": settings.get("ffmpeg_exe"),
            "ffprobe_exe": settings.get("ffprobe_exe"),
            "input_root": settings.get("input_root"),
            "output_dir": settings.get("output_dir"),
        },
        "resolved_inputs": {
            "audio": str(audio_path or ""),
            "subtitle": str(subtitle_path or ""),
            "story_json": str(story_json_path or ""),
            "cover": str(cover_path or ""),
            "outro": str(inputs.get("outro") or ""),
            "scenes_dir": str(scenes_dir or ""),
        },
    }, label="Current Video settings", expanded=False)
    render_runtime_diagnostics_block(diagnostics, label="Dữ liệu chẩn đoán gốc", expanded=False, serializer=lambda info: info.as_dict())


def _render_video_focus_hint(view_name: str) -> None:
    if st.session_state.get("workspace_active_app") != "Video":
        return
    if st.session_state.get("video_embedded_view_selector") != view_name:
        return
    target_field = str(get_workspace_target_field("Video", "") or "").strip()
    if not target_field:
        return
    mapping = {
        "audio_input": "Audio file",
        "subtitle_input": "Subtitle file",
        "cover_input": "Opening image",
        "scenes_input": "Scenes directory",
        "manifest_input": "Image manifest / bundle assets",
        "video_output": "Video output",
        "doctor": "Video Doctor",
    }
    st.info(f"Deep-link target: {mapping.get(target_field, target_field)}")

def render_inputs_tab(settings: dict[str, Any]) -> None:
    _prepare_video_inputs(settings)
    # A remounted text_input can have a server value but an empty browser
    # default. Send the current value explicitly before creating each widget.
    for key in (
        "video_story_package_input", "video_audio_handoff_manifest",
        "video_audio_input", "video_subtitle_input", "video_story_json_input",
        "video_visual_plan_input", "video_input_cover_path", "video_input_outro_path", "video_input_scenes_dir",
        "video_output_input",
    ):
        if key in st.session_state:
            st.session_state[key] = st.session_state[key]

    st.subheader("Đầu vào")
    st.caption("Chuẩn bị âm thanh, phụ đề, hình ảnh và vị trí MP4 đầu ra.")
    _render_video_focus_hint("inputs")
    st.checkbox(
        "Đồng bộ đầu vào theo bản bàn giao âm thanh",
        key="video_lock_to_audio_handoff",
        help="Video tự cập nhật âm thanh, phụ đề và đường dẫn đầu ra mới nhất từ mục Âm thanh.",
    )
    st.markdown("#### Gói dự án Story / Summary")
    package_cols = st.columns([4.0, 1.35], vertical_alignment="bottom")
    package_cols[0].text_input(
        "Thư mục gói đã giải nén",
        key="video_story_package_input",
        help="Kiểm manifest và kế hoạch ảnh trước khi nạp thư mục cảnh.",
    )
    package_cols[1].button(
        "Chọn thư mục",
        key="video_select_story_package_directory",
        width="stretch",
        on_click=_choose_local_path,
        kwargs={"state_key": "video_story_package_input", "directory": True},
    )
    check, reload = st.columns(2)
    refreshed = reload.button(
        "Tải lại từ thư mục dự án", key="video_reload_project", width="stretch",
        on_click=_reload_video_project, disabled=not st.session_state.get("studio_project_data_dir"),
    )
    if check.button(
        "Kiểm tra và nạp gói", key="video_load_story_package", width="stretch",
        on_click=_on_load_story_package,
    ) or refreshed:
        error = st.session_state.pop("video_story_package_error", None)
        if error is None:
            st.success("Đã tải lại đường dẫn dự án." if refreshed else "Đã kiểm tra và nạp gói dự án.")
        else:
            st.error(f"Không thể nạp gói: {error}")
    if package_status := st.session_state.get("video_story_package_status"):
        for warning in package_status.get("package_warnings", []):
            st.warning(warning)
        if package_status.get("package_type") in {"STORY", "SUMMARY"}:
            st.info("Gói dùng mốc ký tự trong lời kể. Chọn Slideshow và timeline Auto hoặc Fixed để dựng theo thứ tự ảnh.")
            st.caption(f"{package_status['package_type']} · {package_status['orientation']} · {package_status['scene_count']} ảnh cảnh")
        st.caption(
            f"{package_status['stage']} · schema {package_status['schema_version']} · "
            f"payload {package_status['prompt_version']} · trạng thái gói {package_status['status']}"
        )
    english = st.sidebar.toggle("Dùng nhãn tiếng Anh cho đầu vào", key="video_input_english")

    def tr(vi, en):
        return en if english else vi

    labels = {}

    def field(name, label, *, key, target=st, manual=False):
        labels[name] = (target.empty(), label)
        options = dict(on_change=_mark_manual_path, args=(key,)) if manual else {}
        if name in ("cover", "outro", "scenes_dir"):
            options = dict(on_change=_mark_aspect_path, args=(key,))
        target.text_input(label, key=key, label_visibility="collapsed", **options)

    render_audio_panel(tr, field)
    render_image_panel(tr, field, _pick_aspect_path)
    image_count = st.empty()
    render_video_panel(tr, _mark_aspect_path)
    inputs = _collect_inputs(settings)
    manifest = normalize_optional_path(st.session_state.get("video_audio_handoff_manifest") or "")
    statuses = _input_statuses(inputs, settings, manifest, english)
    count = len(_render_preview_images(inputs))
    if count:
        image_count.caption(tr(f"{count} ảnh khả dụng", f"Available images: {count}"))
    for name, (slot, label) in labels.items():
        slot.markdown(f"{label}　 {statuses[name]}")
    if inputs["package_error"]:
        st.error(inputs["package_error"])
    render_json_summary_expander("Tóm tắt cấu hình dựng video", inputs["summary"], expanded=False)


def _input_statuses(inputs, settings, manifest, english=False) -> dict[str, str]:
    from video.validation import collect_scene_images

    slideshow = settings.get("mode") == "slideshow"
    required = {"audio"}
    if slideshow:
        required.add("scenes_dir")
    if not slideshow:
        required.add("cover")
    invalid = "🔴 Invalid" if english else "🔴 Không hợp lệ"
    missing = "🔴 Not found" if english else "🔴 Không tìm thấy"
    optional = "🟡 Not provided" if english else "🟡 Chưa có"
    found = "🟢 Available" if english else "🟢 Đã có"
    bad_images = {Path(asset.path) for asset in inputs["image_readiness"].assets if asset.level == "error"}
    statuses = {}
    for name in ("manifest", "audio", "subtitle", "story_json", "visual_plan_json", "cover", "scenes_dir", "outro"):
        path = manifest if name == "manifest" else inputs.get(name)
        status = missing if name in required else optional
        try:
            if path and path.exists():
                if name == "scenes_dir":
                    if not path.is_dir():
                        status = invalid
                    else:
                        scenes = [p for p in collect_scene_images(path) if p.stem.lower() not in {"cover", "outro"}
                                  and p not in (inputs.get("cover"), inputs.get("outro"))]
                        if bad_images.intersection(scenes):
                            status = invalid
                        elif scenes:
                            unit = ("scene image" if len(scenes) == 1 else "scene images") if english else "ảnh cảnh"
                            status = f"🟢 {len(scenes)} {unit}"
                elif not path.is_file() or path in bad_images or not path.stat().st_size:
                    status = invalid
                elif name in {"manifest", "story_json", "visual_plan_json"}:
                    with path.open(encoding="utf-8-sig") as stream:
                        data = json.load(stream)
                    status = found if isinstance(data, (dict, list)) and data else invalid
                else:
                    status = found
        except (OSError, ValueError):
            status = invalid
        if name in inputs.get("path_issues", {}) and path and path.exists():
            status = "🟡 Incompatible" if english else "🟡 Không tương thích"
        if name in ("cover", "outro"):
            if name in inputs.get("path_issues", {}):
                status = invalid
            if (name == "outro" and (not slideshow or not settings.get("outro_last", True))) or (
                name == "cover" and slideshow and not settings.get("cover_first", True)
            ):
                status = "⚪ Disabled" if english else "⚪ Đã tắt"
        statuses[name] = status
    return statuses


def render_run_tab(settings: dict[str, Any]) -> None:
    st.subheader("Kết xuất")
    st.caption("Kiểm tra đầu vào và dựng tệp MP4.")
    inputs = _collect_inputs(settings)
    errors = inputs["errors"]
    statuses = _input_statuses(inputs, settings, None)
    report = inputs["image_readiness"]
    if settings.get("mode") == "slideshow" and report.scene_count:
        scenes = [asset for asset in report.assets if asset.role.lower() == "scene"]
        if len(scenes) == report.scene_count:
            valid = sum(asset.level != "error" for asset in scenes)
            statuses["scenes_dir"] += f" · {valid}/{report.scene_count} cảnh hợp lệ"
    labels = [("Audio", "audio"), ("Phụ đề", "subtitle"), ("Ảnh mở đầu", "cover")]
    if settings.get("mode") == "slideshow":
        labels.extend([("Ảnh cảnh", "scenes_dir"), ("Ảnh kết thúc", "outro"),
                       ("Kịch bản", "story_json"), ("Kế hoạch cảnh", "visual_plan_json")])
    for key in inputs["path_issues"]:
        if key in statuses:
            statuses[key] = "🔴 Không tương thích"
    if inputs.get("timeline_error"):
        statuses["visual_plan_json"] = "🔴 Lỗi đồng bộ cảnh"
    readiness_rows = [{"Thành phần": label, "Trạng thái": statuses[key]} for label, key in labels]
    readiness_rows.append({"Thành phần": "MP4 đầu ra", "Trạng thái": (
        "Không tương thích" if "output" in inputs["path_issues"] or (
            inputs.get("output") and (inputs["output"].is_dir() or not inputs["output"].parent.is_dir())
        ) else
        "Sẵn sàng" if inputs.get("output") else "Thiếu"
    )})
    st.markdown("#### Checklist trước khi render")
    status_columns = st.columns(3)
    status_columns[0].metric("Chế độ", str(settings.get("mode") or "—"))
    status_columns[1].metric("Tỷ lệ", str(settings.get("aspect") or "—"))
    status_columns[2].metric("Lỗi chặn", len(errors))
    if report.warnings:
        with st.expander("Lưu ý khi dựng video", expanded=True):
            for warning in report.warnings:
                st.warning(warning)
    st.dataframe(readiness_rows, hide_index=True, width="stretch")
    if errors:
        st.error(f"Chưa thể render: {len(errors)} lỗi đầu vào cần xử lý.")
        with st.expander("Xem lỗi cần xử lý", expanded=True):
            for err in errors:
                st.markdown(f"- {err}")

    from video.gui.repair_panel import render_repairs
    render_repairs(inputs, settings)

    initial_value, initial_text = initial_video_progress(st.session_state, settings)
    progress = st.progress(initial_value, text=initial_text)
    status = st.empty()
    st.html(VIDEO_RUN_PREVIEW_STYLE)
    with st.container(key="video_run_preview"):
        preview_slot = st.empty()
    duration_slot = st.empty()
    if st.button("Dựng video", type="primary", width="stretch", disabled=bool(errors)):
        preview_images = _render_preview_images(inputs)
        total_duration = get_media_duration_seconds(inputs["audio"]) if inputs.get("audio") else None
        preview_state: dict[str, Optional[int]] = {"index": None}

        if total_duration:
            duration_slot.metric("Thời lượng đã dựng", f"0:00 / {format_duration(total_duration)}")
        if preview_images:
            preview_slot.image(
                str(preview_images[0]),
                caption=f"Render preview · {preview_images[0].name}",
                width="stretch",
            )
        update_global_run_monitor(
            app="Video",
            stage="Chuẩn bị",
            status="running",
            progress=1,
            summary=inputs["summary"],
            message="Đang chuẩn bị đầu vào",
        )
        append_global_run_event(
            app="Video",
            stage="Render",
            status="running",
            message=f"mode={settings.get('mode')} aspect={settings.get('aspect')}",
        )
        try:

            def callback(done: float, message: str = ""):
                frac = max(0.0, min(1.0, float(done) / 100.0))
                percent = int(round(frac * 100))
                detail_text = format_progress_text(
                    percent,
                    message or "Processing",
                    [f"mode={settings.get('mode')}", f"aspect={settings.get('aspect')}", f"output={inputs['output'].name if inputs.get('output') else '-'}"],
                )
                progress.progress(
                    frac, text=detail_text
                )
                if total_duration:
                    duration_slot.metric(
                        "Thời lượng đã dựng",
                        f"{format_duration(total_duration * frac)} / {format_duration(total_duration)}",
                    )
                preview = _preview_image_for_progress(preview_images, percent)
                if preview is not None and preview[0] != preview_state["index"]:
                    preview_state["index"] = preview[0]
                    preview_slot.image(
                        str(preview[1]),
                        caption=(
                            f"Render preview · {preview[1].name} · "
                            f"{format_duration((total_duration or 0) * frac)}"
                        ),
                        width="stretch",
                    )
                render_runtime_usage_compact()
                update_global_run_monitor(
                    app="Video",
                    stage="Hậu kiểm" if percent >= 85 else ("Mã hóa video" if percent >= 5 else "Chuẩn bị"),
                    status="running",
                    progress=percent,
                    summary=inputs["summary"],
                    output_path=str(inputs["output"]) if percent >= 85 else "",
                    message=message or "Đang xử lý",
                )

            result = run_video_job(
                RenderVideoRequest(
                    audio=inputs["audio"],
                    output=inputs["output"],
                    mode=settings["mode"],
                    aspect=settings["aspect"],
                    duration_per_image=settings["duration_per_image"],
                    subtitle=inputs["subtitle"],
                    show_subtitles=bool(settings.get("show_subtitles", True)),
                    story_json=inputs["story_json"],
                    visual_plan_json=inputs["visual_plan_json"],
                    cover=inputs["cover"],
                    outro=inputs.get("outro"),
                    scenes_dir=inputs["scenes_dir"],
                    cover_first=bool(settings.get("cover_first", True)),
                    cover_duration=float(settings.get("cover_duration", 3.0)),
                    outro_last=bool(settings.get("outro_last", True)),
                    outro_duration=float(settings.get("outro_duration", 5.0)),
                    ffmpeg_exe=settings["ffmpeg_exe"],
                    ffprobe_exe=settings["ffprobe_exe"],
                    video_codec=settings.get("video_codec"),
                    audio_codec=settings.get("audio_codec"),
                    audio_bitrate=settings.get("audio_bitrate"),
                    encoding_profile=settings.get("encoding_profile"),
                    loudness_profile=settings.get("loudness_profile"),
                    quality_gate=settings.get("quality_gate"),
                    video_preset=settings.get("video_preset"),
                    video_crf=settings.get("video_crf"),
                    video_fps=settings.get("video_fps"),
                    video_tune=settings.get("video_tune"),
                    video_movflags=settings.get("video_movflags"),
                    slideshow_match_audio=settings.get("slideshow_match_audio"),
                    zone_aware_slideshow=settings.get("zone_aware_slideshow"),
                    slideshow_timeline_mode=str(settings.get("slideshow_timeline_mode", "auto")),
                    environment_overlays=bool(settings.get("environment_overlays", True)),
                    environment_overlay_intensity=str(settings.get("environment_overlay_intensity", "normal")),
                    environment_overlay_fade=float(settings.get("environment_overlay_fade", 0.6)),
                    environment_allow_lens_effects=bool(settings.get("environment_allow_lens_effects", True)),
                    environment_global_film_grain=float(settings.get("environment_global_film_grain", 0.0)),
                    audio_match_epsilon=settings.get("audio_match_epsilon"),
                    keep_concat_list=settings.get("keep_concat_list"),
                    subtitle_font=settings.get("subtitle_font"),
                    subtitle_font_size=settings.get("subtitle_font_size"),
                    subtitle_text_color=settings.get("subtitle_text_color"),
                    subtitle_text_opacity=settings.get("subtitle_text_opacity"),
                    subtitle_outline=settings.get("subtitle_outline"),
                    subtitle_shadow=settings.get("subtitle_shadow"),
                    subtitle_background_color=settings.get("subtitle_background_color"),
                    subtitle_background_opacity=settings.get("subtitle_background_opacity"),
                    subtitle_position=settings.get("subtitle_position"),
                    subtitle_alignment=settings.get("subtitle_alignment"),
                    subtitle_margin_l=settings.get("subtitle_margin_l"),
                    subtitle_margin_r=settings.get("subtitle_margin_r"),
                    subtitle_margin_v=settings.get("subtitle_margin_v"),
                    subtitle_force_style=settings.get("subtitle_force_style"),
                    ffmpeg_loglevel=settings.get("ffmpeg_loglevel"),
                    ffmpeg_stream_log=settings.get("ffmpeg_stream_log"),
                    ffmpeg_stats=settings.get("ffmpeg_stats"),
                    show_progress=settings.get("show_progress"),
                    stderr_tail_lines=settings.get("stderr_tail_lines"),
                    print_ffmpeg_version=settings.get("print_ffmpeg_version"),
                    debug_ffmpeg_exe=settings.get("debug_ffmpeg_exe"),
                    render_video_history_dir=settings.get("render_video_history_dir"),
                    render_video_history_file=settings.get("render_video_history_file"),
                ),
                progress_callback=callback,
            )
            st.session_state["video_last_summary"] = inputs["summary"]
            if result.get("history_warning"):
                st.warning(result["history_warning"])
            st.session_state["video_last_stdout"] = result["stdout"]
            st.session_state["video_last_stderr"] = result["stderr"]
            st.session_state["video_last_error"] = ""
            workspace_source_outputs(st.session_state).video_output = str(inputs["output"])
            st.session_state["video_last_result_history_file"] = result.get("history_file", "")
            st.session_state["video_last_quality_report"] = result.get("quality_report_path", "")
            set_video_handoff(video_output_path=workspace_source_outputs(st.session_state).video_output)
            update_global_run_monitor(
                app="Video",
                stage="Render",
                status="completed",
                progress=100,
                output_path=workspace_source_outputs(st.session_state).video_output,
                summary=inputs["summary"],
                message="Video sẵn sàng bàn giao",
            )
            append_global_run_event(
                app="Video",
                stage="Render",
                status="completed",
                message=f"mode={settings.get('mode')} aspect={settings.get('aspect')}",
                output_path=workspace_source_outputs(st.session_state).video_output,
            )
            progress.progress(1.0, text=format_progress_text(100, "Complete", [f"mode={settings.get('mode')}", f"aspect={settings.get('aspect')}", f"output={inputs['output'].name if inputs.get('output') else '-'}"]))
            status.success("Đã dựng video thành công")
            _append_history(inputs["summary"])
        except VideoQualityGateError as exc:
            st.session_state["video_last_summary"] = inputs["summary"]
            st.session_state["video_last_stdout"] = ""
            st.session_state["video_last_stderr"] = ""
            st.session_state["video_last_error"] = ""
            st.session_state["video_last_result_history_file"] = ""
            st.session_state["video_last_quality_report"] = str(exc.report_path)
            workspace_source_outputs(st.session_state).video_output = str(exc.output_path)
            set_video_handoff(video_output_path=str(exc.output_path))
            failed_checks = ", ".join(exc.failed_checks)
            warning_message = (
                f"Video created successfully: {exc.output_path.name}. "
                f"Quality checks need review: {failed_checks}."
            )
            update_global_run_monitor(
                app="Video",
                stage="Render",
                status="completed",
                progress=100,
                output_path=str(exc.output_path),
                summary=inputs["summary"],
            )
            append_global_run_event(
                app="Video",
                stage="Render",
                status="completed",
                message=warning_message,
                output_path=str(exc.output_path),
            )
            progress.progress(
                1.0,
                text=format_progress_text(
                    100,
                    "Complete with quality warnings",
                    [
                        f"mode={settings.get('mode')}",
                        f"aspect={settings.get('aspect')}",
                        f"output={exc.output_path.name}",
                    ],
                ),
            )
            status.warning(warning_message)
            _append_history(inputs["summary"])
        except USER_FACING_EXCEPTIONS as exc:
            message = format_user_facing_error(exc)
            st.session_state["video_last_error"] = message
            update_global_run_monitor(
                app="Video",
                stage="Render",
                status="failed",
                progress=100,
                error_text=message,
                summary=inputs["summary"],
            )
            append_global_run_event(
                app="Video",
                stage="Render",
                status="failed",
                message="Video render failed",
                error_text=message,
            )
            status.error(message)
        except (RuntimeError, TypeError, AssertionError) as exc:
            st.session_state["video_last_error"] = f"{exc}\n\n{traceback.format_exc()}"
            unexpected_message = format_unexpected_error(exc)
            update_global_run_monitor(
                app="Video",
                stage="Render",
                status="failed",
                progress=100,
                error_text=st.session_state.get("video_last_error") or "",
                summary=inputs["summary"],
            )
            append_global_run_event(
                app="Video",
                stage="Render",
                status="failed",
                message="Video render failed",
                error_text=st.session_state.get("video_last_error") or "",
            )
            status.error(unexpected_message)

    if st.session_state.get("video_last_summary"):
        st.divider()
        st.subheader("Kết quả gần nhất")
        with st.expander("Chi tiết kỹ thuật của kết quả", expanded=False):
            st.json(st.session_state.get("video_last_summary"))
        out = workspace_source_outputs(st.session_state).video_output
        if out and Path(out).is_file():
            _render_output_video(out, key="video_run_output")
            out_path = Path(out)
            render_download_button_from_path("Tải MP4", out_path, mime="video/mp4", file_name=out_path.name)
        quality_path = Path(str(st.session_state.get("video_last_quality_report") or ""))
        if quality_path.is_file():
            try:
                report = json.loads(quality_path.read_bytes())
                if report.get("checks", {}).get("visual_ssim") is False:
                    st.warning("Hình ảnh trong video không khớp với ảnh nguồn hoặc không đo được SSIM.")
                    for item in report.get("visual_samples", []):
                        score = item.get("ssim")
                        if score is None or score < 0.90:
                            st.text(f"{item['reference']} · {item['timestamp_seconds']:.2f} s · "
                                    f"SSIM {score if score is not None else 'N/A'}")
            except (AttributeError, KeyError, OSError, TypeError, ValueError):
                st.warning("Không đọc được chi tiết báo cáo chất lượng video.")
            render_download_button_from_path(
                "Tải báo cáo chất lượng video",
                quality_path,
                mime="application/json",
                file_name=quality_path.name,
            )


def render_test_tab(settings: dict[str, Any]) -> None:
    st.subheader("Xem trước")
    st.caption("Đối chiếu đầu vào, thứ tự hình ảnh và kế hoạch video thực tế.")
    render_video_preview(settings, inputs=_collect_inputs(settings), render_readiness=_render_image_readiness_report)


def render_preview_logs_tab(settings: dict[str, Any]) -> None:
    del settings
    st.subheader("Kết quả & nhật ký")
    st.caption("Xem video đầu ra gần nhất; chỉ mở nhật ký khi cần chẩn đoán.")
    out = workspace_source_outputs(st.session_state).video_output
    if out and Path(out).is_file():
        _render_output_video(out, key="video_results_output")
    has_logs = any(
        st.session_state.get(key)
        for key in ("video_last_stdout", "video_last_stderr", "video_last_error")
    )
    if has_logs:
        with st.expander("Nhật ký kỹ thuật", expanded=bool(st.session_state.get("video_last_error"))):
            if st.session_state.get("video_last_stdout"):
                st.caption("stdout")
                st.code(st.session_state.get("video_last_stdout") or "")
            if st.session_state.get("video_last_stderr"):
                st.caption("stderr")
                st.code(st.session_state.get("video_last_stderr") or "")
            if st.session_state.get("video_last_error"):
                st.caption("Lỗi")
                st.code(st.session_state.get("video_last_error") or "")
    if st.session_state.get("video_last_result_history_file"):
        st.caption(f"Tệp lịch sử: {st.session_state.get('video_last_result_history_file') or ''}")


def render_history_tab(settings: dict[str, Any]) -> None:
    del settings
    st.subheader("Lịch sử")
    st.caption("Xem lại các video đã dựng trong phiên này.")
    items = st.session_state.get("video_run_history", [])
    render_session_history(
        items,
        empty_message="Phiên này chưa có video nào được dựng.",
        title_builder=lambda idx, item: f"#{idx} | {item.get('output_name') or item.get('output') or 'video'}",
    )
