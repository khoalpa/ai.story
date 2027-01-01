from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, MutableMapping

import streamlit as st

from audio.gui.story_editor import DRAFT_KEY, render_story_editor
from audio.gui.user_messages import UserMessage, render_user_message
from audio.story_package_v416 import (
    load_package_bytes,
    load_project_directory,
    parse_story_text,
)
from audio.validate_plain_script import LineIssue, validate_script
from studio.project_context import PROJECT_DIRECTORY_KEY

from .helpers import (
    convert_canonical_to_plain_text,
    convert_canonical_to_raw_text,
    convert_raw_to_plain_text,
    save_uploaded_text,
)
from .state import (
    PENDING_PLAIN_SCRIPT_KEY,
    PLAIN_SCRIPT_TEXT_KEY,
    audio_session,
)

CANONICAL_PROJECT_SOURCE_KEY = "audio_canonical_project_source"


def _queue_plain_script_from_canonical(state: MutableMapping[str, Any], canonical_text: str) -> None:
    """Prepare a validated canonical source for the Plain Script tab on rerun."""
    state[PENDING_PLAIN_SCRIPT_KEY] = convert_canonical_to_plain_text(canonical_text)


def load_project_canonical_default(
    state: MutableMapping[str, Any],
) -> Path | None:
    """Load project story.json once per selected project without clobbering edits."""
    project_text = str(state.get(PROJECT_DIRECTORY_KEY) or "").strip()
    if not project_text:
        return None
    story_path = (Path(project_text).expanduser() / "story.json").resolve()
    source = str(story_path)
    if state.get(CANONICAL_PROJECT_SOURCE_KEY) == source:
        return story_path if story_path.is_file() else None
    if not story_path.is_file():
        return None
    text, inspection = load_project_directory(story_path.parent)
    state["canonical_json_text"] = text
    state["canonical_editor"] = text
    state[CANONICAL_PROJECT_SOURCE_KEY] = source
    state["audio_story_package_kind"] = inspection.get("package_kind", "STORY")
    state["audio_story_package_stage"] = inspection.get("stage")
    state[DRAFT_KEY] = False
    state.pop("audio_story_editor_error", None)
    _queue_plain_script_from_canonical(state, text)
    return story_path


def load_project_narration(state: MutableMapping[str, Any], root: Path) -> dict:
    from studio.overview_package import load_package_overview

    source = str((root / "narration.txt").resolve())
    cached = state.get("audio_project_narration")
    folder = state.get("_selected_audio_folder") if state.get("_using_story_profile") else None
    # Bind the cached projection to the small source files and selected voice map,
    # without re-reading every scene image or clobbering manual edits.
    fingerprint = hashlib.sha256()
    for filename in ("package.json", "content.json", "narration.txt", "manifest.json"):
        path = root / filename
        if path.is_file():
            fingerprint.update(filename.encode("utf-8") + b"\0" + hashlib.sha256(path.read_bytes()).digest())
    if folder:
        voice_map = Path(folder) / "character_voices.json"
        if voice_map.is_file():
            fingerprint.update(hashlib.sha256(voice_map.read_bytes()).digest())
    signature = fingerprint.hexdigest()
    if state.get(CANONICAL_PROJECT_SOURCE_KEY) == source and cached:
        if cached.get("preset_folder") == folder and cached.get("source_signature") == signature:
            return cached
        if any(state.get(key) not in (None, "", cached["plain_script"])
               for key in (PLAIN_SCRIPT_TEXT_KEY, "plain_script_editor")):
            return {**cached, "package_warnings": [*cached["package_warnings"],
                    "Đã giữ bản sửa tay. Nạp lại dự án để cập nhật nguồn hoặc giọng theo preset."]}
    model = load_package_overview(root, include_documents=True)
    if not model["narration"].strip():
        raise ValueError("narration.txt cần có nội dung văn bản UTF-8.")
    title = model["content"].get("title") or model["content"].get("source_title") or root.name
    metadata = {
        **model["package"],
        "title": title,
        "package_warnings": model["issues"],
        "plain_script": convert_raw_to_plain_text(
            model["narration"], title, "NARRATOR", "VI", True
        ),
    }
    metadata["preset_folder"] = folder
    metadata["source_signature"] = signature
    metadata["script_source"] = "narration.txt"
    if metadata["package_type"] == "SUMMARY":
        from audio.summary_script import (
            canonical_summary_rows,
            read_character_voices,
            render_summary_rows,
        )

        content = model["content"]
        if metadata.get("schema_version") == "1.1.0" and (
                content.get("package_type") != "SUMMARY" or "script" not in content):
            raise ValueError("SUMMARY v1.1.7 thiếu content.json/script hợp lệ")
        rows = canonical_summary_rows(content, model["narration"])
        if rows is not None:
            profile_folder = Path(folder) if folder else None
            voices = read_character_voices(str(profile_folder.parent), profile_folder.name) if profile_folder else {}
            plain, warnings = render_summary_rows(rows, title, voices)
            # Preserve the local engine's explicit-summary-speaker marker.
            metadata["plain_script"] = "# SUMMARY_SPEAKERS\n" + plain
            metadata["package_warnings"] = [*model["issues"], *warnings]
            metadata["script_source"] = "content.json/script"
        elif folder and "script" in content:
            # Preserve the existing legacy preset path exactly for v1.1.6 and earlier.
            from audio.profile_story import summary_lines
            from audio.raw_to_plain_script import build_min_header

            lines, warnings = summary_lines(content, model["narration"], folder)
            metadata["package_warnings"] = [*model["issues"], *warnings]
            if lines:
                metadata["plain_script"] = "# SUMMARY_SPEAKERS\n" + build_min_header(title) + lines
    state[PENDING_PLAIN_SCRIPT_KEY] = metadata["plain_script"]
    state[CANONICAL_PROJECT_SOURCE_KEY] = source
    state["audio_project_narration"] = metadata
    state["canonical_json_text"] = ""
    state["canonical_editor"] = ""
    state[DRAFT_KEY] = False
    return metadata


