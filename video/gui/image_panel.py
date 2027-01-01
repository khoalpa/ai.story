import streamlit as st


def render_image_panel(tr, field, _pick_aspect_path) -> None:
    st.markdown(tr("#### 2. Hình ảnh", "#### 2. Images"))
    field("visual_plan_json", tr("Kế hoạch hình ảnh JSON (để trống để tự tìm)", "Visual plan JSON (auto-detect if blank)"),
          key="video_visual_plan_input", manual=True)
    cover_cols = st.columns([4.0, 1.35], vertical_alignment="bottom")
    field("cover", tr("Ảnh mở đầu", "Opening image"), target=cover_cols[0], key="video_input_cover_path")
    cover_cols[1].button(
        tr("Chọn tệp", "Choose file"),
        key="video_select_cover_file",
        width="stretch",
        on_click=_pick_aspect_path,
        kwargs={"state_key": "video_input_cover_path", "directory": False},
    )

    scenes_cols = st.columns([4.0, 1.35], vertical_alignment="bottom")
    field("scenes_dir", tr("Thư mục ảnh cảnh", "Scene folder"), target=scenes_cols[0], key="video_input_scenes_dir")
    scenes_cols[1].button(
        tr("Chọn thư mục", "Choose folder"),
        key="video_select_scenes_directory",
        width="stretch",
        on_click=_pick_aspect_path,
        kwargs={"state_key": "video_input_scenes_dir", "directory": True},
    )

    outro_cols = st.columns([4.0, 1.35], vertical_alignment="bottom")
    field("outro", tr("Ảnh kết thúc", "End screen"), target=outro_cols[0], key="video_input_outro_path")
    outro_cols[1].button(
        tr("Chọn tệp", "Choose file"), key="video_select_outro_file", width="stretch",
        on_click=_pick_aspect_path,
        kwargs={"state_key": "video_input_outro_path", "directory": False},
    )

    if picker_error := st.session_state.get("video_path_picker_error"):
        st.error(str(picker_error))
