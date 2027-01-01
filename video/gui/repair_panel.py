"""Streamlit callbacks run before input widgets are rebuilt."""
from pathlib import Path
from zipfile import BadZipFile

import streamlit as st

from video.gui.state import capture_project_path_defaults

_FAILURES = (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, BadZipFile, RuntimeError)


def sync_paths(root, aspect, keys):
    from studio.project_context import project_path_defaults

    state = st.session_state
    defaults = project_path_defaults(root, aspect=aspect)
    manual = state.get("video_manual_aspect_paths", {})
    for key in keys:
        state[key] = defaults[key]
        manual.pop(key, None)
        state.get("video_explicit_blanks", set()).discard(key)
        state.pop(key + "_manual", None)
    # A previously consumed Audio Studio result must not undo an explicit repair.
    for key, incoming, marker in (
        ("video_audio_input", "workspace_audio_output_path", "workspace_video_last_auto_audio_input"),
        ("video_subtitle_input", "workspace_audio_srt_path", "workspace_video_last_auto_subtitle_input"),
    ):
        if key in keys:
            state[marker] = state.get(incoming, "")
    state.pop("video_story_package_status", None)
    state.pop("video_story_package_error", None)
    state.pop("video_restore_preview", None)
    capture_project_path_defaults(state)
    state["video_repair_notice"] = "Đã đồng bộ đường dẫn."


def _restore(root, aspect, mode, expected, keys):
    from video.gui.input_recovery import restore

    try:
        backup = restore(root, mode, expected, aspect)
        sync_paths(root, aspect, keys)
        st.session_state["video_repair_notice"] = f"Đã khôi phục {len(expected)} tệp. Bản sao lưu tại {backup}"
    except _FAILURES as exc:
        st.session_state.pop("video_restore_preview", None)
        st.session_state["video_repair_error"] = str(exc)


def _audio_workspace():
    st.session_state["studio_workspace"] = "Audio Studio"


def render_repairs(inputs, settings):
    state = st.session_state
    if error := state.pop("video_repair_error", None):
        st.error(error)
    if notice := state.pop("video_repair_notice", None):
        if inputs["errors"]:
            st.info(notice)
        else:
            st.success(f"{notice} Sẵn sàng dựng video.")
    if not inputs["errors"]:
        state.pop("video_restore_preview", None)
        return
    root = Path(settings.get("input_root") or state.get("studio_project_data_dir") or "output").resolve()
    if not state.get("video_lock_to_audio_handoff") and state.get("studio_project_data_dir"):
        root = Path(state["studio_project_data_dir"]).resolve()
    aspect = settings["aspect"]
    if not inputs.get("audio") or not inputs["audio"].is_file() or inputs.get("timeline_error"):
        st.caption("Nếu thiếu âm thanh hoặc phụ đề lệch lời kể, hãy render lại trong Audio Studio.")
        if "studio_workspace" in state:
            st.button("Mở Audio Studio", on_click=_audio_workspace, key="video_repair_audio")
    if not (root / "package.json").is_file():
        st.button("Kiểm tra lại", key="video_retry")
        return
    from studio.project_context import project_path_defaults
    from video.gui.input_recovery import candidate, preview

    defaults = project_path_defaults(root, aspect=aspect)
    groups = {
        "Kịch bản và kế hoạch cảnh": ("video_story_json_input", "video_visual_plan_input"),
        "Thư mục ảnh cảnh": ("video_input_scenes_dir", "video_auto_scenes_dir"),
        "Ảnh mở đầu": ("video_input_cover_path", "video_auto_cover_path"),
        "Ảnh kết thúc": ("video_input_outro_path", "video_auto_outro_path"),
        "Âm thanh": ("video_audio_input",), "Phụ đề": ("video_subtitle_input",),
        "MP4 đầu ra": ("video_output_input", "video_auto_output_path", "video_output_dir"),
        "Thư mục dự án": ("video_input_root", "video_story_package_input", "video_audio_handoff_manifest"),
    }
    keys = tuple(key for group in groups.values() for key in group)
    st.caption(f"Đồng bộ theo {root} · {aspect}. Sửa tất cả sẽ đặt lại các đường dẫn tùy chỉnh.")
    for label, group in groups.items():
        diff = [k for k in group if not k.startswith("video_auto_") and state.get(k) != defaults[k]]
        if diff:
            left, right = st.columns([4, 1])
            left.write(label)
            for key in diff:
                left.caption(f"{state.get(key) or 'Trống'} → {defaults[key] or 'Tự dò'}")
            right.button("Sửa lỗi", key="repair_" + group[0], on_click=sync_paths, args=(root, aspect, group))
    first, second = st.columns(2)
    first.button("Sửa tất cả lỗi", key="video_repair_all", on_click=sync_paths,
                 args=(root, aspect, keys), width="stretch")
    second.button("Kiểm tra lại", key="video_retry", width="stretch")
    with st.expander("Khôi phục tệp và sửa metadata"):
        st.caption("Chỉ kiểm tra khi bấm nút. Giữ nguyên WAV, SRT, ảnh mở đầu, ảnh kết thúc và MP4.")
        for mode, label in (("zip", "Đối chiếu package.zip cuối"), ("metadata", "Kiểm tra sửa SHA-256 theo manifest")):
            if st.button(label, key="video_check_" + mode):
                state.pop("video_restore_preview", None)
                try:
                    changes = candidate(root, mode, aspect)
                    if changes:
                        state["video_restore_preview"] = (root, aspect, mode, preview(root, changes))
                    else:
                        st.info("Các tệp đầu vào đã khớp gói cuối.")
                except _FAILURES as exc:
                    st.error(f"Không thể khôi phục tự động. {exc}")
        pending = state.get("video_restore_preview")
        if pending and pending[:2] == (root, aspect):
            _, _, mode, expected = pending
            st.warning("Các tệp sau sẽ được sao lưu trước khi ghi. Đường dẫn video sẽ được đặt lại.")
            for name, (old, _) in expected.items():
                st.write(("Thay thế " if old else "Bổ sung ") + name)
            st.button("Xác nhận khôi phục", on_click=_restore, args=(root, aspect, mode, expected, keys))
            st.button("Hủy khôi phục", on_click=state.pop, args=("video_restore_preview", None))
