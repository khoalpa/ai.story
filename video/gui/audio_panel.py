import json
from pathlib import Path

import streamlit as st

from video.handoff import read_audio_handoff


def render_audio_panel(tr, field) -> None:
    st.markdown(tr("#### 1. Âm thanh", "#### 1. Audio"))
    field("manifest", tr("Manifest bàn giao Audio", "Audio handoff manifest"), key="video_audio_handoff_manifest")
    if st.button(tr("Nạp bản bàn giao Audio", "Load audio handoff"), key="video_load_audio_handoff", width="stretch"):
        try:
            audio_manifest = str(st.session_state.get("video_audio_handoff_manifest") or "").strip()
            if not audio_manifest:
                raise ValueError("Hãy nhập đường dẫn manifest bàn giao Audio.")
            incoming_audio = read_audio_handoff(Path(audio_manifest))
            st.session_state["video_audio_input"] = str(incoming_audio.audio)
            st.session_state["video_subtitle_input"] = str(incoming_audio.subtitle or "")
            st.success("Đã nạp bản bàn giao Audio.")
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            st.error(f"Không thể nạp bản bàn giao Audio: {exc}")
    field("audio", tr("Tệp audio", "Audio file"), key="video_audio_input")
    field("subtitle", tr("Tệp phụ đề (để trống để tự dò theo audio)", "Subtitles (auto-detect if blank)"),
          key="video_subtitle_input", manual=True)
    field("story_json", tr("Tệp kịch bản (để trống để tự tìm)", "Script (auto-detect if blank)"),
          key="video_story_json_input", manual=True)
