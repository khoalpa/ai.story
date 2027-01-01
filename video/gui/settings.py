from __future__ import annotations

from typing import Any

import streamlit as st

from video import config
from video.encoding_profiles import (
    PROFILE_AUTO,
    PROFILE_CHOICES,
    PROFILE_TIKTOK,
    PROFILE_YOUTUBE_4K,
    PROFILE_YOUTUBE_1080P,
    normalize_encoding_profile,
)
from video.gui.diagnostics_blocks import render_runtime_diagnostics_block
from video.gui.sidebar_sections import SIDEBAR_SECTION_ORDER, SidebarSection
from video.gui.subtitle_settings import (
    _SUBTITLE_ALIGNMENT_OPTIONS as _SUBTITLE_ALIGNMENT_OPTIONS,
)
from video.gui.subtitle_settings import (
    _SUBTITLE_FONT_OPTIONS as _SUBTITLE_FONT_OPTIONS,
)
from video.gui.subtitle_settings import (
    _SUBTITLE_POSITION_OPTIONS as _SUBTITLE_POSITION_OPTIONS,
)
from video.gui.subtitle_settings import (
    _option_index,
    _render_subtitle_style_settings,
)
from video.gui.subtitle_settings import (
    _safe_ui_call as _safe_ui_call,
)
from video.gui.subtitle_settings import (
    _sync_subtitle_font_size_default as _sync_subtitle_font_size_default,
)
from video.gui.subtitle_settings import (
    _sync_subtitle_position_default as _sync_subtitle_position_default,
)
from video.gui.subtitle_settings import (
    build_subtitle_preview_html as build_subtitle_preview_html,
)
from video.gui.subtitle_settings import (
    default_subtitle_font_size as default_subtitle_font_size,
)
from video.gui.subtitle_settings import (
    default_subtitle_position as default_subtitle_position,
)
from video.gui.subtitle_settings import (
    should_update_subtitle_font_size as should_update_subtitle_font_size,
)
from video.gui.subtitle_settings import (
    should_update_subtitle_position as should_update_subtitle_position,
)
from video.gui.subtitle_settings import (
    subtitle_alignment_value as subtitle_alignment_value,
)
from video.providers.base import VideoProviderDescriptor
from video.providers.registry import (
    get_video_provider_descriptors,
    normalize_video_provider,
)
from video.runtime_tools import collect_runtime_diagnostics

_LOGLEVEL_OPTIONS = ["quiet", "panic", "fatal", "error", "warning", "info", "verbose", "debug", "trace"]


def _render_dependency_diagnostics(provider: VideoProviderDescriptor, settings: dict[str, Any]) -> None:
    collector = provider.collect_runtime_diagnostics
    report = collector(settings) if collector is not None else collect_runtime_diagnostics()
    render_runtime_diagnostics_block(report, expanded=False, serializer=lambda info: info.as_dict())


def compatible_encoding_profile(profile: object, aspect: str) -> str:
    """Return a renderable profile, falling back to auto after an aspect switch."""
    normalized = normalize_encoding_profile(profile)
    landscape_only = {PROFILE_YOUTUBE_4K, PROFILE_YOUTUBE_1080P}
    if aspect == "9x16" and normalized in landscape_only:
        return PROFILE_AUTO
    if aspect == "16x9" and normalized == PROFILE_TIKTOK:
        return PROFILE_AUTO
    return normalized


def _sync_encoding_profile(aspect: str) -> None:
    current = st.session_state.get(
        "video_encoding_profile", config.DEFAULT_ENCODING_PROFILE
    )
    st.session_state["video_encoding_profile"] = compatible_encoding_profile(
        current, aspect
    )