def render_project_narration_caption(metadata: dict) -> None:
    for warning in metadata.get("package_warnings", []):
        st.warning(warning)
    st.caption(
        f"{metadata['title']} · {metadata['package_type']} · Giai đoạn {metadata['stage']} "
        f"· {metadata['status']} · Phiên bản {metadata['prompt_version']} · {metadata.get('script_source', 'narration.txt')}"
    )


def _sync_editor_state(state_key: str, editor_key: str) -> None:
    if editor_key not in st.session_state:
        st.session_state[editor_key] = st.session_state.get(state_key, "")


def _save_canonical_widget() -> None:
    st.session_state["canonical_json_text"] = st.session_state.get("canonical_editor", "") or ""
    st.session_state[DRAFT_KEY] = True


def _load_uploaded_text(uploaded_file, state_key: str, editor_key: str) -> None:
    if uploaded_file is None:
        return
    text = save_uploaded_text(uploaded_file)
    st.session_state[state_key] = text
    st.session_state[editor_key] = text


def _load_uploaded_story_package(uploaded_file) -> None:
    if uploaded_file is None:
        return
    text, inspection = load_package_bytes(uploaded_file.getvalue())
    st.session_state["canonical_json_text"] = text
    st.session_state["canonical_editor"] = text
    st.session_state["audio_story_package_stage"] = inspection.get("stage")
    _queue_plain_script_from_canonical(st.session_state, text)


def _apply_pending_plain_script() -> None:
    session = audio_session()
    pending = st.session_state.pop(PENDING_PLAIN_SCRIPT_KEY, None)
    if pending is not None:
        session.plain_script_text = pending
        session.plain_script_editor = pending
        session.last_plain_script = pending


def _issue_rows(issues: list[LineIssue]) -> list[dict[str, object]]:
    return [
        {
            "Line": issue.line_no if issue.line_no > 0 else "Whole script",
            "Message": issue.message,
            "Source": issue.line_text,
        }
        for issue in issues
    ]


def script_package_type(state: MutableMapping[str, Any], root: Path, text: str) -> str:
    # Uploaded or manually replaced scripts must not inherit a cached summary.
    metadata = state.get("audio_project_narration") or {}
    if (metadata.get("package_type") == "SUMMARY"
            and state.get(CANONICAL_PROJECT_SOURCE_KEY) == str((root / "narration.txt").resolve())
            and (root / "package.json").is_file()
            and text.strip() == metadata["plain_script"].strip()):
        return "SUMMARY"
    return "STORY"


