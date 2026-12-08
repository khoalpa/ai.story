"""Unified read-only catalog and diagnostics for Story and Summary packages."""

from __future__ import annotations

import hashlib
import json
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from studio.story_catalog import scan_story_catalog
from studio.summary_catalog import scan_summary_catalog

UNIFIED_CATALOG_FILENAME = "studio_catalog.json"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _normalized(value: str) -> str:
    value = unicodedata.normalize("NFKD", value).casefold()
    return " ".join("".join(ch if ch.isalnum() else " " for ch in value if not unicodedata.combining(ch)).split())


def _directory_variants(entries: list[Mapping[str, Any]], field: str) -> dict[str, Mapping[str, Any]]:
    result: dict[str, Mapping[str, Any]] = {}
    for entry in entries:
        for variant in entry.get(field, []):
            if isinstance(variant, Mapping) and variant.get("kind") == "directory":
                result[str(variant.get("path"))] = entry
    return result


def scan_unified_catalog(root: Path, *, recursive: bool = True) -> dict[str, Any]:
    """Scan both package families and derive cross-package lineage diagnostics."""
    root = root.expanduser().resolve()
    stories = scan_story_catalog(root, recursive=recursive, generated_at="1970-01-01T00:00:00Z")
    summaries = scan_summary_catalog(root, recursive=recursive)
    story_by_path = _directory_variants(stories["stories"], "package_variants")
    summary_by_path = _directory_variants(summaries["summaries"], "variants")
    links: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []

    for group in stories["duplicate_groups"]:
        issues.append({
            "kind": group["kind"], "severity": "WARNING",
            "entity_ids": group["story_ids"], "paths": [],
            "details": "Story trùng tiêu đề chuẩn hóa hoặc nội dung script.",
        })
    for group in summaries["duplicate_groups"]:
        kind = "SAME_SOURCE_DIFFERENT_CANONICAL" if group["kind"] == "SAME_SOURCE" else group["kind"]
        issues.append({
            "kind": kind, "severity": "WARNING", "entity_ids": group["summary_ids"],
            "paths": [], "details": "Summary dùng cùng nguồn nhưng canonical khác." if kind.startswith("SAME_SOURCE") else "Summary trùng tiêu đề chuẩn hóa.",
        })
    for family, entries, variants_field in (
        ("STORY", stories["stories"], "package_variants"),
        ("SUMMARY", summaries["summaries"], "variants"),
    ):
        for entry in entries:
            variants = entry.get(variants_field, [])
            if len(variants) > 1:
                issues.append({
                    "kind": "DUPLICATE_CANONICAL_VARIANTS", "severity": "INFO",
                    "entity_ids": [entry["catalog_id"]],
                    "paths": [str(row.get("path")) for row in variants],
                    "details": f"{family} có nhiều package chứa exact canonical bytes.",
                })

    known_summary_hashes = {row["summary_sha256"]: row for row in summaries["summaries"]}
    for relative, story in story_by_path.items():
        package = root / relative
        report_path = package / "projection_report.json"
        if not report_path.is_file():
            continue
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            issues.append({
                "kind": "BROKEN_LINEAGE", "severity": "FAIL", "entity_ids": [story["catalog_id"]],
                "paths": [relative], "details": f"projection_report.json không đọc được: {exc}",
            })
            continue
        source_hash = report.get("source_summary_sha256")
        summary = known_summary_hashes.get(source_hash)
        if summary is None:
            issues.append({
                "kind": "BROKEN_LINEAGE", "severity": "FAIL", "entity_ids": [story["catalog_id"]],
                "paths": [relative], "details": "Không tìm thấy Summary canonical khớp source_summary_sha256.",
            })
        else:
            links.append({
                "summary_id": summary["catalog_id"], "story_id": story["catalog_id"],
                "path": relative, "source_summary_sha256": source_hash, "status": "PASS",
            })
        for artifact in report.get("artifacts", []):
            if not isinstance(artifact, Mapping) or not isinstance(artifact.get("path"), str):
                continue
            target = package / str(artifact["path"])
            if not target.is_file() or _sha(target) != artifact.get("sha256"):
                issues.append({
                    "kind": "STALE_ARTIFACT", "severity": "FAIL", "entity_ids": [story["catalog_id"]],
                    "paths": [f"{relative}/{artifact['path']}"],
                    "details": "Artifact thiếu hoặc bytes không khớp projection_report.json.",
                })

    for relative, entry in {**story_by_path, **summary_by_path}.items():
        package = root / relative
        canonical_name = "summary.json" if relative in summary_by_path else "story.json"
        manifest_name = "summary_manifest.json" if relative in summary_by_path else "manifest.json"
        canonical = package / canonical_name
        manifest = package / manifest_name
        draft_times = [path.stat().st_mtime_ns for path in package.glob("*.draft.json") if path.is_file()]
        newest_draft = max([canonical.stat().st_mtime_ns, *draft_times]) if canonical.is_file() else 0
        if manifest.is_file() and newest_draft > manifest.stat().st_mtime_ns:
            issues.append({
                "kind": "PACKAGE_OLDER_THAN_DRAFT", "severity": "WARNING",
                "entity_ids": [entry["catalog_id"]], "paths": [relative],
                "details": "Canonical/draft mới hơn manifest package hiện tại.",
            })

    content_groups: dict[str, list[str]] = {}
    for relative, entry in summary_by_path.items():
        try:
            document = json.loads((root / relative / "summary.json").read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            continue
        narration = " ".join(
            str(row.get("text") or "") for row in document.get("narration", [])
            if isinstance(row, Mapping)
        )
        signature = hashlib.sha256(_normalized(narration).encode("utf-8")).hexdigest()
        content_groups.setdefault(signature, []).append(entry["catalog_id"])
    for signature, ids in content_groups.items():
        if len(set(ids)) > 1:
            issues.append({
                "kind": "SAME_NORMALIZED_CONTENT", "severity": "WARNING",
                "entity_ids": sorted(set(ids)), "paths": [],
                "details": f"Summary có nội dung narration trùng nhau ({signature[:12]}…).",
            })

    archive_hashes = {_sha(path) for path in root.rglob("*.zip") if path.is_file()}
    for relative in sorted(set(story_by_path) | set(summary_by_path)):
        package = root / relative
        for manifest_name in ("manifest.json", "summary_manifest.json", "summary_stage.json"):
            manifest_path = package / manifest_name
            if not manifest_path.is_file():
                continue
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError):
                continue
            parent_hash = manifest.get("parent_package_sha256")
            if isinstance(parent_hash, str) and parent_hash and parent_hash not in archive_hashes:
                entry = summary_by_path.get(relative) or story_by_path.get(relative)
                issues.append({
                    "kind": "BROKEN_LINEAGE", "severity": "FAIL",
                    "entity_ids": [entry["catalog_id"]] if entry else [], "paths": [relative],
                    "details": f"Không tìm thấy package cha exact SHA-256 {parent_hash[:12]}…",
                })
                break

    invalid = [
        {"family": "STORY", **row} for row in stories["invalid_sources"]
    ] + [{"family": "SUMMARY", **row} for row in summaries["invalid_sources"]]
    return {
        "catalog_version": "1.0",
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "source": {"root_label": root.name, "recursive": recursive},
        "summary": {
            "story_count": len(stories["stories"]), "summary_count": len(summaries["summaries"]),
            "projection_link_count": len(links), "issue_count": len(issues),
            "invalid_source_count": len(invalid),
        },
        "stories": stories["stories"], "summaries": summaries["summaries"],
        "projection_links": links, "issues": issues, "invalid_sources": invalid,
    }


