"""Subtitle style preferences and preview rendering."""

from __future__ import annotations

import re
from html import escape
from typing import Any

import streamlit as st

from video import config
from video.subtitle_filters import resolve_subtitle_alignment
from video.subtitle_fonts import FONT_CHOICES, font_choice_label, font_preview_css

_SUBTITLE_POSITION_OPTIONS = ["bottom", "top"]


_SUBTITLE_ALIGNMENT_OPTIONS = ["left", "center", "right"]


_SUBTITLE_FONT_OPTIONS = list(FONT_CHOICES)


def build_subtitle_preview_html(
    *,
    aspect: str,
    show_subtitles: bool,
    position: str,
    font: str,
    font_size: int,
    text_color: str,
    text_opacity: int,
    outline: int,
    shadow: int,
    outline_color: str,
    outline_opacity: int,
    alignment: int | None,
    margin_l: float,
    margin_r: float,
    margin_v: float,
) -> str:
    """Build a compact, approximate preview of the libass subtitle placement."""
    aspect_ratio = "9 / 16" if aspect == "9x16" else "16 / 9"
    preview_width = "190px" if aspect == "9x16" else "100%"
    safe_font = escape(font if font in _SUBTITLE_FONT_OPTIONS else "Arial", quote=True)
    bundled_font_css = font_preview_css(font)

    def safe_color(value: str, fallback: str) -> str:
        normalized = str(value or "").strip()
        return normalized if re.fullmatch(r"#[0-9a-fA-F]{6}", normalized) else fallback

    safe_text_color = safe_color(text_color, "#FFFFFF")
    text_alpha = min(100, max(0, int(text_opacity))) / 100
    text_red, text_green, text_blue = (
        int(safe_text_color[index:index + 2], 16) for index in (1, 3, 5)
    )
    preview_text_color = f"rgba({text_red},{text_green},{text_blue},{text_alpha:.2f})"
    safe_outline_color = safe_color(outline_color, "#000000")
    opacity = min(100, max(0, int(outline_opacity))) / 100
    red, green, blue = (
        int(safe_outline_color[index:index + 2], 16) for index in (1, 3, 5)
    )
    stroke_color = f"rgba({red},{green},{blue},{opacity:.2f})"
    preview_font_size = min(44, max(10, round(int(font_size) * 1.25)))
    outline_px = min(5, max(0, round(int(outline) * 0.7)))
    shadow_px = min(8, max(0, round(int(shadow) * 0.8)))

    effective_alignment = resolve_subtitle_alignment(
        position,
        str(alignment) if alignment is not None else "",
        srt_compat=True,
    )
    horizontal = {1: "left", 5: "left", 9: "left", 3: "right", 7: "right", 11: "right"}.get(
        effective_alignment, "center"
    )
    vertical = "bottom" if effective_alignment <= 3 else ("top" if effective_alignment <= 7 else "middle")
    vertical_style = (
        f"top:{margin_v}%;"
        if vertical == "top"
        else "top:50%;transform:translateY(-50%);"
        if vertical == "middle"
        else f"bottom:{margin_v}%;"
    )
    shadows: list[str] = []
    if outline_px:
        shadows.extend([
            f"-{outline_px}px 0 {stroke_color}", f"{outline_px}px 0 {stroke_color}",
            f"0 -{outline_px}px {stroke_color}", f"0 {outline_px}px {stroke_color}",
        ])
    if shadow_px:
        shadows.append(f"{shadow_px}px {shadow_px}px rgba(0,0,0,.65)")
    text_shadow = ",".join(shadows) if shadows else "none"
    visibility = "visible" if show_subtitles else "hidden"
    status = (
        f"Alignment {effective_alignment} · {vertical} · margin {margin_v:g}%"
        if show_subtitles else "Subtitles hidden"
    )

    return f"""
<div id="video-subtitle-preview">
  <style>
    {bundled_font_css}
    #video-subtitle-preview {{ margin: .75rem 0 .25rem; }}
    #video-subtitle-preview .vsp-head {{ display:flex;justify-content:space-between;gap:.5rem;margin-bottom:.4rem;font-size:.78rem;color:#6b7280; }}
    #video-subtitle-preview .vsp-frame {{ position:relative;width:{preview_width};max-width:100%;margin:auto;aspect-ratio:{aspect_ratio};overflow:hidden;border-radius:.55rem;background:linear-gradient(145deg,#173f58,#3e727c 52%,#d18a58);box-shadow:0 8px 22px rgba(0,0,0,.18); }}
    #video-subtitle-preview .vsp-frame:before {{ content:"";position:absolute;inset:0;background:radial-gradient(circle at 72% 25%,rgba(255,224,166,.8),transparent 18%),linear-gradient(to top,rgba(0,0,0,.35),transparent 45%); }}
    #video-subtitle-preview .vsp-hills {{ position:absolute;left:-8%;right:-8%;bottom:-3%;height:46%;background:linear-gradient(155deg,transparent 8%,#183c37 9% 35%,#255c4c 36% 58%,#102b29 59%);opacity:.9; }}
    #video-subtitle-preview .vsp-safe {{ position:absolute;inset:5%;border:1px dashed rgba(255,255,255,.45);border-radius:.2rem; }}
    #video-subtitle-preview .vsp-text {{ position:absolute;z-index:2;left:{margin_l}%;right:{margin_r}%;{vertical_style}visibility:{visibility};text-align:{horizontal};color:{preview_text_color};font-family:'{safe_font}',sans-serif;font-size:{preview_font_size}px;font-weight:600;line-height:1.25;text-shadow:{text_shadow};overflow-wrap:anywhere; }}
  </style>
  <div class="vsp-head"><strong>Live preview</strong><span>{escape(status)}</span></div>
  <div class="vsp-frame" role="img" aria-label="Subtitle position preview for {escape(aspect)} video">
    <div class="vsp-hills"></div><div class="vsp-safe"></div>
    <div class="vsp-text">Đây là nội dung subtitle mẫu trên video</div>
  </div>
</div>
"""


