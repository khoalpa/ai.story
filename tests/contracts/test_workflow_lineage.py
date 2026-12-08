from __future__ import annotations

import json
from pathlib import Path

from studio.workflow_lineage import (
    build_story_lineage,
    build_summary_lineage,
    lineage_dot,
)


def _write(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def test_story_lineage_tracks_hash_time_and_stale_dependencies(tmp_path: Path) -> None:
    for name in ("story.json", "image_prompts.json", "video_prompts.json", "workflow_manifest.json"):
        _write(tmp_path / name, {"name": name})
    _write(tmp_path / "landscape" / "scene.png", {"image": True})
    state = {
        "canonical_editor": '{"draft":true}',
        "story_studio_changed_domains": ["script"],
        "story_studio_draft_updated_at": "2026-11-08T00:00:00Z",
    }

    nodes, edges = build_story_lineage(tmp_path, state)
    by_id = {node["id"]: node for node in nodes}

    assert by_id["draft"]["status"] == "STALE"
    assert by_id["draft"]["updated_at"] == "2026-11-08T00:00:00Z"
    assert by_id["story"]["sha256"] and by_id["story"]["updated_at"]
    assert by_id["image_plan"]["status"] == "STALE"
    assert by_id["package"]["status"] == "STALE"
    assert ("story", "video_plan") in edges
    dot = lineage_dot(nodes, edges)
    assert "digraph lineage" in dot
    assert "Story canonical\\nSTALE" in dot


def test_summary_lineage_marks_derived_nodes_stale(tmp_path: Path) -> None:
    summary = {"sources": [{"sha256": "a" * 64}]}
    _write(tmp_path / "summary.json", summary)
    for name in (
        "summary_visual_plan.json", "story.json", "visual_plan.json",
        "video_prompts.json", "summary_manifest.json",
    ):
        _write(tmp_path / name, {"name": name})
    _write(tmp_path / "portrait" / "scene.png", {"image": True})

    nodes, edges = build_summary_lineage(
        tmp_path,
        {"summary_invalidated_artifacts": ["video_prompts.json"]},
    )
    by_id = {node["id"]: node for node in nodes}

    assert by_id["source"]["status"] == "PASS"
    assert by_id["canonical"]["status"] == "PASS"
    assert by_id["projection"]["status"] == "STALE"
    assert by_id["media"]["status"] == "STALE"
    assert by_id["package"]["status"] == "STALE"
    assert edges[-1] == ("media", "package")


def test_lineage_missing_artifacts_are_actionable_partial_nodes(tmp_path: Path) -> None:
    nodes, _edges = build_story_lineage(tmp_path, {})
    by_id = {node["id"]: node for node in nodes}

    assert by_id["story"]["status"] == "PARTIAL"
    assert by_id["story"]["target"] == "Nội dung"
    assert by_id["story"]["issues"] == ["Thiếu story.json"]
