from __future__ import annotations

from pathlib import Path

from audio.gui.sidebar_sections import SIDEBAR_SECTION_ORDER as AUDIO_SIDEBAR_ORDER
from video.gui.sidebar_sections import SIDEBAR_SECTION_ORDER as VIDEO_SIDEBAR_ORDER
from video.gui.sidebar_sections import SidebarSection as VideoSidebarSection

SIDEBAR_SECTION_NAMES = (
    "INPUTS_OUTPUTS",
    "PROFILES",
    "PROVIDER",
    "GENERATION",
    "RENDER",
    "ADVANCED",
    "RUNTIME",
)


def test_sidebar_section_labels_are_shared_across_apps() -> None:
    expected_files = [
        Path("audio/gui/settings.py"),
        Path("video/gui/settings.py"),
    ]

    for path in expected_files:
        content = path.read_text(encoding="utf-8")
        assert "SidebarSection" in content


def test_sidebar_uses_consistent_section_vocabulary() -> None:
    combined = "\n".join(
        path.read_text(encoding="utf-8")
        for path in [
            Path("audio/gui/settings.py"),
            Path("video/gui/settings.py"),
        ]
    )

    assert 'st.header("LLM options")' not in combined
    assert 'st.header("Image provider")' not in combined
    assert 'st.header("Inputs / outputs")' not in combined
    assert 'st.header("Render options")' not in combined
    assert 'st.header("Input roots")' not in combined
    assert 'st.header("Output")' not in combined


def test_sidebar_sections_follow_shared_order() -> None:
    assert tuple(section.name for section in AUDIO_SIDEBAR_ORDER) == SIDEBAR_SECTION_NAMES
    assert tuple(section.name for section in VIDEO_SIDEBAR_ORDER) == tuple(
        name for name in SIDEBAR_SECTION_NAMES if name != 'RENDER'
    )
    assert tuple(section.value for section in AUDIO_SIDEBAR_ORDER if section.name != 'RENDER') == tuple(
        VideoSidebarSection[section.name].value for section in VIDEO_SIDEBAR_ORDER
    )

    for path in (Path("audio/gui/settings.py"), Path("video/gui/settings.py")):
        content = path.read_text(encoding="utf-8")
        assert "sidebar_slots = {section: st.empty() for section in SIDEBAR_SECTION_ORDER}" in content
        assert "sidebar_slots[SidebarSection.INPUTS_OUTPUTS]" in content
        assert "sidebar_slots[SidebarSection.PROVIDER]" in content
        assert ("sidebar_slots[SidebarSection.RENDER]" in content) == (path.parts[0] == "audio")
        assert "sidebar_slots[SidebarSection.ADVANCED]" in content
        assert "sidebar_slots[SidebarSection.RUNTIME]" in content


def test_video_runtime_diagnostics_replaces_runtime_wrapper() -> None:
    content = Path("video/gui/settings.py").read_text(encoding="utf-8")

    assert "with st.expander(SidebarSection.RUNTIME" not in content
    assert "render_runtime_diagnostics_block(report, expanded=False" in content


def test_audio_runtime_diagnostics_is_collapsed_by_default() -> None:
    content = Path("audio/gui/settings.py").read_text(encoding="utf-8")

    assert "_expander(SidebarSection.RUNTIME, expanded=False)" in content



def test_video_render_controls_restore_hidden_values():
    from streamlit.testing.v1 import AppTest

    app = AppTest.from_string(
        "from video.gui.settings import render_video_controls\nrender_video_controls()",
        default_timeout=30,
    ).run()
    app.radio(key="video_render_mode").set_value("slideshow").run()
    assert not app.number_input
    app.selectbox(key="slideshow_timeline_mode").select("fixed").run()
    app.number_input(key="video_duration_per_image").set_value(12.5).run()
    for timing in ("scene", "zone", "auto"):
        app.selectbox(key="slideshow_timeline_mode").select(timing).run()
        assert not app.number_input
    app.selectbox(key="slideshow_timeline_mode").select("fixed").run()
    assert app.number_input(key="video_duration_per_image").value == 12.5
    app.radio(key="video_render_mode").set_value("static").run()
    assert len(app.radio) == 2 and not app.selectbox and not app.number_input
    app.radio(key="video_render_mode").set_value("slideshow").run()
    assert not app.exception
    assert app.selectbox(key="slideshow_timeline_mode").value == "fixed"
    assert app.number_input(key="video_duration_per_image").value == 12.5


def test_settings_mode_survives_workspace_switch():
    from streamlit.testing.v1 import AppTest

    app = AppTest.from_string(
        "import streamlit as st\n"
        "from studio.settings_mode import render_settings_mode\n"
        "render_settings_mode(st.selectbox('App', ['audio', 'video']))"
    ).run()
    assert app.radio[0].value == "Cơ bản"
    app.radio[0].set_value("Nâng cao").run()
    app.selectbox[0].select("video").run()
    assert app.radio[0].value == "Cơ bản"
    app.selectbox[0].select("audio").run()
    assert not app.exception
    assert app.radio[0].value == "Nâng cao"