def _render_advanced_encoding_settings(aspect: str) -> dict[str, Any]:
    _sync_encoding_profile(aspect)
    with st.expander("Mã hóa nâng cao", expanded=False):
        encoding_profile = st.selectbox(
            "Cấu hình mã hóa",
            options=list(PROFILE_CHOICES),
            index=_option_index(list(PROFILE_CHOICES), config.DEFAULT_ENCODING_PROFILE),
            key="video_encoding_profile",
            help="Chế độ tự động chọn YouTube 4K cho khung ngang 16:9 và TikTok 1080×1920 cho khung dọc 9:16.",
        )
        loudness_profile = st.selectbox(
            "Mức âm lượng chuẩn",
            options=["narration", "social_video", "broadcast"],
            index=_option_index(["narration", "social_video", "broadcast"], config.DEFAULT_LOUDNESS_PROFILE),
        )
        quality_gate = st.checkbox("Kiểm tra chất lượng video", value=bool(config.DEFAULT_QUALITY_GATE))
        custom_encoding = st.checkbox(
            "Tùy chỉnh bộ mã hóa",
            value=False,
            help="Tắt để giữ nguyên cấu hình mã hóa đã chọn.",
        )
        video_codec = st.text_input("Bộ mã hóa video", value=str(config.DEFAULT_VIDEO_CODEC), disabled=not custom_encoding)
        audio_codec = st.text_input("Bộ mã hóa âm thanh", value=str(config.DEFAULT_AUDIO_CODEC), disabled=not custom_encoding)
        audio_bitrate = st.text_input("Tốc độ bit âm thanh", value=str(config.DEFAULT_AUDIO_BITRATE), disabled=not custom_encoding)
        video_preset = st.text_input("Thiết lập mã hóa video", value=str(config.DEFAULT_PRESET), disabled=not custom_encoding)
        video_crf = st.number_input("CRF", min_value=0, max_value=63, value=int(config.DEFAULT_CRF), step=1, disabled=not custom_encoding)
        video_fps = st.number_input("FPS", min_value=1, max_value=120, value=int(config.DEFAULT_FPS), step=1, disabled=not custom_encoding)
        video_tune = st.text_input("Tinh chỉnh video", value=str(config.DEFAULT_TUNE_STILLIMAGE), disabled=not custom_encoding)
        video_movflags = st.text_input("Cờ movflags cho MP4", value=str(config.DEFAULT_MOVFLAGS), disabled=not custom_encoding)
    return {
        "encoding_profile": encoding_profile,
        "loudness_profile": loudness_profile,
        "quality_gate": bool(quality_gate),
        "video_codec": video_codec if custom_encoding else None,
        "audio_codec": audio_codec if custom_encoding else None,
        "audio_bitrate": audio_bitrate if custom_encoding else None,
        "video_preset": video_preset if custom_encoding else None,
        "video_crf": int(video_crf) if custom_encoding else None,
        "video_fps": int(video_fps) if custom_encoding else None,
        "video_tune": video_tune if custom_encoding else None,
        "video_movflags": video_movflags if custom_encoding else None,
    }


def render_video_controls() -> tuple[str, str, str, float]:
    state = st.session_state
    modes = {"static": "Ảnh tĩnh", "slideshow": "Trình chiếu"}
    aspects = {"16x9": "16:9 – Ngang", "9x16": "9:16 – Dọc"}
    timings = {"auto": "Tự động", "scene": "Theo cảnh", "zone": "Theo vùng nội dung", "fixed": "Cố định"}
    default_mode = config.DEFAULT_RENDER_MODE if config.DEFAULT_RENDER_MODE in modes else "slideshow"
    # Read widget changes before allocating the row. Keep hidden inputs across Streamlit cleanup.
    mode = state.get("video_render_mode", default_mode)
    timing = state.get("slideshow_timeline_mode", state.get("video_saved_timing", "auto"))
    duration = state.get("video_saved_duration", 60.0)
    count = 2 if mode == "static" else 4 if timing == "fixed" else 3
    cols = st.columns(count)
    mode = cols[0].radio(
        "Chế độ dựng", list(modes), index=list(modes).index(default_mode),
        format_func=modes.__getitem__, horizontal=True, key="video_render_mode",
    )
    aspect = cols[1].radio(
        "Tỷ lệ khung hình", list(aspects), index=_option_index(list(aspects), config.DEFAULT_ASPECT, default=0),
        format_func=aspects.__getitem__, horizontal=True, key="video_aspect",
    )
    if mode == "slideshow":
        timing = cols[2].selectbox(
            "Thời lượng hiển thị ảnh", list(timings), index=_option_index(list(timings), timing, default=0),
            format_func=timings.__getitem__, key="slideshow_timeline_mode",
            help="Theo cảnh dùng mốc thời gian trong phụ đề SRT kết hợp với kế hoạch hình ảnh hoặc ảnh đánh số theo từng mục phụ đề.",
        )
        state["video_saved_timing"] = timing
        if timing == "fixed":
            duration = cols[3].number_input(
                "Thời lượng mỗi ảnh (giây)", min_value=1.0, value=duration, step=1.0, key="video_duration_per_image",
            )
            state["video_saved_duration"] = duration
    return mode, aspect, timing, duration


