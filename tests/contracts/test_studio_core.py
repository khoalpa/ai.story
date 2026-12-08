from __future__ import annotations

from pathlib import Path

from studio.project_review import story_production_status
from studio.studio_core import (
    STUDIO_STATUSES,
    aggregate_studio_status,
    gate_status_counts,
    normalize_studio_status,
    render_dependency_notice,
)


def test_studio_status_vocabulary_and_legacy_normalization() -> None:
    assert STUDIO_STATUSES == ("PASS", "FAIL", "PARTIAL", "NOT_VERIFIED", "STALE")
    assert normalize_studio_status("COMPLETE") == "PASS"
    assert normalize_studio_status("NOT_APPLICABLE") == "PASS"
    assert normalize_studio_status("BLOCKED") == "FAIL"
    assert normalize_studio_status("PENDING") == "PARTIAL"
    assert normalize_studio_status("OUTDATED") == "STALE"
    assert normalize_studio_status("vendor-specific") == "NOT_VERIFIED"


def test_aggregate_status_uses_shared_severity_order() -> None:
    assert aggregate_studio_status([]) == "NOT_VERIFIED"
    assert aggregate_studio_status(["PASS", "NOT_VERIFIED"]) == "NOT_VERIFIED"
    assert aggregate_studio_status(["PASS", "STALE", "PARTIAL"]) == "STALE"
    assert aggregate_studio_status(["PARTIAL", "FAIL"]) == "FAIL"


def test_gate_counts_use_only_public_status_vocabulary() -> None:
    counts = gate_status_counts([
        {"status": "PASS"},
        {"status": "NOT_APPLICABLE"},
        {"status": "NOT_CHECKED"},
        {"status": "FAIL"},
    ])

    assert counts == {
        "PASS": 2,
        "FAIL": 1,
        "PARTIAL": 0,
        "NOT_VERIFIED": 1,
        "STALE": 0,
    }


class _FakeStreamlit:
    def __init__(self) -> None:
        self.messages: list[str] = []

    def warning(self, value: str) -> None:
        self.messages.append(value)


def test_dependency_notice_deduplicates_artifacts() -> None:
    st = _FakeStreamlit()

    render_dependency_notice(st, ["audio", "audio", "video"])

    assert st.messages == ["Cần dựng lại: audio, video."]


def test_story_and_summary_use_shared_core_renderers() -> None:
    summary = Path("studio/summary_studio.py").read_text(encoding="utf-8")
    summary_views = Path("studio/summary_package_views.py").read_text(encoding="utf-8")
    story = Path("studio/story_studio.py").read_text(encoding="utf-8")

    for renderer in (
        "render_status_dashboard",
        "render_gate_viewer",
        "render_asset_browser",
        "render_dependency_notice",
    ):
        assert renderer in summary + summary_views
    assert "render_dependency_notice" in story
    assert 'status["publish"] = "STALE"' in summary


def test_story_review_projects_to_shared_status_dashboard() -> None:
    reports = {"image_prompts": {}, "video_prompts": {}}
    review = {
        "story_ready": True,
        "package_ready": False,
        "issues": [],
        "assets": [{"name": "scene.png"}],
        "asset_issues": [],
        "workflow": {"overall_status": "COMPLETE", "publish_status": "NOT_CHECKED"},
    }

    status = story_production_status(reports, review)

    assert status == {
        "content": "PASS",
        "projection": "PASS",
        "media": "PASS",
        "package": "PASS",
        "publish": "NOT_VERIFIED",
    }
