from __future__ import annotations

from pathlib import Path


def test_overview_prioritizes_actions_and_collapses_technical_details() -> None:
    source = Path("studio/overview.py").read_text(encoding="utf-8")
    actions = source.index('st.subheader("Việc cần làm tiếp theo")')
    workflow = source.index('with st.expander("Quy trình và bằng chứng kiểm định"')
    assert actions < workflow
    assert 'with st.expander("Chỉ số bổ sung")' in source
    assert 'with st.expander("Tài nguyên, đường dẫn và trạng thái kỹ thuật"' in source
    assert "render_empty_state(" in source


def test_audio_places_a_clear_summary_before_the_primary_action() -> None:
    source = Path("audio/gui/run_panel.py").read_text(encoding="utf-8")
    summary = source.index('st.markdown("#### Xác nhận trước khi render")')
    action = source.index('st.button("Tạo âm thanh"', summary)
    assert summary < action
    assert 'disabled=not plain_text.strip()' in source[action:]
    assert 'st.button("Gửi sang Video"' in source


def test_video_shows_readiness_before_render_and_preview_during_render() -> None:
    source = Path("video/gui/tabs.py").read_text(encoding="utf-8")
    run_tab = source.index("def render_run_tab(")
    checklist = source.index('st.markdown("#### Checklist trước khi render")', run_tab)
    progress = source.index("st.progress(", checklist)
    action = source.index('st.button("Dựng video"', progress)
    preview = source.index("preview_images = _render_preview_images(inputs)", run_tab)
    assert checklist < progress < action < preview
    assert "Xem trước đầu vào" not in source[run_tab:action]
    assert "image_preview(" not in source[run_tab:action]
    assert 'with st.expander("Xem lỗi cần xử lý"' in source[checklist:action]


def test_story_actions_precede_workflow_evidence() -> None:
    source = Path("studio/story_studio.py").read_text(encoding="utf-8")
    overview = source.index("def _render_overview(")
    actions = source.index('st.subheader("Hành động ưu tiên")', overview)
    evidence = source.index('with st.expander("Quy trình, gate và bằng chứng"', actions)
    assert actions < evidence


def test_audio_and_video_keep_technical_details_collapsed() -> None:
    audio = Path("audio/gui/run_panel.py").read_text(encoding="utf-8")
    video = Path("video/gui/tabs.py").read_text(encoding="utf-8")
    assert 'with st.expander("Chi tiết kỹ thuật của kết quả", expanded=False)' in audio
    assert 'with st.expander(f"Nhật ký sự kiện · {len(events)} mục", expanded=False)' in audio
    assert 'with st.expander("Chi tiết kỹ thuật của kết quả", expanded=False)' in video
    assert 'with st.expander("Nhật ký kỹ thuật"' in video


def test_video_inputs_present_three_clear_steps() -> None:
    source = Path("video/gui/tabs.py").read_text(encoding="utf-8")
    inputs = source.index("def render_inputs_tab(")
    run = source.index("def render_run_tab(", inputs)
    body = source[inputs:run]
    position = 0
    for panel, heading in zip(("audio", "image", "video"), ("1. Âm thanh", "2. Hình ảnh", "3. Video")):
        position = body.index(f"render_{panel}_panel(", position)
        assert heading in Path(f"video/gui/{panel}_panel.py").read_text(encoding="utf-8")


def test_package_migration_is_a_guided_summary_first_flow() -> None:
    source = Path("studio/workflow_views.py").read_text(encoding="utf-8")
    start = source.index("def render_package_migration(")
    end = source.index("\ndef workflow_stage_caption", start)
    body = source[start:end]
    check = body.index('"Kiểm tra và xem thay đổi"')
    preview = body.index('st.markdown("#### 2. Xem thay đổi")')
    export = body.index('st.markdown("#### 3. Xuất gói")')
    assert check < preview < export
    assert 'with st.expander("Chi tiết kỹ thuật", expanded=False)' in body
    assert '("Lưu thành thư mục mới", "Tải file ZIP")' in body
    assert "Gói gốc sẽ không bị thay đổi" in body
    assert 'if source_version == TARGET_VERSION:' in body
