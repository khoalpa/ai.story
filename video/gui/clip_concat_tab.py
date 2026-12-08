"""Render the clip concatenation controls and local path picker."""
from pathlib import Path
from typing import Any

import streamlit as st

from video.app_api import ConcatClipsRequest
from video.clip_concat import discover_clips
from video.error_handling import USER_FACING_EXCEPTIONS, format_user_facing_error
from video.gui.panel_utils import render_download_button_from_path
from video.gui.progress_details import format_duration
from video.gui.service import run_concat_job


def _existing_picker_directory(path_value: str) -> str:
    candidate = Path(str(path_value or "").strip()).expanduser()
    if candidate.is_file():
        return str(candidate.parent)
    if candidate.is_dir():
        return str(candidate)
    for parent in candidate.parents:
        if parent.is_dir():
            return str(parent)
    return str(Path.cwd())


def _choose_local_path(*, state_key: str, directory: bool) -> None:
    root = None
    try:
        from tkinter import Tk, filedialog

        root = Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        initial_dir = _existing_picker_directory(str(st.session_state.get(state_key) or ""))
        if directory:
            selected = filedialog.askdirectory(parent=root, initialdir=initial_dir, mustexist=True)
        else:
            selected = filedialog.askopenfilename(
                parent=root,
                initialdir=initial_dir,
                filetypes=[
                    ("Image files", "*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff"),
                    ("All files", "*.*"),
                ],
            )
        if selected:
            st.session_state[state_key] = selected
        st.session_state.pop("video_path_picker_error", None)
    except Exception as exc:
        st.session_state["video_path_picker_error"] = f"Could not open the path picker: {exc}"
    finally:
        if root is not None:
            root.destroy()


def render_concat_tab(settings: dict[str, Any]) -> None:
    st.subheader("Ghép nhiều clip")
    st.caption(
        "Tự tìm clip_0001.mp4, clip_0002.mp4, ...; ghép nhanh khi tương thích "
        "hoặc tự chuẩn hóa khi thông số khác nhau."
    )
    clips_dir_cols = st.columns([4.0, 1.35], vertical_alignment="bottom")
    clips_dir_value = clips_dir_cols[0].text_input(
        "Thư mục clip", key="concat_clips_dir", placeholder="output/clips"
    )
    clips_dir_cols[1].button(
        "Chọn thư mục",
        key="concat_select_clips_directory",
        width="stretch",
        on_click=_choose_local_path,
        kwargs={"state_key": "concat_clips_dir", "directory": True},
    )
    if picker_error := st.session_state.get("video_path_picker_error"):
        st.error(str(picker_error))
    pattern = st.text_input("Mẫu tên file", value="clip_*", key="concat_pattern")
    output_value = st.text_input(
        "File MP4 đầu ra", key="concat_output", placeholder="output/final.mp4"
    )
    col_strategy, col_audio, col_aspect = st.columns(3)
    with col_strategy:
        strategy = st.selectbox(
            "Cách ghép", ["auto", "copy", "normalize"], key="concat_strategy"
        )
    with col_audio:
        audio_mode = st.selectbox(
            "Âm thanh", ["keep", "mute"], key="concat_audio_mode"
        )
    with col_aspect:
        aspect = st.selectbox(
            "Tỷ lệ khi chuẩn hóa", ["16x9", "9x16"], key="concat_aspect"
        )

    clips: list[Path] = []
    input_error = ""
    if clips_dir_value.strip():
        try:
            clips = discover_clips(Path(clips_dir_value.strip()), pattern.strip() or "clip_*")
        except ValueError as exc:
            input_error = str(exc)
    if input_error:
        st.error(input_error)
    elif clips_dir_value.strip():
        st.write(f"Đã tìm thấy **{len(clips)}** clip.")
        if clips:
            st.dataframe(
                [{"Thứ tự": index, "Tên clip": path.name} for index, path in enumerate(clips, 1)],
                width="stretch",
                hide_index=True,
            )
        else:
            st.warning("Không tìm thấy clip phù hợp với mẫu tên file.")

    disabled = bool(input_error or not clips or not output_value.strip())
    if st.button("Ghép clip", type="primary", width="stretch", disabled=disabled):
        progress = st.progress(0, text="Đang kiểm tra clip...")

        def update_progress(percent: float, message: str) -> None:
            progress.progress(max(0, min(100, int(percent))), text=message)

        request = ConcatClipsRequest(
            clips_dir=Path(clips_dir_value.strip()),
            pattern=pattern.strip() or "clip_*",
            output=Path(output_value.strip()),
            strategy=str(strategy),
            audio_mode=str(audio_mode),
            aspect=str(aspect),
            ffmpeg_exe=str(settings.get("ffmpeg_exe") or "") or None,
            ffprobe_exe=str(settings.get("ffprobe_exe") or "") or None,
        )
        try:
            result = run_concat_job(request, progress_callback=update_progress)
        except USER_FACING_EXCEPTIONS as exc:
            progress.empty()
            st.error(format_user_facing_error(exc))
        else:
            progress.progress(100, text="Ghép clip hoàn tất")
            st.success(
                f"Đã tạo {result.output} bằng chế độ {result.strategy_used}; "
                f"thời lượng dự kiến {format_duration(result.duration_seconds)}."
            )
            render_download_button_from_path(
                "Tải video đã ghép", result.output, mime="video/mp4"
            )