def _safe_ui_call(name: str, *args, **kwargs):
    fn = getattr(st, name, None)
    if callable(fn):
        return fn(*args, **kwargs)
    return None


def _option_index(options: list[str], value: object, default: int = 0) -> int:
    try:
        return options.index(str(value))
    except ValueError:
        return default


def default_subtitle_font_size(mode: str, aspect: str) -> int:
    return 8 if mode == "slideshow" and aspect == "9x16" else 12


def default_subtitle_position(mode: str, aspect: str) -> str:
    return "top" if mode == "slideshow" and aspect == "9x16" else "bottom"


def subtitle_alignment_value(alignment: str) -> int:
    return {"left": 1, "center": 2, "right": 3}.get(str(alignment).lower(), 2)


def should_update_subtitle_position(
    *, mode: str, current: str, suggested: str, previous_suggestion: str
) -> bool:
    return (
        mode == "slideshow"
        and current in {"", previous_suggestion, "top", "bottom"}
        and current != suggested
    )


def should_update_subtitle_font_size(
    *, mode: str, current: int, suggested: int, previous_suggestion: int
) -> bool:
    return (
        mode == "slideshow"
        and current in {previous_suggestion, 8, 12}
        and current != suggested
    )


def _sync_subtitle_font_size_default(mode: str, aspect: str) -> None:
    suggested = default_subtitle_font_size(mode, aspect)
    previous = int(st.session_state.get("video_auto_subtitle_font_size", 12))
    current = int(st.session_state.get("subtitle_font_size", suggested))
    if should_update_subtitle_font_size(
        mode=mode,
        current=current,
        suggested=suggested,
        previous_suggestion=previous,
    ):
        st.session_state["subtitle_font_size"] = suggested
    else:
        st.session_state.setdefault("subtitle_font_size", suggested)
    st.session_state["video_auto_subtitle_font_size"] = suggested


def _sync_subtitle_position_default(mode: str, aspect: str) -> None:
    suggested = default_subtitle_position(mode, aspect)
    previous = str(st.session_state.get("video_auto_subtitle_position") or "bottom")
    current = str(st.session_state.get("subtitle_position") or suggested)
    if should_update_subtitle_position(
        mode=mode,
        current=current,
        suggested=suggested,
        previous_suggestion=previous,
    ):
        st.session_state["subtitle_position"] = suggested
    else:
        st.session_state.setdefault("subtitle_position", suggested)
    st.session_state["video_auto_subtitle_position"] = suggested


