import copy
import json
import os
from pathlib import Path

from studio.summary_package import build_summary_members
from studio.unified_catalog import (
    load_or_scan_unified_catalog,
    load_unified_catalog,
    scan_unified_catalog,
    unified_catalog_bytes,
)
from tests.contracts.test_summary_projection import summary_fixture


def _package(root: Path, summary: dict) -> None:
    root.mkdir()
    for name, raw in build_summary_members(
        summary, targets=("story",), include_media_workflow=False
    ).items():
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw)


def test_catalog_links_summary_to_its_story_projection(tmp_path: Path) -> None:
    _package(tmp_path / "package", summary_fixture())

    catalog = scan_unified_catalog(tmp_path)

    assert catalog["summary"]["story_count"] == 1
    assert catalog["summary"]["summary_count"] == 1
    assert catalog["summary"]["projection_link_count"] == 1
    assert catalog["projection_links"][0]["status"] == "PASS"
    assert unified_catalog_bytes(catalog).endswith(b"\n")


def test_existing_studio_catalog_is_preferred_over_a_new_scan(tmp_path: Path) -> None:
    _package(tmp_path / "package", summary_fixture())
    expected = scan_unified_catalog(tmp_path)
    catalog_path = tmp_path / "studio_catalog.json"
    catalog_path.write_bytes(unified_catalog_bytes(expected))

    loaded, source = load_or_scan_unified_catalog(tmp_path)

    assert source == catalog_path.resolve()
    assert loaded == expected
    assert load_unified_catalog(catalog_path) == expected


def test_catalog_detects_stale_projection_and_broken_lineage(tmp_path: Path) -> None:
    package = tmp_path / "package"
    _package(package, summary_fixture())
    report_path = package / "projection_report.json"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    report["source_summary_sha256"] = "f" * 64
    report_path.write_text(json.dumps(report), encoding="utf-8")
    story = json.loads((package / "story.json").read_text(encoding="utf-8"))
    story["meta"]["title"] += " stale"
    (package / "story.json").write_text(json.dumps(story), encoding="utf-8")

    catalog = scan_unified_catalog(tmp_path)
    kinds = {row["kind"] for row in catalog["issues"]}

    assert "BROKEN_LINEAGE" in kinds
    assert "STALE_ARTIFACT" in kinds


def test_catalog_detects_same_source_different_canonical_and_old_package(tmp_path: Path) -> None:
    first = summary_fixture()
    first["sources"][0]["sha256"] = "a" * 64
    second = copy.deepcopy(first)
    second["narration"][0]["text"] += " Khác canonical."
    _package(tmp_path / "first", first)
    _package(tmp_path / "second", second)
    manifest = tmp_path / "second" / "summary_manifest.json"
    old = manifest.stat().st_mtime - 10
    os.utime(manifest, (old, old))

    catalog = scan_unified_catalog(tmp_path)
    kinds = {row["kind"] for row in catalog["issues"]}

    assert "SAME_SOURCE_DIFFERENT_CANONICAL" in kinds
    assert "PACKAGE_OLDER_THAN_DRAFT" in kinds
    assert "SAME_NORMALIZED_TITLE" in kinds


def test_catalog_detects_missing_parent_and_duplicate_content(tmp_path: Path) -> None:
    first = summary_fixture()
    second = copy.deepcopy(first)
    second["claims"][0]["statement"] += " Khác metadata canonical."
    _package(tmp_path / "first", first)
    _package(tmp_path / "second", second)
    manifest_path = tmp_path / "second" / "summary_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["parent_package_sha256"] = "b" * 64
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    catalog = scan_unified_catalog(tmp_path)
    kinds = {row["kind"] for row in catalog["issues"]}

    assert "SAME_NORMALIZED_CONTENT" in kinds
    assert "BROKEN_LINEAGE" in kinds
