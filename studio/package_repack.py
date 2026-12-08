"""Rebuild manifest entries for a working copy of a package."""
from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
from pathlib import Path

from studio.artifact_validation import strict_json_bytes
from studio.unified_package import (
    inspect_unified,
    lineage_errors,
    manifest_errors,
    write_unified_archive,
)
from studio.workflow_package import read_archive


def prepare_repack(source: dict[str, bytes]) -> tuple[dict, list[dict]]:
    members = dict(source)
    if "manifest.json" not in members:
        raise ValueError("Thiếu manifest.json")
    manifest = strict_json_bytes(members["manifest.json"])
    if not isinstance(manifest, dict):
        raise ValueError("manifest.json phải là đối tượng JSON.")
    previous = {
        row["path"]: row for row in manifest.get("entries", [])
        if isinstance(row, dict) and isinstance(row.get("path"), str)
    } if isinstance(manifest.get("entries"), list) else {}
    changes = []
    entries = []
    for name, raw in sorted(members.items()):
        if name == "manifest.json":
            continue
        row = previous.get(name, {"path": name})
        entries.append(row)
        size = len(raw)
        digest = hashlib.sha256(raw).hexdigest()
        if type(row.get("size")) is int and row["size"] == size and row.get("sha256") == digest:
            continue
        changes.append({
            "Tệp": name, "Byte khai báo": str(row.get("size")), "Byte thực tế": size,
            "SHA-256 khai báo": str(row.get("sha256")), "SHA-256 thực tế": digest,
        })
        row.update(size=size, sha256=digest)
    for name in sorted(previous.keys() - members.keys()):
        row = previous[name]
        changes.append({
            "Tệp": name, "Byte khai báo": str(row.get("size")), "Byte thực tế": None,
            "SHA-256 khai báo": str(row.get("sha256")), "SHA-256 thực tế": None,
        })
    if not changes and not manifest_errors(members, manifest):
        return members, changes

    manifest["entries"] = entries
    members["manifest.json"] = json.dumps(manifest, ensure_ascii=False).encode("utf-8")
    return members, changes


def mark_repack_partial(members: dict[str, bytes], package: dict) -> dict[str, bytes]:
    limitations = package.get("limitations")
    edited = dict(
        package,
        status="PARTIAL",
        limitations=[
            *(limitations if isinstance(limitations, list) else []),
            "Đã chỉnh sửa từ gói COMPLETE. Cần kiểm định lại.",
        ],
    )
    working_copy = dict(members)
    working_copy["package.json"] = json.dumps(edited, ensure_ascii=False).encode("utf-8")
    report_raw = working_copy.get("validation_report.json")
    if report_raw is not None:
        try:
            report = strict_json_bytes(report_raw)
        except ValueError:
            # Preserve invalid input so it remains visible in the repair warnings.
            pass
        else:
            updated_report = dict(report, status="PARTIAL")
            working_copy["validation_report.json"] = json.dumps(
                updated_report, ensure_ascii=False,
            ).encode("utf-8")
    rebuilt, _ = prepare_repack(working_copy)
    return rebuilt


def verify_repack(
    members: dict, changes: list[dict], kind: str, parent: bytes | None,
) -> None:
    package = validate_repack(members, kind, parent)
    if package["status"] == "COMPLETE":
        # Require parent evidence for repaired payloads of a COMPLETE package.
        inherited = read_archive(parent) if parent is not None else {}
        mutable = {"package.json", "manifest.json", "validation_report.json", "media_review.json"}
        for row in changes:
            name = row["Tệp"]
            if name in mutable or name not in members or inherited.get(name) != members[name]:
                raise ValueError("Cần xác minh lại bằng chứng COMPLETE cho các tệp có sai lệch.")


def validate_repack(
    members: dict, kind: str, parent: bytes | None,
) -> dict:
    package, errors = inspect_unified(members, kind)
    if not errors and package["stage"] > 1:
        errors = (
            lineage_errors(members, kind, parent)
            if parent is not None else ["Cần ZIP gốc của Stage liền trước."]
        )
    if errors:
        raise ValueError("\n".join(errors))
    return package


def create_repacked_zip(
    members: dict, kind: str, parent: bytes | None, *, allow_warnings: bool = False,
) -> bytes:
    payload = write_unified_archive(members)
    archived = read_archive(payload)
    if not allow_warnings:
        validate_repack(archived, kind, parent)
    return payload


def unpack_repacked_project(payload: bytes, directory: Path) -> Path:
    members = read_archive(payload)
    target = Path(tempfile.mkdtemp(prefix=f"{directory.name}-repacked-", dir=directory.parent))
    try:
        for name, raw in members.items():
            path = target / name
            if not path.resolve().is_relative_to(target.resolve()):
                raise ValueError(f"Đường dẫn ngoài thư mục dự án: {name}")
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as output:
                output.write(raw)
    except (OSError, ValueError):
        shutil.rmtree(target)
        raise
    return target
