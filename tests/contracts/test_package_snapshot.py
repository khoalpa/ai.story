import hashlib
import json
from pathlib import Path

import pytest

from studio.package_snapshot import plan_package_snapshot, publish_package_snapshot
from studio.summary_workflow import summary_manifest_issues
from studio.workflow_package import inspect_directory


def test_legacy_story_snapshot_refuses_unsupported_source(tmp_path: Path) -> None:
    manifest = tmp_path / "manifest.json"
    raw = b'{"prompt_version":"5.1.0","stage":1,"files":[]}'
    manifest.write_bytes(raw)

    with pytest.raises(ValueError, match="UNSUPPORTED_SOURCE"):
        plan_package_snapshot(tmp_path, "STORY")

    assert list(tmp_path.iterdir()) == [manifest]
    assert manifest.read_bytes() == raw


def _summary(root: Path) -> None:
    payload = b'{"schema_version":"1.1.0"}'
    (root / "summary.json").write_bytes(payload)
    (root / "summary_manifest.json").write_text(json.dumps({
        "status": "PARTIAL",
        "files": [{
            "path": "summary.json", "size_bytes": 1, "sha256": "0" * 64,
            "origin": "SOURCE",
        }],
    }), encoding="utf-8")


def test_summary_repair_dry_run_does_not_change_source(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    _summary(source)
    original = {path.name: path.read_bytes() for path in source.iterdir()}

    plan = plan_package_snapshot(source, "SUMMARY")

    assert [row["action"] for row in plan.changes] == ["MODIFY"]
    assert plan.changes[0]["path"] == "summary_manifest.json"
    assert {path.name: path.read_bytes() for path in source.iterdir()} == original


def test_publish_creates_new_snapshot_and_post_verifies_exact_bytes(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    _summary(source)
    source_manifest_hash = hashlib.sha256((source / "summary_manifest.json").read_bytes()).hexdigest()
    plan = plan_package_snapshot(source, "SUMMARY")

    result = publish_package_snapshot(plan, tmp_path / "snapshot")

    assert result["exact_bytes"] == "PASS"
    assert result["manifest"] == "PASS"
    assert summary_manifest_issues(tmp_path / "snapshot") == []
    assert hashlib.sha256((source / "summary_manifest.json").read_bytes()).hexdigest() == source_manifest_hash


def test_publish_refuses_source_or_existing_destination(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    _summary(source)
    plan = plan_package_snapshot(source, "SUMMARY")
    existing = tmp_path / "existing"
    existing.mkdir()

    with pytest.raises(ValueError, match="ngoài package nguồn"):
        publish_package_snapshot(plan, source)
    with pytest.raises(ValueError, match="chưa tồn tại"):
        publish_package_snapshot(plan, existing)