def _render_slideshow_behavior_settings(slideshow_timeline_mode: str) -> dict[str, Any]:
    with st.expander("Cài đặt trình chiếu", expanded=False):
        slideshow_match_audio = st.checkbox("Khớp thời lượng trình chiếu với âm thanh", value=bool(config.SLIDESHOW_MATCH_AUDIO))
        cover_first = st.checkbox(
            "Mở đầu bằng ảnh bìa",
            value=bool(config.SLIDESHOW_COVER_FIRST),
            help="Hiện ảnh bìa ở đầu video mà không kéo dài âm thanh.",
        )
        cover_duration = st.number_input(
            "Thời lượng ảnh bìa (giây)",
            min_value=0.5,
            max_value=30.0,
            value=float(config.COVER_DURATION_SECONDS),
            step=0.5,
            disabled=not cover_first,
        )
        outro_last = st.checkbox(
            "Dùng ảnh kết thúc",
            value=bool(config.SLIDESHOW_OUTRO_LAST),
            help="Hiện ảnh kết thúc ở cuối video mà không kéo dài âm thanh.",
        )
        outro_duration = st.number_input(
            "Thời lượng ảnh kết thúc (giây)",
            min_value=0.5,
            max_value=20.0,
            value=float(config.OUTRO_DURATION_SECONDS),
            step=0.5,
            disabled=not outro_last,
        )
        audio_match_epsilon = st.number_input(
            "Sai số đồng bộ âm thanh",
            min_value=0.0,
            max_value=10.0,
            value=float(config.AUDIO_MATCH_EPSILON),
            step=0.1,
        )
        keep_concat_list = st.checkbox("Giữ danh sách ffconcat tạm", value=bool(config.KEEP_CONCAT_LIST))
    return {
        "slideshow_match_audio": bool(slideshow_match_audio),
        "slideshow_timeline_mode": str(slideshow_timeline_mode),
        "zone_aware_slideshow": slideshow_timeline_mode == "zone",
        "cover_first": bool(cover_first),
        "cover_duration": float(cover_duration),
        "outro_last": bool(outro_last),
        "outro_duration": float(outro_duration),
        "audio_match_epsilon": float(audio_match_epsilon),
        "keep_concat_list": bool(keep_concat_list),
    }


def _render_environment_overlay_settings(mode: str) -> dict[str, Any]:
    with st.expander("Hiệu ứng môi trường", expanded=False):
        enabled = st.checkbox(
            "Dùng hiệu ứng môi trường theo truyện",
            value=bool(config.ENVIRONMENT_OVERLAYS_ENABLED),
            disabled=mode != "slideshow",
            help="Tạo hiệu ứng nhẹ theo trường environment của từng đoạn trong story.json.",
        )
        intensity_options = ["subtle", "normal", "cinematic"]
        default_intensity = config.ENVIRONMENT_OVERLAY_INTENSITY
        intensity = st.selectbox(
            "Cường độ",
            options=intensity_options,
            index=_option_index(intensity_options, default_intensity, default=1),
            disabled=not enabled or mode != "slideshow",
        )
        fade = st.number_input(
            "Thời gian chuyển hiệu ứng (giây)",
            min_value=0.0,
            max_value=3.0,
            value=float(config.ENVIRONMENT_OVERLAY_FADE_SECONDS),
            step=0.1,
            disabled=not enabled or mode != "slideshow",
        )
        lens_effects = st.checkbox(
            "Cho phép hiệu ứng lọt sáng và ống kính",
            value=bool(config.ENVIRONMENT_ALLOW_LENS_EFFECTS),
            disabled=not enabled or mode != "slideshow",
        )
        film_grain = st.number_input(
            "Phủ hạt phim trên toàn video",
            min_value=0.0,
            max_value=12.0,
            value=float(config.ENVIRONMENT_GLOBAL_FILM_GRAIN),
            step=0.5,
            disabled=not enabled or mode != "slideshow",
            help="Đặt 0 để tắt hạt phim toàn video. Cường độ vẫn điều khiển hạt phim theo từng môi trường.",
        )
        st.caption("Ảnh bìa và ảnh kết thúc giữ nguyên. Cảnh không xác định được môi trường sẽ không có hiệu ứng.")
    return {
        "environment_overlays": bool(enabled),
        "environment_overlay_intensity": str(intensity),
        "environment_overlay_fade": float(fade),
        "environment_allow_lens_effects": bool(lens_effects),
        "environment_global_film_grain": float(film_grain),
    }


