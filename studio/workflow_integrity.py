"""Package serialization and directory integrity planning."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import unicodedata
import zipfile
from io import BytesIO
from pathlib import Path
from typing import Any, Mapping

from studio.image_prompt_validation import image_prompt_asset_diagnostics
from studio.prompt_contract import (
    PromptContract,
    prompt_contract_for_version,
)
from studio.workflow_package import (
    CHECK_FIELDS,
    CHECK_METHODS,
    CHECK_STATUSES,
    _expected_payload,
    active_image_basenames,
    inspect_members,
    read_archive,
    read_json,
    safe_name,
)

REPORT_FIELDS = (
    "schema_version", "prompt_version", "stage", "status", "input_sources",
    "checks", "limitations", "remaining_work", "archive_validation",
)


def _json_bytes(value: Any) -> bytes:
    return unicodedata.normalize("NFC", json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)).encode("utf-8")


def _archive_bytes(members: Mapping[str, bytes]) -> bytes:
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in sorted(members):
            info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, members[name])
    return buffer.getvalue()


def _validate_report_contract(report: Mapping[str, Any], contract: PromptContract, stage: int) -> None:
    """Reject malformed reports before a manifest can certify them."""
    if tuple(report) != REPORT_FIELDS:
        raise ValueError("validation_report không đúng closed schema")
    if report.get("prompt_version") != contract.version_label or report.get("stage") != stage:
        raise ValueError(f"validation_report không khớp prompt/stage v{contract.version_label}")
    if report.get("schema_version") != contract.story_validation_schema_version:
        raise ValueError("validation_report không khớp package schema")
    if report.get("status") not in {"COMPLETE", "PARTIAL", "BLOCKED"}:
        raise ValueError("validation_report.status không hợp lệ")
    # v5.0/v5.1 packages are accepted only as legacy migration inputs.  Their
    # report payload predates the closed nested schema introduced in v5.2.
    if contract.version < (5, 2, 0):
        return
    for key in ("input_sources", "limitations", "remaining_work"):
        value = report.get(key)
        if not isinstance(value, list) or not all(isinstance(item, str) and item.strip() for item in value):
            raise ValueError(f"validation_report.{key} phải là array string")
    archive = report.get("archive_validation")
    if (not isinstance(archive, Mapping) or set(archive) != {"status", "details"}
            or archive.get("status") not in CHECK_STATUSES
            or not isinstance(archive.get("details"), str) or not archive["details"].strip()):
        raise ValueError("validation_report.archive_validation không hợp lệ")
    checks = report.get("checks")
    if not isinstance(checks, list):
        raise ValueError("validation_report.checks phải là array")
    seen: set[str] = set()
    for row in checks:
        if (not isinstance(row, Mapping) or set(row) != CHECK_FIELDS
                or not isinstance(row.get("id"), str) or not row["id"].strip()
                or row["id"] in seen or row.get("status") not in CHECK_STATUSES
                or row.get("method") not in CHECK_METHODS
                or type(row.get("required")) is not bool
                or not isinstance(row.get("target"), str) or not row["target"].strip()
                or not isinstance(row.get("details"), str) or not row["details"].strip()):
            raise ValueError("validation_report.checks chứa record không hợp lệ")
        seen.add(row["id"])


def _sync_image_prompt_dependents(files: dict[str, bytes]) -> dict[str, bytes]:
    """Synchronize exact projections and invalidate evidence after asset edits."""
    changed: dict[str, bytes] = {}
    image_prompts = read_json(files["image_prompts.json"])
    prompt_assets = image_prompts.get("assets")
    if not isinstance(prompt_assets, list):
        raise ValueError("image_prompts.assets phải là array")
    prompt_by_basename = {
        row.get("basename"): row for row in prompt_assets
        if isinstance(row, Mapping) and isinstance(row.get("basename"), str)
    }
    if len(prompt_by_basename) != len(prompt_assets):
        raise ValueError("image_prompts.assets phải có basename duy nhất")
    if "visual_plan.json" in files:
        visual_plan = read_json(files["visual_plan.json"])
        visual_assets = visual_plan.get("assets")
        if not isinstance(visual_assets, list):
            raise ValueError("visual_plan.assets phải là array")
        exact_fields = (
            "basename", "role", "source_script_ids", "character_ids", "brief",
            "landscape_prompt", "portrait_prompt",
        )
        for visual_asset in visual_assets:
            if not isinstance(visual_asset, dict):
                raise ValueError("visual_plan.assets[] phải là object")
            basename = visual_asset.get("basename")
            prompt_asset = prompt_by_basename.get(basename)
            if prompt_asset is None:
                raise ValueError(f"visual_plan asset không có image prompt tương ứng: {basename}")
            for field in exact_fields:
                visual_asset[field] = prompt_asset.get(field)
        visual_raw = _json_bytes(visual_plan)
        if visual_raw != files["visual_plan.json"]:
            files["visual_plan.json"] = visual_raw
            changed["visual_plan.json"] = visual_raw
    if "validation_report.json" in files:
        report = read_json(files["validation_report.json"])
        archive_validation = report.get("archive_validation")
        if not isinstance(archive_validation, dict):
            raise ValueError("validation_report.archive_validation phải là object")
        archive_validation.update({
            "status": "NOT_CHECKED",
            "details": "Checkpoint vừa được tái tạo; cần xác minh archive mới.",
        })
        affected = {
            "SCHEMA_LINKS", "IMAGE_PROMPT_SCHEMA", "IMAGE_PROMPT_SOURCE_BINDING",
            "IMAGE_PROMPT_CHARACTER_LINKS",
        }
        checks = report.get("checks")
        if isinstance(checks, list):
            for check in checks:
                if isinstance(check, dict) and check.get("id") in affected:
                    check["status"] = "NOT_CHECKED"
                    check["details"] = "Cần chạy lại sau khi sửa ánh xạ asset/image prompt."
        report_raw = _json_bytes(report)
        if report_raw != files["validation_report.json"]:
            files["validation_report.json"] = report_raw
            changed["validation_report.json"] = report_raw
    return changed


def _stage_number(stage: object) -> int:
    if type(stage) is int and stage in range(1, 5):
        return stage
    if isinstance(stage, str) and stage in {f"STAGE{i}" for i in range(1, 5)}:
        return int(stage[-1])
    raise ValueError("Stage phải là 1..4 hoặc STAGE1..STAGE4; contract quyết định stage được hỗ trợ")


def _origin_stage(path: str, stage: int, parent_manifest: Mapping[str, Any] | None,
                  contract: PromptContract) -> int:
    if parent_manifest:
        for row in parent_manifest.get("files", []):
            if isinstance(row, Mapping) and row.get("path") == path:
                return int(row["origin_stage"])
    if path in {"story.json"} or path == "series_anchor.json":
        return 1
    if contract.version >= (5, 0, 0) and path in {"image_prompts.json", "video_prompts.json"}:
        return 1
    if path.startswith("characters/") and contract.version >= (5, 2, 0):
        return 1
    if path.startswith(("characters/", "landscape/")) or path in {"visual_plan.json", "visual_bible.txt"}:
        return 2
    if path.startswith("portrait/"):
        return 3
    return stage


def build_workflow_package(stage: str | int, operation: str, files: Mapping[str, bytes], *,
                           parent: bytes | None = None,
                           parent_receipt: Mapping[str, object] | None = None,
                           contract: PromptContract | None = None) -> tuple[bytes, dict[str, Any]]:
    number = _stage_number(stage)
    if operation not in {"CREATE", "REPAIR"}:
        raise ValueError("operation phải là CREATE hoặc REPAIR")
    from studio.unified_package import build_unified

    if read_json(files.get("package.json", b"{}")).get("stage") != number:
        raise ValueError("package.json stage differs from requested stage")
    if parent is not None and not isinstance(parent, bytes):
        raise ValueError("Provide the original parent ZIP bytes")
    payload = build_unified(files, "STORY", parent_zip=parent, parent_receipt=parent_receipt)
    return payload, inspect_members(read_archive(payload), archive=True, parent=parent)


def publish_package_atomic(destination: Path, payload: bytes) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{destination.name}.", suffix=".tmp", dir=destination.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, destination)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def manifest_digest_mismatches(root: Path) -> list[dict[str, Any]]:
    """Return payload size/hash differences without changing the package."""
    manifest = read_json((root / "manifest.json").read_bytes())
    differences: list[dict[str, Any]] = []
    for row in manifest.get("files", []):
        if not isinstance(row, Mapping) or not isinstance(row.get("path"), str):
            continue
        path = root / Path(row["path"])
        if not path.is_file():
            differences.append({"path": row["path"], "status": "MISSING"})
            continue
        raw = path.read_bytes()
        actual_hash = hashlib.sha256(raw).hexdigest()
        if row.get("size_bytes") != len(raw) or row.get("sha256") != actual_hash:
            differences.append({
                "path": row["path"],
                "status": "CHANGED",
                "manifest_size": row.get("size_bytes"),
                "actual_size": len(raw),
                "manifest_sha256": row.get("sha256"),
                "actual_sha256": actual_hash,
            })
    return differences


def _basename_normalization(
    visual_plan: Mapping[str, Any], listed: set[str], available: set[str], stage: int,
) -> tuple[dict[str, Any] | None, list[dict[str, str]]]:
    """Return a validated candidate when extension-only basename repair is safe."""
    assets = visual_plan.get("assets")
    if not isinstance(assets, list) or not assets:
        return None, []
    candidate = json.loads(json.dumps(visual_plan, ensure_ascii=False))
    changes: list[dict[str, str]] = []
    for row in candidate["assets"]:
        if not isinstance(row, dict):
            return None, []
        old = row.get("basename")
        if not isinstance(old, str) or not safe_name(old) or "/" in old:
            return None, []
        if old.endswith(".png"):
            continue
        # This repair deliberately handles only a missing extension.  It must
        # not guess a replacement for another suffix or a malformed name.
        if Path(old).suffix:
            return None, []
        new = f"{old}.png"
        required = [f"landscape/{new}"]
        if stage >= 3:
            required.append(f"portrait/{new}")
        if any(path not in listed or path not in available for path in required):
            return None, []
        row["basename"] = new
        changes.append({"from": old, "to": new})
    if not changes:
        return None, []
    try:
        active_image_basenames(candidate)
    except (TypeError, ValueError):
        return None, []
    return candidate, changes


def plan_directory_integrity_repair(
    root: Path, *, resolutions: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Describe deterministic, non-destructive repairs available for a package."""
    resolutions = resolutions or {}
    resolved_extra_paths = set(resolutions.get("exclude_paths", []))
    resolved_asset_sources = resolutions.get("asset_source_ids", {})
    manifest = read_json((root / "manifest.json").read_bytes())
    rows = manifest.get("files")
    if not isinstance(rows, list):
        raise ValueError("manifest.files phải là array")
    listed = {row["path"] for row in rows if isinstance(row, Mapping) and isinstance(row.get("path"), str)}
    members = {name: (root / Path(name)).read_bytes() for name in listed if (root / Path(name)).is_file()}
    missing = sorted(listed - set(members))
    actions: list[dict[str, Any]] = []
    blockers: list[str] = []
    paths = [
        path
        for row in rows
        if isinstance(row, Mapping) and isinstance((path := row.get("path")), str)
    ]
    if paths != sorted(paths):
        actions.append({"kind": "SORT_MANIFEST", "detail": "Sắp xếp manifest.files theo path."})
    differences = manifest_digest_mismatches(root)
    changed = [row["path"] for row in differences if row.get("status") == "CHANGED"]
    if changed:
        actions.append({"kind": "REFRESH_DIGESTS", "detail": f"Tính lại size/hash cho {len(changed)} tệp.", "paths": changed})
    if missing:
        blockers.append("Thiếu payload: " + ", ".join(missing))
    if "visual_plan.json" not in members:
        try:
            contract = prompt_contract_for_version(str(manifest.get("prompt_version") or ""))
            stage = int(manifest["stage"])
            expected = _expected_payload(
                {"manifest.json": (root / "manifest.json").read_bytes(), **members},
                stage, contract,
            )
            extras = sorted(listed - expected)
            selected_extras = sorted(set(extras) & resolved_extra_paths)
            if selected_extras:
                actions.append({
                    "kind": "EXCLUDE_EXTRA_FILES",
                    "detail": f"Loại {len(selected_extras)} tệp ngoài contract khỏi manifest/checkpoint; giữ nguyên trên đĩa.",
                    "paths": selected_extras,
                })
            unresolved_extras = [path for path in extras if path not in resolved_extra_paths]
            if unresolved_extras:
                blockers.append("Tệp ngoài file set cần người dùng quyết định: " + ", ".join(unresolved_extras))
        except (KeyError, TypeError, ValueError) as exc:
            blockers.append(f"Không thể suy ra file set: {exc}")
    if "visual_plan.json" in members:
        try:
            contract = prompt_contract_for_version(str(manifest.get("prompt_version") or ""))
            stage = int(manifest["stage"])
            visual_plan = read_json(members["visual_plan.json"])
            normalized, basename_changes = _basename_normalization(visual_plan, listed, set(members), stage)
            planning_members = dict(members)
            if normalized is not None:
                planning_members["visual_plan.json"] = _json_bytes(normalized)
                visual_plan = normalized
                actions.append({
                    "kind": "NORMALIZE_VISUAL_BASENAMES",
                    "detail": f"Thêm phần mở rộng .png cho {len(basename_changes)} basename trong visual_plan.json.",
                    "changes": basename_changes,
                })
            expected = _expected_payload(
                {"manifest.json": (root / "manifest.json").read_bytes(), **planning_members},
                stage,
                contract,
            )
            extras = sorted(listed - expected)
            characters = visual_plan.get("characters")
            by_id = {
                str(row.get("character_id")): row for row in characters
                if isinstance(row, Mapping) and row.get("character_id")
            } if isinstance(characters, list) else {}
            linkable: list[dict[str, str]] = []
            excludable: list[str] = []
            unresolved_paths: list[str] = []
            linked_ids: set[str] = set()
            for path in extras:
                candidate = Path(path)
                character_id = candidate.stem
                row = by_id.get(character_id)
                if candidate.parent.as_posix() == "characters" and candidate.suffix.lower() == ".png" and row is not None:
                    linkable.append({"character_id": character_id, "path": path})
                    linked_ids.add(character_id)
                elif candidate.parent.as_posix() == "characters" and candidate.suffix.lower() == ".png":
                    # An unbound supplemental portrait is useful project data,
                    # but it is not part of the strict workflow package file set.
                    # Exclude it from manifest/checkpoint without deleting it.
                    excludable.append(path)
                else:
                    unresolved_paths.append(path)
            characters_dir = root / "characters"
            disk_character_paths = (
                sorted(
                    f"characters/{path.name}"
                    for path in characters_dir.iterdir()
                    if path.is_file() and path.suffix.lower() == ".png"
                )
                if characters_dir.is_dir() else []
            )
            for path in disk_character_paths:
                character_id = Path(path).stem
                row = by_id.get(character_id)
                if character_id not in linked_ids and row is not None and (
                    row.get("reference_status") != "READY"
                    or row.get("reference_path") != path
                    or row.get("planned_reference_path") != path
                ):
                    linkable.append({"character_id": character_id, "path": path})
                    linked_ids.add(character_id)
            # Character images may already be part of the manifest while the
            # visual plan still labels them DESCRIPTION_ONLY/NOT_APPLICABLE.
            # Detect that semantic mismatch independently of the file-set diff.
            for character_id, row in by_id.items():
                path = f"characters/{character_id}.png"
                if (
                    character_id not in linked_ids
                    and path in listed
                    and path in members
                    and (
                        row.get("reference_status") != "READY"
                        or row.get("reference_path") != path
                        or row.get("planned_reference_path") != path
                    )
                ):
                    linkable.append({"character_id": character_id, "path": path})
                    linked_ids.add(character_id)
            if linkable:
                if contract.version >= (5, 2, 0):
                    blockers.append(
                        "Prompt v5.2 yêu cầu liên kết ảnh reference bằng repair Stage 1 trước Stage 2: "
                        + ", ".join(row["path"] for row in linkable)
                    )
                else:
                    actions.append({"kind": "LINK_CHARACTER_REFERENCES", "detail": f"Liên kết {len(linkable)} ảnh với nhân vật cùng ID trong visual_plan.json.", "links": linkable})
            if excludable:
                actions.append({
                    "kind": "EXCLUDE_UNBOUND_CHARACTER_FILES",
                    "detail": f"Loại {len(excludable)} ảnh nhân vật không liên kết khỏi manifest/checkpoint; giữ nguyên file trong thư mục dự án.",
                    "paths": excludable,
                })
            resolved_unresolved = sorted(set(unresolved_paths) & resolved_extra_paths)
            if resolved_unresolved:
                actions.append({
                    "kind": "EXCLUDE_EXTRA_FILES",
                    "detail": f"Loại {len(resolved_unresolved)} tệp ngoài contract khỏi manifest/checkpoint; giữ nguyên trên đĩa.",
                    "paths": resolved_unresolved,
                })
                unresolved_paths = [path for path in unresolved_paths if path not in resolved_extra_paths]
            if unresolved_paths:
                blockers.append("Tệp ngoài file set cần người dùng quyết định: " + ", ".join(unresolved_paths))
            absent = sorted(expected - listed)
            if absent:
                blockers.append("Manifest thiếu tệp bắt buộc: " + ", ".join(absent))
        except (KeyError, TypeError, ValueError) as exc:
            blockers.append(f"Không thể suy ra file set: {exc}")
    if "image_prompts.json" in members and "story.json" in members:
        try:
            image_prompts = read_json(members["image_prompts.json"])
            story = read_json(members["story.json"])
            diagnostics = image_prompt_asset_diagnostics(image_prompts, story)
            replacements: list[dict[str, Any]] = []
            unresolved_diagnostics: list[dict[str, Any]] = []
            for diagnostic in diagnostics:
                resolution = resolved_asset_sources.get(str(diagnostic["index"]), [])
                if (
                    diagnostic["field"] == "source_script_ids"
                    and diagnostic["code"] == "EMPTY_LIST"
                    and isinstance(resolution, list) and resolution
                    and all(value in diagnostic.get("allowed", []) for value in resolution)
                ):
                    replacements.append({
                        "index": diagnostic["index"], "field": diagnostic["field"],
                        "kind": "SET_REFERENCES", "from": [], "to": resolution,
                    })
                    continue
                if diagnostic["code"] == "DUPLICATES":
                    replacements.append({
                        "index": diagnostic["index"], "field": diagnostic["field"],
                        "kind": "DEDUPLICATE", "from": diagnostic["values"],
                    })
                    continue
                if diagnostic["code"] == "UNKNOWN_REFERENCES":
                    allowed_by_case = {str(value).casefold(): value for value in diagnostic.get("allowed", [])}
                    mapping = {
                        value: allowed_by_case[value.casefold()]
                        for value in diagnostic["values"]
                        if value.casefold() in allowed_by_case
                    }
                    if len(mapping) == len(diagnostic["values"]):
                        replacements.append({
                            "index": diagnostic["index"], "field": diagnostic["field"],
                            "kind": "REMAP_REFERENCES", "mapping": mapping,
                            "from": diagnostic["values"], "to": list(mapping.values()),
                        })
                        continue
                unresolved_diagnostics.append(diagnostic)
            if replacements:
                actions.append({
                    "kind": "REPAIR_IMAGE_PROMPT_ASSETS",
                    "detail": f"Chuẩn hóa an toàn {len(replacements)} trường tham chiếu trong image_prompts.json.",
                    "changes": replacements,
                })
                dependent_paths = [
                    path for path in ("visual_plan.json", "validation_report.json")
                    if path in members
                ]
                if dependent_paths:
                    actions.append({
                        "kind": "SYNC_IMAGE_PROMPT_DEPENDENTS",
                        "detail": "Đồng bộ projection phụ thuộc và vô hiệu hóa bằng chứng cũ cần chạy lại.",
                        "paths": dependent_paths,
                    })
                if not unresolved_diagnostics:
                    # The current invalid asset references can make file-set
                    # derivation fail before the repaired candidate exists.
                    # Candidate inspection below remains the authoritative
                    # safety check, so this derived blocker must not prevent
                    # applying an otherwise deterministic repair.
                    blockers = [
                        blocker for blocker in blockers
                        if not blocker.startswith("Không thể suy ra file set:")
                    ]
            if unresolved_diagnostics:
                blockers.extend(
                    f"assets[{row['index']}].{row['field']}: {row['detail']}"
                    for row in unresolved_diagnostics
                )
        except (TypeError, ValueError) as exc:
            blockers.append(f"Không thể phân tích image_prompts.json: {exc}")
    decision_requests: list[dict[str, Any]] = []
    for blocker in blockers:
        prefix = "Tệp ngoài file set cần người dùng quyết định: "
        if blocker.startswith(prefix):
            decision_requests.extend(
                {"kind": "EXTRA_FILE", "path": path.strip()}
                for path in blocker.removeprefix(prefix).split(",") if path.strip()
            )
    if "image_prompts.json" in members and "story.json" in members:
        try:
            image_prompts = read_json(members["image_prompts.json"])
            story = read_json(members["story.json"])
            scripts = [
                {"id": row.get("id"), "text": row.get("text", "")}
                for row in story.get("script", []) if isinstance(row, Mapping) and isinstance(row.get("id"), str)
            ]
            assets = image_prompts.get("assets", [])
            for diagnostic in image_prompt_asset_diagnostics(image_prompts, story):
                if diagnostic["field"] == "source_script_ids" and diagnostic["code"] == "EMPTY_LIST":
                    index = int(diagnostic["index"])
                    asset = assets[index] if isinstance(assets, list) and index < len(assets) else {}
                    decision_requests.append({
                        "kind": "ASSET_SOURCE_IDS", "index": index,
                        "asset_id": asset.get("asset_id") if isinstance(asset, Mapping) else None,
                        "role": asset.get("role") if isinstance(asset, Mapping) else None,
                        "brief": asset.get("brief") if isinstance(asset, Mapping) else None,
                        "scripts": scripts,
                    })
        except (TypeError, ValueError):
            pass
    return {
        "actions": actions, "blockers": blockers, "decision_requests": decision_requests,
        "can_repair": bool(actions) and not blockers,
    }
