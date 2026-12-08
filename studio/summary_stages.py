"""Build unified Summary checkpoints from canonical artifacts."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping

from studio.artifact_validation import strict_json_bytes
from studio.unified_package import build_unified, inspect_unified
from studio.workflow_builder import publish_package_atomic
from studio.workflow_package import read_archive


def _publish(files: Mapping[str, bytes], output: Path, overwrite: bool, parent: bytes | None = None,
             parent_receipt: Mapping[str, object] | None = None) -> Path:
    if output.exists() and not overwrite:
        raise FileExistsError(output)
    payload = build_unified(files, "SUMMARY", parent_zip=parent, parent_receipt=parent_receipt)
    publish_package_atomic(output, payload)
    return output


def build_summary_stage1(source: Path, output: Path, *, overwrite: bool = False) -> Path:
    """Package the canonical Stage 1 artifacts in a source directory."""
    if not source.is_dir():
        raise ValueError("Provide a directory containing canonical Summary Stage 1 artifacts")
    files = {}
    for path in source.rglob("*"):
        if path.is_symlink():
            raise ValueError(f"Unexpected symlink: {path}")
        if path.is_file():
            files[path.relative_to(source).as_posix()] = path.read_bytes()
    if strict_json_bytes(files.get("package.json", b"{}")).get("stage") != 1:
        raise ValueError("Expected Summary Stage 1 package.json")
    return _publish(files, output, overwrite)


def _build_media_stage(
    stage: int, source: Path, output: Path, media_root: Path,
    media_review: Mapping[str, Any], overwrite: bool,
    parent_receipt: Mapping[str, object] | None,
) -> Path:
    parent_zip = source.read_bytes()
    members = read_archive(parent_zip)
    package, errors = inspect_unified(members, "SUMMARY")
    if errors:
        raise ValueError("; ".join(errors))
    if package["stage"] != stage - 1 or package["status"] != "COMPLETE":
        raise ValueError(f"Expected COMPLETE Summary Stage {stage - 1}")
    orientation = "landscape" if stage == 2 else "portrait"
    media = media_root / orientation if (media_root / orientation).is_dir() else media_root
    files = {name: raw for name, raw in members.items() if name != "manifest.json"}
    for path in media.glob("*.png"):
        if path.is_symlink():
            raise ValueError(f"Unexpected symlink: {path}")
        files[f"{orientation}/{path.name}"] = path.read_bytes()
    package = dict(package, stage=stage, status="PARTIAL", parent_package_sha256=hashlib.sha256(parent_zip).hexdigest())
    report = {
        "schema_version": package["schema_version"], "prompt_version": package["prompt_version"], "stage": stage,
        "status": "PARTIAL", "checks": [], "limitations": [],
        "remaining_work": ["Verify required production gates"],
    }
    for name, document in (
        ("package.json", package), ("validation_report.json", report), ("media_review.json", media_review),
    ):
        files[name] = json.dumps(document, ensure_ascii=False, allow_nan=False).encode("utf-8")
    return _publish(files, output, overwrite, parent_zip, parent_receipt)


def build_summary_stage2(
    stage1: Path, output: Path, media_root: Path, media_review: Mapping[str, Any],
    *, overwrite: bool = False, parent_receipt: Mapping[str, object] | None = None,
) -> Path:
    return _build_media_stage(2, stage1, output, media_root, media_review, overwrite, parent_receipt)


def build_summary_stage3(
    stage2: Path, output: Path, media_root: Path, media_review: Mapping[str, Any],
    *, overwrite: bool = False, parent_receipt: Mapping[str, object] | None = None,
) -> Path:
    return _build_media_stage(3, stage2, output, media_root, media_review, overwrite, parent_receipt)
