from __future__ import annotations

import json
from pathlib import Path

from studio.navigation import WORKSPACE_KEYS, pipeline_step_for_workspace
from studio.project_context import PROJECT_DIRECTORY_KEY
from studio.summary_package import canonical_json_bytes
from studio.summary_studio import (
    apply_pending_summary_editor_update,
    apply_pending_summary_step_update,
    load_current_summary_project,
    parse_summary_text,
    queue_summary_editor_update,
    queue_summary_step_update,
    summary_metrics,
)
from tests.contracts.test_summary_projection import summary_fixture


def test_summary_studio_parses_current_canonical_document() -> None:
    document, errors = parse_summary_text(
        canonical_json_bytes(summary_fixture()).decode("utf-8")
    )

    assert errors == []
    assert document is not None
    assert summary_metrics(document) == {
        "Nguồn": 1,
        "Claims": 1,
        "Đoạn lời đọc": 1,
        "Số liệu": 1,
    }


def test_summary_studio_reports_invalid_json_and_schema() -> None:
    document, errors = parse_summary_text("{")
    assert document is None
    assert errors and "JSON không hợp lệ" in errors[0]

    document, errors = parse_summary_text(json.dumps({"schema_version": "1.1.0"}))
    assert document is not None
    assert errors


def test_summary_editor_updates_are_applied_on_the_next_render() -> None:
    state = {"summary_json_editor": "old"}

    queue_summary_editor_update(state, "new")

    assert state["summary_json_editor"] == "old"
    assert apply_pending_summary_editor_update(state) is True
    assert state["summary_json_editor"] == "new"
    assert apply_pending_summary_editor_update(state) is False


def test_summary_step_updates_are_applied_on_the_next_render() -> None:
    state = {"summary_step": "Nguồn"}

    queue_summary_step_update(state, "Nội dung")

    assert state["summary_step"] == "Nguồn"
    assert apply_pending_summary_step_update(state) is True
    assert state["summary_step"] == "Nội dung"
    assert apply_pending_summary_step_update(state) is False


def test_current_summary_package_hydrates_empty_editor(tmp_path: Path) -> None:
    (tmp_path / "summary.json").write_text('{"schema_version":"1.1.0"}', encoding="utf-8")
    (tmp_path / "summary_manifest.json").write_text("{}", encoding="utf-8")
    state = {PROJECT_DIRECTORY_KEY: str(tmp_path), "summary_step": "Nguồn"}

    assert load_current_summary_project(state) is True
    assert state["summary_json_editor"] == '{"schema_version":"1.1.0"}'
    assert state["summary_step"] == "Xuất bản"
    assert load_current_summary_project(state) is False


def test_pending_editor_update_is_applied_before_text_area_is_created() -> None:
    source = Path("studio/summary_studio.py").read_text(encoding="utf-8")
    render = source.index("def render_summary_studio_workspace")
    pending = source.index(
        "apply_pending_summary_editor_update(st.session_state)", render
    )
    editor = source.index('st.text_area("Canonical JSON"', render)

    assert pending < editor


def test_summary_workspace_is_registered_in_shell_navigation() -> None:
    assert "Summary Studio" in WORKSPACE_KEYS
    assert pipeline_step_for_workspace("Summary Studio", {}) == 1
    source = Path("studio/gui_entry.py").read_text(encoding="utf-8")
    assert '"Summary Studio": "Summary Studio"' in source
    assert "render_summary_studio_workspace" in source


def test_summary_workspace_uses_five_step_task_flow() -> None:
    source = Path("studio/summary_studio.py").read_text(encoding="utf-8")
    assert (
        'SUMMARY_STEPS = ("Nguồn", "Trích xuất", "Nội dung", "Lời đọc & cảnh", "Xuất bản")'
        in source
    )
    assert "st.segmented_control(" in source
    assert '"Quy trình tóm tắt"' in source
