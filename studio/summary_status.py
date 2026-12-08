"""Unified production status and asset inventory for Summary Studio."""

from __future__ import annotations

import hashlib
import json
import wave
from pathlib import Path
from typing import Any, Mapping

from PIL import Image, UnidentifiedImageError

from studio.summary_workflow import summary_manifest_issues

STATUS_ORDER = ("FAIL", "STALE", "PARTIAL", "NOT_VERIFIED", "PASS")


def _json_object(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path.name} root phải là object")
    return value


def _gate_status(validation: Mapping[str, Any] | None) -> tuple[str, list[str]]:
    if validation is None:
        return "NOT_VERIFIED", ["Thiếu summary_validation_report.json"]
    checks = validation.get("checks")
    if not isinstance(checks, list):
        return "FAIL", ["summary_validation_report.checks không hợp lệ"]
    blockers: list[str] = []
    unverified: list[str] = []
    for row in checks:
        if not isinstance(row, Mapping):
            blockers.append("Gate không đúng cấu trúc")
            continue
        status = row.get("status")
        label = str(row.get("id") or "UNKNOWN")
        if status == "FAIL":
            blockers.append(label)
        elif status not in {"PASS", "NOT_APPLICABLE"}:
            unverified.append(label)
    if blockers:
        return "FAIL", blockers
    if unverified:
        return "NOT_VERIFIED", unverified
    return "PASS", []


def summary_production_status(root: Path) -> dict[str, Any]:
    """Return independent content, projection, media, package and publish states."""
    validation = _json_object(root / "summary_validation_report.json")
    manifest = _json_object(root / "summary_manifest.json")
    stage = _json_object(root / "summary_stage.json")
    gate_status, gate_blockers = _gate_status(validation)

    canonical = "PASS" if (root / "summary.json").is_file() else "FAIL"
    projection_names = (
        "summary_visual_plan.json",
        "summary_image_prompts.json",
        "story.json",
        "visual_plan.json",
        "video_prompts.json",
    )
    missing_projection = [name for name in projection_names if not (root / name).is_file()]
    projection = "PASS" if not missing_projection else "PARTIAL"

    media_rows = summary_asset_inventory(root)
    required_rows = [row for row in media_rows if row["required"]]
    media_failures = [row["path"] for row in required_rows if row["status"] != "PASS"]
    media = "PASS" if required_rows and not media_failures else "PARTIAL"
    delivery_rows = summary_delivery_inventory(root)
    delivery_audit = summary_delivery_audit_status(root)
    delivery_blockers: list[str] = []
    if delivery_rows:
        failed_delivery = [row["path"] for row in delivery_rows if row["status"] == "FAIL"]
        unverified_delivery = [
            row["path"] for row in delivery_rows if row["status"] == "NOT_VERIFIED"
        ]
        if failed_delivery:
            media = "FAIL"
            delivery_blockers.extend(f"Media lỗi: {name}" for name in failed_delivery)
        elif unverified_delivery:
            media = "NOT_VERIFIED"
            delivery_blockers.extend(
                f"Media chưa xác minh: {name}" for name in unverified_delivery
            )
        if delivery_audit["status"] != "PASS":
            delivery_blockers.extend(delivery_audit["issues"])

    manifest_errors: list[str] = []
    if manifest is None:
        package = "NOT_VERIFIED"
        manifest_errors.append("Thiếu summary_manifest.json")
    else:
        manifest_errors = summary_manifest_issues(root)
        package = "FAIL" if manifest_errors else "PASS"

    blockers = {
        "content": ([] if canonical == "PASS" else ["Thiếu summary.json"])
        + gate_blockers,
        "projection": missing_projection,
        "media": (
            media_failures + delivery_blockers
            if required_rows
            else ["Chưa có render plan/media"] + delivery_blockers
        ),
        "package": manifest_errors,
    }
    publish = (
        "PASS"
        if all(value == "PASS" for value in (canonical, gate_status, projection, media, package))
        and manifest is not None
        and manifest.get("status") == "COMPLETE"
        and (stage is None or stage.get("status") == "COMPLETE")
        else "PARTIAL"
    )
    return {
        "content": canonical if canonical != "PASS" else gate_status,
        "projection": projection,
        "media": media,
        "package": package,
        "publish": publish,
        "blockers": blockers,
        "stage": stage.get("stage") if stage else None,
        "package_status": manifest.get("status") if manifest else None,
        "delivery_audit": delivery_audit["status"],
    }


