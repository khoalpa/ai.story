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
    if state.get(CANONICAL_PROJECT_SOURCE_KEY) == source and cached:
        return cached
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
        f"{metadata['title']} · {metadata['package_type']} · Stage {metadata['stage']} "
        f"· {metadata['status']} · Payload {metadata['prompt_version']} · narration.txt"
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

    tab_plain, tab_canonical, tab_raw = st.tabs(["Plain Script", "Canonical JSON", "Raw Text"])

    with tab_plain:
        _sync_editor_state(PLAIN_SCRIPT_TEXT_KEY, "plain_script_editor")
        uploaded_plain = st.file_uploader("Upload plain script (.txt)", type=["txt"], key="plain_script_upload")
        _load_uploaded_text(uploaded_plain, PLAIN_SCRIPT_TEXT_KEY, "plain_script_editor")

        st.text_area(
            "Plain script",
            height=460,
            key="plain_script_editor",
        )
        session = audio_session()
        session.plain_script_text = st.session_state.get("plain_script_editor", "") or ""
        validation = validate_script(session.plain_script_text.splitlines())

        if not session.plain_script_text.strip():
            st.info("Chưa có kịch bản. Hãy nạp story.json hoặc nhập Plain script để bắt đầu.")
        elif validation.errors:
            st.error(
                f"Syntax check found {len(validation.errors)} error(s). "
                "Fix them before sending this script to the Run panel."
            )
            st.dataframe(_issue_rows(validation.errors), width="stretch", hide_index=True)
        elif session.plain_script_text.strip():
            st.success("Syntax check passed. This script can be sent to the Run panel.")

        if validation.warnings:
            with st.expander(f"Warnings ({len(validation.warnings)})"):
                st.dataframe(_issue_rows(validation.warnings), width="stretch", hide_index=True)

        cols = st.columns(2)
        with cols[0]:
            if st.button(
                "Use this plain script",
                width="stretch",
                disabled=not validation.ok,
                help="Fix the syntax errors shown above before continuing." if not validation.ok else None,
            ):
                session = audio_session()
                selected_text = session.plain_script_text
                session.last_plain_script = selected_text
                session.run_plain_text = selected_text
                st.session_state["pending_run_plain_text"] = selected_text
                st.success("Updated the Run panel.")
                st.rerun()
        with cols[1]:
            st.download_button(
                "Download plain script",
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
            "Canonical JSON",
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
            if st.button("Convert canonical -> plain", width="stretch"):
                try:
                    plain_text = convert_canonical_to_plain_text(st.session_state.get("canonical_json_text", "") or "")
                except Exception as exc:
                    render_user_message(
                        UserMessage(
                            level="error",
                            title="Could not convert canonical to plain script",
                            body="The current canonical JSON is invalid or missing required fields.",
                            technical_details=str(exc),
                        ),
                        show_details=True,
                    )
                else:
                    st.session_state[PENDING_PLAIN_SCRIPT_KEY] = plain_text
                    st.rerun()
        with canonical_actions[1]:
            if st.button("Convert canonical -> raw", width="stretch"):
                try:
                    raw_text = convert_canonical_to_raw_text(st.session_state.get("canonical_json_text", "") or "")
                except Exception as exc:
                    render_user_message(
                        UserMessage(
                            level="error",
                            title="Could not convert canonical to raw text",
                            body="The current canonical JSON is invalid or missing required fields.",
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
        uploaded_raw = st.file_uploader("Upload raw text", type=["txt", "md"], key="raw_upload")
        _load_uploaded_text(uploaded_raw, "raw_text", "raw_editor")

        c1, c2, c3, c4 = st.columns(4)
        with c1:
            default_raw_title = st.session_state.get("raw_title") or st.session_state.get("workspace_title", "")
            raw_title = st.text_input("Title", key="raw_title", value=default_raw_title)
        with c2:
            raw_default_voice = st.selectbox("Default voice tag", ["NARRATOR", "FEMALE", "MALE"])
        with c3:
            raw_default_lang = st.selectbox("Default language tag", ["VI", "EN"])
        with c4:
            include_header = st.checkbox("Include header", value=True)

        st.text_area("Raw text", height=430, key="raw_editor")
        st.session_state["raw_text"] = st.session_state.get("raw_editor", "") or ""

        if st.button("Convert raw -> plain", width="stretch"):
            plain_text = convert_raw_to_plain_text(
                st.session_state.get("raw_text", "") or "",
                title=raw_title,
                default_voice=raw_default_voice,
                default_lang=raw_default_lang,
                include_header=include_header,
            )
            st.session_state[PENDING_PLAIN_SCRIPT_KEY] = plain_text
            st.rerun()
