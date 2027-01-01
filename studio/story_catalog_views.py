"""Shared Story/Summary catalog workspace."""

from __future__ import annotations

from pathlib import Path

from studio.project_context import CATALOG_DIRECTORY_KEY, choose_catalog_directory
from studio.story_catalog import DEFAULT_CATALOG_ROOT
from studio.unified_catalog import render_unified_catalog


def render_story_catalog_workspace() -> None:
    import streamlit as st

    state = st.session_state
    state.setdefault(CATALOG_DIRECTORY_KEY, str(DEFAULT_CATALOG_ROOT.resolve()))
    left, right = st.columns([5, 1])
    left.text_input("Thư mục danh mục truyện và bản tóm tắt", key=CATALOG_DIRECTORY_KEY)
    if right.button("Chọn thư mục…", width="stretch"):
        choose_catalog_directory(state)
        st.rerun()
    if state.get("story_catalog_directory_error"):
        st.error(state["story_catalog_directory_error"])
    st.caption("Đối chiếu bản tóm tắt với truyện dựa trên mã SHA-256 trùng khớp.")
    render_unified_catalog(
        st, Path(str(state[CATALOG_DIRECTORY_KEY])), state, key="studio_unified_catalog"
    )


__all__ = ["render_story_catalog_workspace"]
