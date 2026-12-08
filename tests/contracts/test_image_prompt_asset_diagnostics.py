from __future__ import annotations

import json

from studio.image_prompt_validation import ASSET_FIELDS, image_prompt_asset_diagnostics
from studio.workflow_builder import _sync_image_prompt_dependents


def _asset(**updates: object) -> dict[str, object]:
    value: dict[str, object] = {
        "asset_id": "cover", "basename": "cover.png", "role": "COVER",
        "source_script_ids": ["S001"], "character_ids": ["C001"],
        "brief": "Cover", "landscape_prompt": "Landscape",
        "portrait_prompt": "Portrait", "must_show": [], "must_avoid": [],
    }
    value.update(updates)
    assert set(value) == ASSET_FIELDS
    return value


def test_asset_diagnostics_identifies_exact_invalid_fields_and_references() -> None:
    story = {
        "characters": [{"character_id": "c001"}],
        "script": [{"id": "s001"}],
    }
    plan = {"assets": [_asset(source_script_ids=["S001", "S001"], character_ids=["C001"])]}

    diagnostics = image_prompt_asset_diagnostics(plan, story)

    assert [(row["field"], row["code"]) for row in diagnostics] == [
        ("source_script_ids", "DUPLICATES"),
        ("source_script_ids", "UNKNOWN_REFERENCES"),
        ("character_ids", "UNKNOWN_REFERENCES"),
    ]
    assert diagnostics[1]["allowed"] == ["s001"]
    assert diagnostics[2]["allowed"] == ["c001"]


def test_asset_diagnostics_reports_schema_and_empty_required_reference() -> None:
    story = {"characters": [], "script": []}
    broken = _asset(role="GREETING", source_script_ids=[])
    del broken["brief"]
    broken["unexpected"] = True

    diagnostics = image_prompt_asset_diagnostics({"assets": [broken]}, story)

    assert any(row["code"] == "MISSING_FIELDS" and row["values"] == ["brief"] for row in diagnostics)
    assert any(row["code"] == "EXTRA_FIELDS" and row["values"] == ["unexpected"] for row in diagnostics)
    assert any(row["field"] == "source_script_ids" and row["code"] == "EMPTY_LIST" for row in diagnostics)


def test_asset_diagnostics_allows_empty_cover_and_outro_sources() -> None:
    story = {"characters": [{"character_id": "c001"}], "script": [{"id": "s0001"}]}
    plan = {"assets": [
        _asset(source_script_ids=[]),
        _asset(asset_id="outro", basename="outro.png", role="OUTRO", source_script_ids=[]),
    ]}

    diagnostics = image_prompt_asset_diagnostics(plan, story)

    assert not [row for row in diagnostics if row["field"] == "source_script_ids"]


def test_asset_repair_synchronizes_visual_projection_and_invalidates_old_evidence() -> None:
    prompt_asset = _asset(source_script_ids=["s0009"])
    visual_asset = {key: value for key, value in prompt_asset.items() if key not in {"asset_id", "must_show", "must_avoid"}}
    visual_asset["source_script_ids"] = []
    files = {
        "image_prompts.json": json.dumps({"assets": [prompt_asset]}).encode(),
        "visual_plan.json": json.dumps({"assets": [visual_asset]}).encode(),
        "validation_report.json": json.dumps({
            "archive_validation": {"status": "PASS", "details": "Archive cũ đã kiểm."},
            "checks": [{"id": "SCHEMA_LINKS", "status": "PASS", "details": "Bằng chứng cũ."}],
        }).encode(),
    }

    changed = _sync_image_prompt_dependents(files)

    visual = json.loads(files["visual_plan.json"])
    assert visual["assets"][0]["source_script_ids"] == ["s0009"]
    report = json.loads(files["validation_report.json"])
    assert report["archive_validation"]["status"] == "NOT_CHECKED"
    assert report["checks"][0]["status"] == "NOT_CHECKED"
    assert set(changed) == {"visual_plan.json", "validation_report.json"}