def _render_subtitle_style_settings(mode: str, aspect: str) -> dict[str, Any]:
    _sync_subtitle_font_size_default(mode, aspect)
    _sync_subtitle_position_default(mode, aspect)
    with st.expander("Kiểu phụ đề", expanded=False):
        show_subtitles = st.checkbox(
            "Hiển thị phụ đề trên video",
            value=True,
            help="Tắt để dựng video không gắn phụ đề trực tiếp lên hình.",
        )
        st.caption("SRT có nhiều câu sẽ hiện lần lượt từng câu, chia thời gian theo độ dài chữ. Mốc chuyển cảnh vẫn dùng phụ đề gốc.")
        st.markdown("**Vị trí**")
        subtitle_position = st.selectbox(
            "Vị trí phụ đề",
            options=_SUBTITLE_POSITION_OPTIONS,
            format_func={"bottom": "Dưới", "top": "Trên"}.__getitem__,
            key="subtitle_position",
            disabled=not show_subtitles,
        )
        subtitle_alignment_choice = st.selectbox(
            "Căn lề",
            options=_SUBTITLE_ALIGNMENT_OPTIONS,
            format_func={"left": "Trái", "center": "Giữa", "right": "Phải"}.__getitem__,
            index=_SUBTITLE_ALIGNMENT_OPTIONS.index("center"),
            help="Căn chữ theo chiều ngang. Vị trí phụ đề quyết định chữ nằm trên hay dưới.",
            disabled=not show_subtitles,
        )
        subtitle_margin_v = st.number_input(
            "Lề dọc (%)",
            min_value=0.0,
            max_value=50.0,
            value=3.0 if aspect == "9x16" else 2.0,
            step=0.5,
            help="Khoảng cách đến mép trên hoặc dưới đã chọn.",
            disabled=not show_subtitles,
        )
        subtitle_margin_horizontal = st.number_input(
            "Lề an toàn hai bên (%)",
            min_value=0.0,
            max_value=50.0,
            value=4.0,
            step=0.5,
            help="Khoảng cách an toàn bằng nhau ở hai bên.",
            disabled=not show_subtitles,
        )

        st.markdown("**Kiểu chữ**")
        subtitle_font_size = st.number_input(
            "Cỡ chữ phụ đề",
            min_value=1,
            max_value=200,
            step=1,
            key="subtitle_font_size",
            disabled=not show_subtitles,
        )
        default_background_opacity = max(
            0,
            min(100, int(config.DEFAULT_SUBTITLE_BACKGROUND_OPACITY)),
        )
        subtitle_font = st.selectbox(
            "Phông chữ phụ đề",
            options=_SUBTITLE_FONT_OPTIONS,
            index=_option_index(_SUBTITLE_FONT_OPTIONS, config.DEFAULT_SUBTITLE_FONT),
            help="Ứng dụng có sẵn phông chữ viết tay và nghệ thuật tiếng Việt. Phông tiêu chuẩn lấy từ hệ thống.",
            format_func=font_choice_label,
            disabled=not show_subtitles,
        )
        text_color_column, text_opacity_column = st.columns(2)
        with text_color_column:
            subtitle_text_color = st.color_picker(
                "Subtitle text color",
                value=str(config.DEFAULT_SUBTITLE_TEXT_COLOR),
                disabled=not show_subtitles,
            )
        with text_opacity_column:
            subtitle_text_opacity = st.slider(
                "Độ đục của chữ (%)", min_value=0, max_value=100, value=100,
                disabled=not show_subtitles,
            )

        st.markdown("**Độ rõ của chữ**")
        subtitle_outline = st.number_input(
            "Độ dày viền chữ", min_value=0, max_value=20, value=1, step=1,
            disabled=not show_subtitles,
        )
        background_color_column, background_opacity_column = st.columns(2)
        with background_color_column:
            subtitle_background_color = st.color_picker(
                "Subtitle outline color",
                value=str(config.DEFAULT_SUBTITLE_BACKGROUND_COLOR),
                disabled=not show_subtitles,
            )
        with background_opacity_column:
            subtitle_background_opacity = st.slider(
                "Độ đục của viền (%)",
                min_value=0,
                max_value=100,
                value=default_background_opacity,
                help="Điều chỉnh viền quanh từng ký tự. Đặt 0% để viền trong suốt.",
                disabled=not show_subtitles,
            )
        subtitle_alignment = subtitle_alignment_value(subtitle_alignment_choice)
        st.markdown(
            build_subtitle_preview_html(
                aspect=aspect,
                show_subtitles=bool(show_subtitles),
                position=subtitle_position,
                font=subtitle_font,
                font_size=int(subtitle_font_size),
                text_color=subtitle_text_color,
                text_opacity=int(subtitle_text_opacity),
                outline=int(subtitle_outline),
                shadow=0,
                outline_color=subtitle_background_color,
                outline_opacity=int(subtitle_background_opacity),
                alignment=subtitle_alignment,
                margin_l=float(subtitle_margin_horizontal),
                margin_r=float(subtitle_margin_horizontal),
                margin_v=float(subtitle_margin_v),
            ),
            unsafe_allow_html=True,
        )
    return {
        "show_subtitles": bool(show_subtitles),
        "subtitle_position": subtitle_position,
        "subtitle_font": subtitle_font,
        "subtitle_font_size": int(subtitle_font_size),
        "subtitle_text_color": subtitle_text_color,
        "subtitle_text_opacity": int(subtitle_text_opacity),
        "subtitle_outline": int(subtitle_outline),
        "subtitle_shadow": 0,
        "subtitle_background_color": subtitle_background_color,
        "subtitle_background_opacity": int(subtitle_background_opacity),
        "subtitle_alignment": subtitle_alignment,
        "subtitle_margin_l": float(subtitle_margin_horizontal),
        "subtitle_margin_r": float(subtitle_margin_horizontal),
        "subtitle_margin_v": float(subtitle_margin_v),
        "subtitle_force_style": None,
    }