def summary_asset_inventory(root: Path) -> list[dict[str, Any]]:
    """Inspect expected Summary images without treating technical checks as semantic review."""
    plan = _json_object(root / "summary_render_plan.json") or {}
    review = _json_object(root / "summary_media_review.json") or {}
    reviews = {
        str(row.get("asset_id")): row
        for row in review.get("assets", [])
        if isinstance(row, Mapping) and row.get("asset_id")
    }
    rows: list[dict[str, Any]] = []
    for asset in plan.get("assets", []):
        if not isinstance(asset, Mapping) or not isinstance(asset.get("output_path"), str):
            continue
        relative = str(asset["output_path"])
        path = root / relative
        width = height = size = None
        digest = None
        issues: list[str] = []
        if not path.is_file():
            issues.append("MISSING_ASSET")
        else:
            raw = path.read_bytes()
            size = len(raw)
            digest = hashlib.sha256(raw).hexdigest()
            try:
                with Image.open(path) as image:
                    width, height = image.size
                    image.verify()
            except (OSError, UnidentifiedImageError):
                issues.append("CORRUPT_IMAGE")
        observed = reviews.get(str(asset.get("asset_id")))
        review_status = "NOT_VERIFIED"
        if isinstance(observed, Mapping):
            checks = observed.get("checks")
            if observed.get("status") == "PASS" or (
                isinstance(checks, Mapping)
                and checks
                and all(value in {"PASS", "NOT_APPLICABLE", "PASS_WITH_DISCLOSED_VARIATION"} for value in checks.values())
            ):
                review_status = "PASS"
            elif observed.get("status") == "FAIL" or (
                isinstance(checks, Mapping) and any(value == "FAIL" for value in checks.values())
            ):
                review_status = "FAIL"
        status = "FAIL" if issues or review_status == "FAIL" else "PASS" if review_status == "PASS" else "NOT_VERIFIED"
        rows.append({
            "asset_id": asset.get("asset_id"),
            "scene_id": asset.get("scene_id"),
            "orientation": asset.get("orientation"),
            "required": bool(asset.get("required")),
            "path": relative,
            "status": status,
            "review_status": review_status,
            "width": width,
            "height": height,
            "size_bytes": size,
            "sha256": digest,
            "issues": issues,
        })
    return rows


def summary_delivery_inventory(root: Path) -> list[dict[str, Any]]:
    """List local audio, subtitle and video deliveries with lightweight facts."""
    suffix_kinds = {
        ".wav": "AUDIO",
        ".mp3": "AUDIO",
        ".m4a": "AUDIO",
        ".srt": "SUBTITLE",
        ".vtt": "SUBTITLE",
        ".mp4": "VIDEO",
        ".webm": "VIDEO",
        ".mov": "VIDEO",
    }
    audit = summary_delivery_audit_status(root)
    media_audit = summary_delivery_media_audit(root)
    manifest = _json_object(root / "summary_manifest.json") or {}
    manifest_rows = {
        str(row.get("path")): row
        for row in manifest.get("files", [])
        if isinstance(row, Mapping) and isinstance(row.get("path"), str)
    }
    rows: list[dict[str, Any]] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in suffix_kinds:
            continue
        relative = path.relative_to(root)
        if any(part.startswith(".") for part in relative.parts):
            continue
        raw = path.read_bytes()
        duration = None
        cue_count = None
        issues: list[str] = []
        if path.suffix.lower() == ".wav":
            try:
                with wave.open(str(path), "rb") as audio:
                    rate = audio.getframerate()
                    duration = audio.getnframes() / rate if rate else None
            except (wave.Error, OSError):
                issues.append("INVALID_WAV")
        elif path.suffix.lower() in {".srt", ".vtt"}:
            try:
                text = raw.decode("utf-8-sig")
            except UnicodeError:
                issues.append("INVALID_UTF8")
            else:
                cue_count = sum("-->" in line for line in text.splitlines())
                if cue_count == 0:
                    issues.append("NO_CUES")
        relative_name = relative.as_posix()
        manifest_row = manifest_rows.get(relative_name)
        manifest_match = (
            isinstance(manifest_row, Mapping)
            and manifest_row.get("size_bytes") == len(raw)
            and manifest_row.get("sha256") == hashlib.sha256(raw).hexdigest()
        )
        audit_row = media_audit.get(relative_name)
        per_media_status = "NOT_VERIFIED"
        if isinstance(audit_row, Mapping):
            if audit_row.get("sha256") != hashlib.sha256(raw).hexdigest():
                per_media_status = "FAIL"
                issues.append("DELIVERY_AUDIT_HASH_MISMATCH")
            elif audit_row.get("status") == "PASS":
                per_media_status = "PASS"
            elif audit_row.get("status") == "FAIL":
                per_media_status = "FAIL"
                issues.append("DELIVERY_AUDIT_FAIL")
        verified = (
            audit["status"] == "PASS"
            and per_media_status == "PASS"
            and manifest_match
            and not issues
        )
        rows.append({
            "path": relative_name,
            "kind": suffix_kinds[path.suffix.lower()],
            "size_bytes": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest(),
            "duration_seconds": duration,
            "cue_count": cue_count,
            "status": "FAIL" if issues else "PASS" if verified else "NOT_VERIFIED",
            "manifest_match": manifest_match,
            "delivery_audit": per_media_status,
            "issues": issues,
        })
    return rows


