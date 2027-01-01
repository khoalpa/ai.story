import streamlit as st


def render_video_panel(tr, _mark_aspect_path) -> None:
    st.markdown("#### 3. Video")
    st.text_input(tr("MP4 đầu ra", "Output MP4"), key="video_output_input", on_change=_mark_aspect_path, args=("video_output_input",))
