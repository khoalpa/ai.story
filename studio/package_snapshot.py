"""Shared immutable dry-run and snapshot publishing for Studio packages."""

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from studio.package_migration import migrate_extracted_package
from studio.summary_workflow import rebuild_summary_manifest, summary_manifest_issues
from studio.workflow_package import inspect_directory


@dataclass(frozen=True)
class PackageSnapshotPlan:
    package_type: str
    source: Path
    files: Mapping[str, bytes]
    changes: tuple[Mapping[str, Any], ...]
    archive_name: str | None = None
    archive_bytes: bytes | None = None
    report: Mapping[str, Any] | None = None


def _files(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file() and not any(part.startswith(".ai_") for part in path.relative_to(root).parts)
    }


def _changes(before: Mapping[str, bytes], after: Mapping[str, bytes]) -> tuple[Mapping[str, Any], ...]:
    rows: list[Mapping[str, Any]] = []
    for name in sorted(set(before) | set(after)):
        previous = before.get(name)
        current = after.get(name)
        if previous == current:
            continue
        if previous is None:
            action = "CREATE"
        elif current is None:
            action = "REMOVE"
        else:
            action = "MODIFY"
        rows.append({
            "path": name,
            "action": action,
            "before_sha256": hashlib.sha256(previous).hexdigest() if previous is not None else None,
            "after_sha256": hashlib.sha256(current).hexdigest() if current is not None else None,
        })
    return tuple(rows)


def plan_package_snapshot(root: Path, package_type: str) -> PackageSnapshotPlan:
    """Build candidate bytes and a complete dry-run without changing the source."""
    source = root.expanduser().resolve()
    before = _files(source)
    if package_type == "SUMMARY":
        if "summary_manifest.json" not in before:
            raise ValueError("Thiếu summary_manifest.json")
        after = dict(before)
        after["summary_manifest.json"] = rebuild_summary_manifest(source)
        return PackageSnapshotPlan("SUMMARY", source, after, _changes(before, after))
    if package_type == "STORY":
        migration = migrate_extracted_package(source)
        after = dict(migration.members)
        after[migration.archive_name] = migration.archive_bytes
        return PackageSnapshotPlan(
            "STORY", source, after, _changes(before, after), migration.archive_name,
            migration.archive_bytes, migration.report,
        )
    raise ValueError("package_type phải là STORY hoặc SUMMARY")


def _verify_exact(root: Path, expected: Mapping[str, bytes]) -> None:
    actual = _files(root)
    if set(actual) != set(expected):
        raise ValueError("Hậu kiểm exact file-set chưa đạt")
    mismatches = [name for name in expected if actual[name] != expected[name]]
    if mismatches:
        raise ValueError("Hậu kiểm exact bytes chưa đạt: " + ", ".join(mismatches[:5]))


def publish_package_snapshot(plan: PackageSnapshotPlan, destination: Path) -> dict[str, Any]:
    """Atomically create a new snapshot, then verify exact bytes and its manifest."""
    target = destination.expanduser().resolve()
    if target == plan.source or target.is_relative_to(plan.source):
        raise ValueError("Snapshot đích phải nằm ngoài package nguồn")
    if target.exists():
        raise ValueError("Snapshot đích phải là đường dẫn mới chưa tồn tại")
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{target.name}.snapshot-", dir=target.parent))
    try:
        for name, raw in plan.files.items():
            output = staging / Path(name)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_bytes(raw)
        _verify_exact(staging, plan.files)
        if plan.package_type == "SUMMARY":
            issues = summary_manifest_issues(staging)
            if issues:
                raise ValueError("Hậu kiểm manifest chưa đạt: " + "; ".join(issues))
        else:
            inspection = inspect_directory(staging)
            failed = [row for row in inspection.get("checks", []) if row.get("status") == "FAIL"]
            if failed:
                raise ValueError("Hậu kiểm manifest chưa đạt: " + "; ".join(str(row.get("detail")) for row in failed[:5]))
        os.replace(staging, target)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return {
        "path": str(target), "exact_bytes": "PASS", "manifest": "PASS",
        "file_count": len(plan.files),
    }


def render_package_snapshot_dry_run(
    st: Any, root: Path, package_type: str, state: Any, *, key: str
) -> None:
    """Render the same immutable package repair UI for Story and Summary."""
    st.markdown("##### Bản sao trước khi chuyển đổi và sửa lỗi")
    st.caption("Dry-run chỉ đọc package nguồn. Áp dụng luôn tạo snapshot mới và hậu kiểm exact bytes/manifest.")
    plan_key = f"{key}_plan"
    if st.button("Tạo dry-run", key=f"{key}_dry_run"):
        try:
            state[plan_key] = plan_package_snapshot(root, package_type)
        except (OSError, ValueError, KeyError) as exc:
            st.error(f"Không thể lập kế hoạch: {exc}")
    plan = state.get(plan_key)
    if not isinstance(plan, PackageSnapshotPlan):
        return
    counts = {action: sum(row["action"] == action for row in plan.changes) for action in ("CREATE", "MODIFY", "REMOVE")}
    columns = st.columns(3)
    for column, action in zip(columns, ("CREATE", "MODIFY", "REMOVE")):
        column.metric(action, counts[action])
    if plan.changes:
        st.dataframe(list(plan.changes), hide_index=True, width="stretch")
    else:
        st.info("Không có byte nào cần thay đổi; vẫn có thể tạo snapshot độc lập.")
    default = root.parent / f"{root.name}_{package_type.lower()}_snapshot"
    destination = Path(st.text_input("Snapshot đích mới", value=str(default), key=f"{key}_destination"))
    if st.button("Tạo snapshot và hậu kiểm", type="primary", key=f"{key}_publish"):
        try:
            result = publish_package_snapshot(plan, destination)
        except (OSError, ValueError) as exc:
            st.error(f"Không thể tạo snapshot: {exc}")
        else:
            state[f"{key}_result"] = result
    if state.get(f"{key}_result"):
        result = state[f"{key}_result"]
        st.success(f"Đã tạo {result['path']} · exact bytes PASS · manifest PASS")


__all__ = [
    "PackageSnapshotPlan", "plan_package_snapshot", "publish_package_snapshot",
    "render_package_snapshot_dry_run",
]