def summary_delivery_media_audit(root: Path) -> dict[str, dict[str, Any]]:
    """Return per-file delivery decisions; summary-only audits intentionally yield none."""
    candidates = (
        root / "summary_delivery_audit.json",
        root / "delivery_audit.json",
        root.parent / f"{root.name}.delivery_audit.json",
    )
    path = next((candidate for candidate in candidates if candidate.is_file()), None)
    if path is None:
        return {}
    try:
        audit = _json_object(path) or {}
    except (OSError, UnicodeError, ValueError, json.JSONDecodeError):
        return {}
    rows = audit.get("media")
    if not isinstance(rows, list):
        assets = audit.get("assets")
        rows = assets.get("media") if isinstance(assets, Mapping) else None
    if not isinstance(rows, list):
        return {}
    result: dict[str, dict[str, Any]] = {}
    for row in rows:
        if not isinstance(row, Mapping) or not isinstance(row.get("path"), str):
            continue
        status = str(row.get("status") or "NOT_VERIFIED").upper()
        result[str(row["path"])] = {
            "path": str(row["path"]),
            "sha256": row.get("sha256"),
            "status": "PASS" if status in {"PASS", "COMPLETE"} else "FAIL" if status == "FAIL" else "NOT_VERIFIED",
            "checks": row.get("checks") if isinstance(row.get("checks"), Mapping) else {},
        }
    return result


def summary_delivery_audit_status(root: Path) -> dict[str, Any]:
    """Verify a delivery audit is bound to the exact current Summary manifest bytes."""
    candidates = (
        root / "summary_delivery_audit.json",
        root / "delivery_audit.json",
        root.parent / f"{root.name}.delivery_audit.json",
    )
    path = next((candidate for candidate in candidates if candidate.is_file()), None)
    if path is None:
        return {"status": "NOT_VERIFIED", "path": None, "issues": ["Thiếu delivery audit"]}
    try:
        audit = _json_object(path)
    except (OSError, UnicodeError, ValueError, json.JSONDecodeError) as exc:
        return {"status": "FAIL", "path": str(path), "issues": [str(exc)]}
    issues: list[str] = []
    manifest_path = root / "summary_manifest.json"
    if not manifest_path.is_file():
        issues.append("Thiếu summary_manifest.json")
    else:
        digest = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
        package = audit.get("package") if isinstance(audit, Mapping) else None
        if not isinstance(package, Mapping) or package.get("summary_manifest_sha256") != digest:
            issues.append("Delivery audit không bind exact summary_manifest.json")
        if isinstance(package, Mapping) and package.get("directory") not in {None, root.name}:
            issues.append("Delivery audit tham chiếu directory khác")
    verification = audit.get("verification") if isinstance(audit, Mapping) else None
    if audit is None or audit.get("status") != "COMPLETE":
        issues.append("Delivery audit chưa COMPLETE")
    if not isinstance(verification, Mapping):
        issues.append("Thiếu verification")
    else:
        for field in ("directory_audit", "zip_audit", "extracted_audit"):
            if verification.get(field) != "PASS":
                issues.append(f"{field} chưa PASS")
        if verification.get("manifest_issues") != 0:
            issues.append("Delivery audit còn manifest issues")
    return {
        "status": "FAIL" if issues else "PASS",
        "path": path.name,
        "issues": issues,
    }


__all__ = [
    "summary_asset_inventory",
    "summary_delivery_audit_status",
    "summary_delivery_media_audit",
    "summary_delivery_inventory",
    "summary_production_status",
]