def render_workspace_tab() -> None:
    root = Path(str(st.session_state.get(PROJECT_DIRECTORY_KEY) or "output")).expanduser()
    unified = (root / "package.json").is_file()
    if unified:
        try:
            metadata = load_project_narration(st.session_state, root)
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            st.error(f"Không thể nạp lời kể từ gói: {exc}")
            return
        render_project_narration_caption(metadata)
    _apply_pending_plain_script()

    tab_plain, tab_canonical, tab_raw = st.tabs(["Kịch bản văn bản", "JSON chuẩn", "Văn bản gốc"])

    with tab_plain:
        _sync_editor_state(PLAIN_SCRIPT_TEXT_KEY, "plain_script_editor")
        uploaded_plain = st.file_uploader("Tải kịch bản văn bản lên (.txt)", type=["txt"], key="plain_script_upload")
        _load_uploaded_text(uploaded_plain, PLAIN_SCRIPT_TEXT_KEY, "plain_script_editor")

        st.text_area(
            "Kịch bản văn bản",
            height=460,
            key="plain_script_editor",
        )
        session = audio_session()
        session.plain_script_text = st.session_state.get("plain_script_editor", "") or ""
        validation = validate_script(
            session.plain_script_text.splitlines(),
            package_type=script_package_type(st.session_state, root, session.plain_script_text),
        )

        if not session.plain_script_text.strip():
            st.info("Chưa có kịch bản. Hãy nạp story.json hoặc nhập Plain script để bắt đầu.")
        elif validation.errors:
            st.error(
                f"Syntax check found {len(validation.errors)} error(s). "
                "Fix them before sending this script to the Run panel."
            )
            st.dataframe(_issue_rows(validation.errors), width="stretch", hide_index=True)
        elif session.plain_script_text.strip():
            st.success("Cú pháp hợp lệ. Bạn có thể chuyển kịch bản sang mục Kết xuất.")

        if validation.warnings:
            with st.expander(f"Warnings ({len(validation.warnings)})"):
                st.dataframe(_issue_rows(validation.warnings), width="stretch", hide_index=True)

        cols = st.columns(2)
        with cols[0]:
            if st.button(
                "Dùng kịch bản này",
                width="stretch",
                disabled=not validation.ok,
                help="Hãy sửa các lỗi cú pháp ở trên trước khi tiếp tục." if not validation.ok else None,
            ):
                session = audio_session()
                selected_text = session.plain_script_text
                session.last_plain_script = selected_text
                session.run_plain_text = selected_text
                st.session_state["pending_run_plain_text"] = selected_text
                st.success("Đã cập nhật mục Kết xuất.")
                st.rerun()
        with cols[1]:
            st.download_button(
                "Tải kịch bản văn bản",
                data=audio_session().plain_script_text.encode("utf-8"),
                file_name="script.txt",
                mime="text/plain",
                width="stretch",
            )
    with tab_canonical:
        project_story: Path | None = None
        try:
            project_story = None if unified else load_project_canonical_default(st.session_state)
        except (OSError, UnicodeError, ValueError) as exc:
            st.warning(f"Không thể đọc story.json từ Thư mục dữ liệu dự án: {exc}")
        if st.session_state.get(PENDING_PLAIN_SCRIPT_KEY) is not None:
            st.rerun()
        _sync_editor_state("canonical_json_text", "canonical_editor")
        if project_story is not None:
            package_kind = st.session_state.get("audio_story_package_kind", "STORY")
            label = (
                "Summary package đã xác minh · story.json projection"
                if package_kind == "SUMMARY"
                else "Gói prompt v5/v4 legacy đã kiểm tra"
            )
            st.caption(f"{label} từ Thư mục dữ liệu dự án · `{project_story}`")
        uploaded_canonical = st.file_uploader(
            "Tải story.json hoặc gói ZIP prompt v4", type=["json", "zip"], key="canonical_upload",
            help="Nhận story schema 4.1.3 từ prompt v5 hoặc v4 legacy; gói cũ hơn không được mở.",
        )
        upload_digest = hashlib.sha256(uploaded_canonical.getvalue()).hexdigest() if uploaded_canonical is not None else None
        if uploaded_canonical is None:
            st.session_state.pop("audio_canonical_upload_digest", None)
        if uploaded_canonical is not None and upload_digest != st.session_state.get("audio_canonical_upload_digest"):
            try:
                if str(uploaded_canonical.name).lower().endswith(".zip"):
                    _load_uploaded_story_package(uploaded_canonical)
                else:
                    text = save_uploaded_text(uploaded_canonical)
                    parse_story_text(text)
                    st.session_state["canonical_json_text"] = text
                    st.session_state["canonical_editor"] = text
                    _queue_plain_script_from_canonical(st.session_state, text)
                st.session_state["audio_canonical_upload_digest"] = upload_digest
                st.session_state[DRAFT_KEY] = False
                st.session_state.pop("audio_story_editor_error", None)
                st.rerun()
            except Exception as exc:
                render_user_message(
                    UserMessage(
                        level="error", title="Không thể mở nguồn truyện",
                        body="Tệp không đúng gói prompt v5/v4 legacy hoặc kiểm tra toàn vẹn thất bại.",
                        technical_details=str(exc),
                    ),
                    show_details=True,
                )

        # Keep draft text separate from Streamlit's disposable widget state.
        st.session_state["canonical_editor"] = st.session_state.get("canonical_json_text", "") or ""
        st.text_area(
            "JSON chuẩn",
            height=460,
            key="canonical_editor",
            on_change=_save_canonical_widget,
        )
        st.session_state["canonical_json_text"] = st.session_state.get("canonical_editor", "") or ""

        with st.expander("Chỉnh từng câu thoại", expanded=False):
            project_root = str(st.session_state.get(PROJECT_DIRECTORY_KEY) or "").strip()
            render_story_editor(Path(project_root).expanduser() if project_root else None)

        canonical_actions = st.columns(2)
        with canonical_actions[0]:
            if st.button("Chuyển JSON chuẩn thành kịch bản", width="stretch"):
                try:
                    plain_text = convert_canonical_to_plain_text(st.session_state.get("canonical_json_text", "") or "")
                except Exception as exc:
                    render_user_message(
                        UserMessage(
                            level="error",
                            title="Không chuyển được JSON chuẩn thành kịch bản",
                            body="JSON hiện tại không hợp lệ hoặc thiếu trường bắt buộc.",
                            technical_details=str(exc),
                        ),
                        show_details=True,
                    )
                else:
                    st.session_state[PENDING_PLAIN_SCRIPT_KEY] = plain_text
                    st.rerun()
        with canonical_actions[1]:
            if st.button("Chuyển JSON chuẩn thành văn bản gốc", width="stretch"):
                try:
                    raw_text = convert_canonical_to_raw_text(st.session_state.get("canonical_json_text", "") or "")
                except Exception as exc:
                    render_user_message(
                        UserMessage(
                            level="error",
                            title="Không chuyển được JSON chuẩn thành văn bản gốc",
                            body="JSON hiện tại không hợp lệ hoặc thiếu trường bắt buộc.",
                            technical_details=str(exc),
                        ),
                        show_details=True,
                    )
                else:
                    st.session_state["raw_text"] = raw_text
                    st.session_state["raw_editor"] = raw_text
                    st.rerun()

    with tab_raw:
        _sync_editor_state("raw_text", "raw_editor")
        uploaded_raw = st.file_uploader("Tải văn bản gốc lên", type=["txt", "md"], key="raw_upload")
        _load_uploaded_text(uploaded_raw, "raw_text", "raw_editor")

        c1, c2, c3, c4 = st.columns(4)
        with c1:
            default_raw_title = st.session_state.get("raw_title") or st.session_state.get("workspace_title", "")
            raw_title = st.text_input("Tiêu đề", key="raw_title", value=default_raw_title)
        with c2:
            raw_default_voice = st.selectbox("Thẻ giọng đọc mặc định", ["NARRATOR", "FEMALE", "MALE"])
        with c3:
            raw_default_lang = st.selectbox("Thẻ ngôn ngữ mặc định", ["VI", "EN"])
        with c4:
            include_header = st.checkbox("Thêm phần đầu", value=True)

        st.text_area("Văn bản gốc", height=430, key="raw_editor")
        st.session_state["raw_text"] = st.session_state.get("raw_editor", "") or ""

        if st.button("Chuyển văn bản gốc thành kịch bản", width="stretch"):
            plain_text = convert_raw_to_plain_text(
                st.session_state.get("raw_text", "") or "",
                title=raw_title,
                default_voice=raw_default_voice,
                default_lang=raw_default_lang,
                include_header=include_header,
            )
            st.session_state[PENDING_PLAIN_SCRIPT_KEY] = plain_text
            st.rerun()