def unified_catalog_bytes(catalog: Mapping[str, Any]) -> bytes:
    return (json.dumps(catalog, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")


def unified_catalog_path(root: Path) -> Path:
    """Return the conventional persisted unified catalog location for a root."""
    return root.expanduser().resolve() / UNIFIED_CATALOG_FILENAME


def validate_unified_catalog(value: Mapping[str, Any]) -> None:
    """Validate the portable catalog shape before exposing it to the Studio UI."""
    required = {
        "catalog_version", "generated_at", "source", "summary", "stories", "summaries",
        "projection_links", "issues", "invalid_sources",
    }
    if set(value) != required or value.get("catalog_version") != "1.0":
        raise ValueError("Tệp không đúng định dạng studio_catalog.json v1.0")
    source = value.get("source")
    summary = value.get("summary")
    collections = ("stories", "summaries", "projection_links", "issues", "invalid_sources")
    if not isinstance(source, Mapping) or not isinstance(summary, Mapping):
        raise ValueError("studio_catalog.json thiếu source hoặc summary hợp lệ")
    if not all(isinstance(value.get(name), list) for name in collections):
        raise ValueError("studio_catalog.json có danh sách dữ liệu không hợp lệ")
    expected_counts = {
        "story_count": len(value["stories"]),
        "summary_count": len(value["summaries"]),
        "projection_link_count": len(value["projection_links"]),
        "issue_count": len(value["issues"]),
        "invalid_source_count": len(value["invalid_sources"]),
    }
    if any(summary.get(name) != count for name, count in expected_counts.items()):
        raise ValueError("summary của studio_catalog.json không khớp dữ liệu thực")


def load_unified_catalog(path: Path) -> dict[str, Any]:
    """Load an existing, validated catalog without scanning package directories."""
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Không đọc được studio_catalog.json: {exc}") from exc
    if not isinstance(value, dict):
        raise ValueError("studio_catalog.json phải là JSON object")
    validate_unified_catalog(value)
    return value


def load_or_scan_unified_catalog(root: Path, *, recursive: bool = True) -> tuple[dict[str, Any], Path | None]:
    """Prefer the persisted catalog; scan only when it does not exist yet."""
    path = unified_catalog_path(root)
    if path.is_file():
        return load_unified_catalog(path), path
    return scan_unified_catalog(root, recursive=recursive), None


def render_unified_catalog(st: Any, root: Path, state: Any, *, key: str) -> None:
    """Render the shared Story/Summary catalog UI."""
    recursive = st.checkbox("Quét đệ quy", value=True, key=f"{key}_recursive")
    if f"{key}_result" not in state:
        try:
            catalog, path = load_or_scan_unified_catalog(root, recursive=recursive)
            state[f"{key}_result"] = catalog
            state[f"{key}_source"] = str(path) if path is not None else "scan"
            state.pop(f"{key}_error", None)
        except (OSError, UnicodeError, ValueError, json.JSONDecodeError) as exc:
            state[f"{key}_error"] = str(exc)
    if st.button("Quét catalog hợp nhất", type="primary", key=f"{key}_scan"):
        try:
            state[f"{key}_result"] = scan_unified_catalog(root, recursive=recursive)
            state[f"{key}_source"] = "scan"
            state.pop(f"{key}_error", None)
        except (OSError, UnicodeError, ValueError, json.JSONDecodeError) as exc:
            state[f"{key}_error"] = str(exc)
    if state.get(f"{key}_error"):
        st.error(state[f"{key}_error"])
    catalog = state.get(f"{key}_result")
    if not isinstance(catalog, Mapping):
        st.info("Quét để liên kết Story/Summary và phát hiện duplicate, stale hoặc lineage đứt.")
        return
    source = state.get(f"{key}_source")
    if source == "scan":
        st.caption("Nguồn: quét trực tiếp thư mục hiện tại (chưa có studio_catalog.json).")
    elif source:
        st.caption(f"Nguồn catalog hợp nhất: `{source}`")
    summary = catalog["summary"]
    columns = st.columns(4)
    for column, label, field in zip(
        columns, ("Story", "Summary", "Projection links", "Cảnh báo"),
        ("story_count", "summary_count", "projection_link_count", "issue_count"),
    ):
        column.metric(label, summary[field])
    if catalog["projection_links"]:
        st.markdown("##### Summary → Story projection")
        st.dataframe(catalog["projection_links"], hide_index=True, width="stretch")
    if catalog["issues"]:
        st.markdown("##### Phát hiện")
        st.dataframe(catalog["issues"], hide_index=True, width="stretch")
    if catalog["invalid_sources"]:
        with st.expander("Nguồn không hợp lệ"):
            st.dataframe(catalog["invalid_sources"], hide_index=True, width="stretch")
    st.download_button(
        "Tải studio_catalog.json", unified_catalog_bytes(catalog),
        file_name="studio_catalog.json", mime="application/json", key=f"{key}_download",
    )


__all__ = [
    "UNIFIED_CATALOG_FILENAME", "load_or_scan_unified_catalog", "load_unified_catalog",
    "render_unified_catalog", "scan_unified_catalog", "unified_catalog_bytes",
    "unified_catalog_path", "validate_unified_catalog",
]