def _render_ffmpeg_debug_settings() -> dict[str, Any]:
    with st.expander("Nhật ký và gỡ lỗi FFmpeg", expanded=False):
        ffmpeg_loglevel = st.selectbox(
            "Mức ghi nhật ký FFmpeg",
            options=_LOGLEVEL_OPTIONS,
            index=_option_index(_LOGLEVEL_OPTIONS, config.FFMPEG_LOGLEVEL, default=4),
        )
        ffmpeg_stats = st.checkbox("Hiện thống kê FFmpeg", value=bool(config.FFMPEG_STATS))
        ffmpeg_stream_log = st.checkbox("Hiện trực tiếp nhật ký FFmpeg", value=bool(config.FFMPEG_STREAM_LOG))
        show_progress = st.checkbox("Đọc tiến độ FFmpeg", value=bool(config.SHOW_PROGRESS))
        stderr_tail_lines = st.number_input("Số dòng cuối của nhật ký lỗi", min_value=1, max_value=500, value=int(config.STDERR_TAIL_LINES), step=1)
        print_ffmpeg_version = st.checkbox("Hiện phiên bản FFmpeg khi kiểm tra công cụ", value=bool(config.PRINT_FFMPEG_VERSION))
        debug_ffmpeg_exe = st.checkbox("Kiểm tra đường dẫn tệp thực thi FFmpeg", value=False)
    return {
        "ffmpeg_loglevel": ffmpeg_loglevel,
        "ffmpeg_stats": bool(ffmpeg_stats),
        "ffmpeg_stream_log": bool(ffmpeg_stream_log),
        "show_progress": bool(show_progress),
        "stderr_tail_lines": int(stderr_tail_lines),
        "print_ffmpeg_version": bool(print_ffmpeg_version),
        "debug_ffmpeg_exe": bool(debug_ffmpeg_exe),
    }


def _render_persistent_history_settings() -> dict[str, Any]:
    with st.expander("Lưu lịch sử", expanded=False):
        history_dir = st.text_input("Thư mục lịch sử tùy chọn", value="")
        history_file = st.text_input("Tệp lịch sử tùy chọn", value="")
        st.caption("Để trống cả hai ô để lưu lịch sử và nhật ký tại ~/.render_video.")
    return {
        "render_video_history_dir": history_dir.strip(),
        "render_video_history_file": history_file.strip(),
    }


def get_video_settings() -> dict[str, Any]:
    from video.gui.state import prepare_package_handoff, prepare_project_path_defaults

    prepare_project_path_defaults()
    prepare_package_handoff()
    mode, aspect, timing, duration_per_image = render_video_controls()
    with st.sidebar:
        from studio.settings_mode import render_settings_mode

        render_settings_mode("video")
        sidebar_slots = {section: st.empty() for section in SIDEBAR_SECTION_ORDER}
        with sidebar_slots[SidebarSection.PROVIDER].container(), st.expander(SidebarSection.PROVIDER, expanded=False):
            provider_descriptors = get_video_provider_descriptors()
            provider_options = list(provider_descriptors)
            selected_provider = normalize_video_provider(st.session_state.get("video_provider"))
            if selected_provider not in provider_options:
                selected_provider = provider_options[0]
            selected_provider = st.selectbox(
                "Nhà cung cấp video",
                options=provider_options,
                index=provider_options.index(selected_provider),
                key="video_provider",
                format_func=lambda provider_id: provider_descriptors[provider_id].label,
            )
            provider_descriptor = provider_descriptors[selected_provider]
            st.caption(provider_descriptor.description)
            provider_settings = provider_descriptor.render_sidebar()
            provider_values = provider_settings.as_dict()

        with sidebar_slots[SidebarSection.INPUTS_OUTPUTS].container(), st.expander(SidebarSection.INPUTS_OUTPUTS, expanded=False):
            st.session_state.setdefault("video_input_root", "output")
            input_root = st.text_input("Thư mục nguồn", key="video_input_root")
            st.session_state.setdefault("video_output_dir", "output")
            output_dir = st.text_input("Thư mục đầu ra", key="video_output_dir")

        with sidebar_slots[SidebarSection.ADVANCED].container(key="video_advanced_panel"):
            advanced_settings = {
                **_render_advanced_encoding_settings(aspect),
                **_render_subtitle_style_settings(mode, aspect),
                **_render_slideshow_behavior_settings(timing),
                **_render_environment_overlay_settings(mode),
                **_render_ffmpeg_debug_settings(),
                **_render_persistent_history_settings(),
            }

        with sidebar_slots[SidebarSection.RUNTIME].container():
            _render_dependency_diagnostics(provider_descriptor, provider_values)

    return {
        **provider_values,
        "input_root": input_root,
        "output_dir": output_dir,
        "mode": mode,
        "aspect": aspect,
        "duration_per_image": float(duration_per_image),
        **advanced_settings,
    }


def render_settings_sidebar() -> dict[str, Any]:
    return get_video_settings()


def get_settings() -> dict[str, Any]:
    return get_video_settings()


def render_settings() -> dict[str, Any]:
    return get_video_settings()


def render_sidebar() -> dict[str, Any]:
    return render_settings_sidebar()
