from __future__ import annotations

import copy
import json
from pathlib import Path

from studio.summary_catalog import scan_summary_catalog, summary_catalog_bytes
from tests.contracts.test_summary_projection import summary_fixture


def _write_summary(root: Path, document: dict) -> None:
    root.mkdir(parents=True)
    (root / "summary.json").write_text(
        json.dumps(document, ensure_ascii=False), encoding="utf-8"
    )
    (root / "summary_manifest.json").write_text(json.dumps({
        "status": "COMPLETE", "prompt_version": document["prompt_version"],
    }), encoding="utf-8")
    (root / "summary_stage.json").write_text(
        json.dumps({"stage": 3, "status": "COMPLETE"}), encoding="utf-8"
    )


def test_summary_catalog_groups_exact_canonical_variants(tmp_path: Path) -> None:
    document = summary_fixture()
    _write_summary(tmp_path / "first", document)
    _write_summary(tmp_path / "second", document)

    catalog = scan_summary_catalog(tmp_path)

    assert catalog["summary"]["summary_count"] == 1
    assert catalog["summary"]["package_variant_count"] == 2
    assert {row["path"] for row in catalog["summaries"][0]["variants"]} == {
        "first", "second",
    }
    assert summary_catalog_bytes(catalog).endswith(b"\n")


def test_summary_catalog_detects_same_source_and_normalized_title(tmp_path: Path) -> None:
    first = summary_fixture()
    first["sources"][0]["sha256"] = "a" * 64
    second = copy.deepcopy(first)
    second["meta"]["title"] = f"  {first['meta']['title'].upper()}!  "
    second["narration"][0]["text"] += " Khác."
    _write_summary(tmp_path / "first", first)
    _write_summary(tmp_path / "second", second)

    catalog = scan_summary_catalog(tmp_path)

    kinds = {row["kind"] for row in catalog["duplicate_groups"]}
    assert kinds == {"SAME_NORMALIZED_TITLE", "SAME_SOURCE"}


def test_summary_catalog_records_invalid_and_excludes_backups(tmp_path: Path) -> None:
    broken = tmp_path / "broken"
    broken.mkdir()
    (broken / "summary.json").write_text("{}", encoding="utf-8")
    backup = tmp_path / ".ai_summary_backups" / "old"
    backup.mkdir(parents=True)
    (backup / "summary.json").write_text("{}", encoding="utf-8")

    catalog = scan_summary_catalog(tmp_path, recursive=True)

    assert catalog["summary"]["invalid_source_count"] == 1
    assert catalog["invalid_sources"][0]["path"] == "broken"
