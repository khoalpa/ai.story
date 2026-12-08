import pytest

from studio.workflow_presets import (
    WORKFLOW_PRESETS,
    apply_workflow_preset,
    preset_definition,
    workflow_preset_issues,
)
from tests.contracts.test_summary_projection import summary_fixture


def test_all_requested_workflow_presets_are_canonical() -> None:
    assert WORKFLOW_PRESETS == (
        "FICTION", "NONFICTION", "DOCUMENTARY", "ADAPTED_SOURCE", "SUMMARY_ANALYSIS",
    )
    assert preset_definition("DOCUMENTARY")["source_required"] is True


def test_summary_analysis_applies_schema_safe_defaults_without_mutating_source() -> None:
    source = summary_fixture()
    source["meta"]["output_type"] = "SUMMARY"

    result = apply_workflow_preset(source, "SUMMARY_ANALYSIS", studio="SUMMARY")

    assert result["meta"]["output_type"] == "SUMMARY_ANALYSIS"
    assert result["meta"]["style"] == "CRITICAL"
    assert source["meta"]["output_type"] == "SUMMARY"


def test_documentary_rejects_fictionalization_and_requires_sources() -> None:
    source_record = {
        "sources": [{"source_id": "src_001"}],
        "excerpts": [{"grounding_type": "FICTIONALIZATION"}],
    }

    issues = workflow_preset_issues(
        "DOCUMENTARY", studio="STORY", document={}, source_record=source_record
    )

    assert any("Grounding" in issue for issue in issues)
    assert workflow_preset_issues("NONFICTION", studio="STORY", document={}) == [
        "Preset yêu cầu ít nhất một nguồn."
    ]


def test_incompatible_studio_is_rejected() -> None:
    with pytest.raises(ValueError, match="không áp dụng"):
        apply_workflow_preset(summary_fixture(), "FICTION", studio="SUMMARY")
