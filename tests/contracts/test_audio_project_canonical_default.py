from __future__ import annotations

from pathlib import Path

import pytest

from audio.gui.state import PENDING_PLAIN_SCRIPT_KEY
from audio.gui.workspace import (
    CANONICAL_PROJECT_SOURCE_KEY,
    load_project_canonical_default,
    load_project_narration,
)
from studio.project_context import PROJECT_DIRECTORY_KEY
from studio.workflow_package import read_archive


@pytest.fixture(params=["story-01", "tdk-01"])
def unified_audio_project(tmp_path: Path, request: pytest.FixtureRequest) -> Path:
    samples = Path(__file__).resolve().parents[2] / "samples"
    archive = samples / request.param / "stage1.zip"
    for name, raw in read_archive(archive).items():
        destination = tmp_path / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(raw)
    return tmp_path


def test_audio_loads_unified_narration_and_keeps_editor_on_rerun(unified_audio_project: Path) -> None:
    state: dict[str, object] = {}
    metadata = load_project_narration(state, unified_audio_project)
    assert metadata["package_type"] in {"STORY", "SUMMARY"}
    assert metadata["stage"] == 1
    assert state[CANONICAL_PROJECT_SOURCE_KEY] == str(unified_audio_project / "narration.txt")
    assert "\nSCRIPT:\n" in str(state[PENDING_PLAIN_SCRIPT_KEY])
    state["canonical_editor"] = "manual"
    assert load_project_narration(state, unified_audio_project) == metadata
    assert state["canonical_editor"] == "manual"


def test_audio_warns_when_unified_narration_was_edited(unified_audio_project: Path) -> None:
    narration = unified_audio_project / "narration.txt"
    narration.write_bytes(narration.read_bytes() + b"\nEdited narration.")
    metadata = load_project_narration({}, unified_audio_project)
    assert any("narration.txt" in issue for issue in metadata["package_warnings"])
    assert "Edited narration." in metadata["plain_script"]


def test_audio_rejects_project_without_current_manifest(tmp_path: Path) -> None:
    (tmp_path / "story.json").write_text('{"schema_version":"3.16"}', encoding="utf-8")
    state: dict[str, object] = {PROJECT_DIRECTORY_KEY: str(tmp_path)}
    with pytest.raises(ValueError, match="v4.1.6"):
        load_project_canonical_default(state)


def test_audio_leaves_editor_unchanged_when_project_has_no_story(tmp_path: Path) -> None:
    state: dict[str, object] = {PROJECT_DIRECTORY_KEY: str(tmp_path), "canonical_editor": "manual"}
    assert load_project_canonical_default(state) is None
    assert state["canonical_editor"] == "manual"


def test_empty_plain_script_is_an_empty_state_not_a_syntax_error() -> None:
    from streamlit.testing.v1 import AppTest

    app = AppTest.from_string(
        "from audio.gui.workspace import render_workspace_tab\nrender_workspace_tab()",
        default_timeout=20,
    ).run()

    assert not app.exception
    assert any("Chưa có kịch bản" in item.value for item in app.info)
    assert not any("Syntax check found" in item.value for item in app.error)


@pytest.mark.parametrize("unified_audio_project", ["tdk-01"], indirect=True)
def test_legacy_summary_restores_plain_script_after_navigation(unified_audio_project: Path) -> None:
    from streamlit.testing.v1 import AppTest

    def app():
        import streamlit as st

        from audio.gui.workspace import render_workspace_tab
        if st.checkbox("Inputs", value=True):
            render_workspace_tab()

    root = Path(__file__).resolve().parents[2]
    project = unified_audio_project
    at = AppTest.from_function(app, default_timeout=30)
    at.session_state[PROJECT_DIRECTORY_KEY] = str(project)
    at.session_state["_using_story_profile"] = True
    at.session_state["_selected_audio_folder"] = str(root / "audio/assets/profiles/tay_du_ky")
    at.run()
    assert not at.exception
    metadata = at.session_state["audio_project_narration"]
    assert metadata["script_source"] == "narration.txt"
    assert not metadata["package_warnings"]
    original = at.text_area(key="plain_script_editor").value
    assert original == metadata["plain_script"] and len(original) > 1000
    for draft in (original, original + " edited"):
        at.text_area(key="plain_script_editor").set_value(draft).run()
        at.checkbox[0].uncheck().run()
        at.checkbox[0].check().run()
        assert not at.exception
        assert at.text_area(key="plain_script_editor").value == draft
