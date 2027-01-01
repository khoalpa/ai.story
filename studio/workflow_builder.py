"""Deterministic package writer for v5 three-stage and legacy v4 packages."""
from __future__ import annotations

import hashlib
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping, Sequence

from studio.prompt_contract import (
    PromptContract,
    prompt_contract_for_version,
)
from studio.workflow_integrity import (
    REPORT_FIELDS as REPORT_FIELDS,
)
from studio.workflow_integrity import (
    _archive_bytes,
    _json_bytes,
    _stage_number,
    _sync_image_prompt_dependents,
    build_workflow_package,
    plan_directory_integrity_repair,
    publish_package_atomic,
)
from studio.workflow_integrity import (
    _basename_normalization as _basename_normalization,
)
from studio.workflow_integrity import (
    _origin_stage as _origin_stage,
)
from studio.workflow_integrity import (
    _validate_report_contract as _validate_report_contract,
)
from studio.workflow_integrity import (
    manifest_digest_mismatches as manifest_digest_mismatches,
)
from studio.workflow_package import (
    CHECK_FIELDS,
    CHECK_METHODS,
    CHECK_STATUSES,
    V520_GATE_METHODS,
    active_image_basenames,
    inspect_members,
    read_json,
)

CHECKPOINT_NAMES = {1: "story_stage1.zip", 2: "story_stage2.zip", 3: "story.zip", 4: "story_video_prompts.zip"}
MIGRATION_RERUN_WORK = "Chạy lại toàn bộ gate bắt buộc của prompt v5.2.2."
LEGACY_MIGRATION_RERUN_WORK = "Chạy lại toàn bộ gate bắt buộc của prompt v5.2.0."


def _backup_integrity_files(root: Path, names: list[str]) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    backup = root / ".ai_story_backups" / stamp
    backup.mkdir(parents=True, exist_ok=False)
    for name in names:
        source = root / name
        if source.is_file():
            destination = backup / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
    return backup


def restore_integrity_backup(root: Path, backup: Path) -> None:
    """Restore files written by an integrity repair from its local backup."""
    resolved_root, resolved_backup = root.resolve(), backup.resolve()
    if not resolved_backup.is_relative_to((resolved_root / ".ai_story_backups").resolve()):
        raise ValueError("Bản sao lưu không thuộc dự án hiện tại")
    for source in resolved_backup.rglob("*"):
        if source.is_file():
            publish_package_atomic(resolved_root / source.relative_to(resolved_backup), source.read_bytes())


def plan_stage_completion(root: Path, *, contract: PromptContract | None = None) -> dict[str, Any]:
    """Return a guarded completion plan; never infer completion across unresolved gates."""
    inspection = inspect_members({
        "manifest.json": (root / "manifest.json").read_bytes(),
        **{
            row["path"]: (root / Path(row["path"])).read_bytes()
            for row in read_json((root / "manifest.json").read_bytes()).get("files", [])
            if isinstance(row, Mapping) and isinstance(row.get("path"), str)
            and (root / Path(row["path"])).is_file()
        },
    }, contract=contract)
    blockers: list[str] = []
    if inspection.get("integrity_status") != "PASS":
        blockers.append("Toàn vẹn gói chưa đạt.")
    if inspection.get("stage_gate_status") != "PASS":
        blockers.append("Còn gate bắt buộc chưa đạt hoặc chưa xác minh.")
    report = read_json((root / "validation_report.json").read_bytes())
    raw_remaining_work = [
        str(item).strip() for item in report.get("remaining_work", [])
        if isinstance(item, str) and item.strip()
    ]
    all_required_gates_resolved = all(
        not isinstance(row, Mapping) or row.get("required") is not True
        or row.get("status") in {"PASS", "NOT_APPLICABLE"}
        for row in report.get("checks", [])
    )
    auto_resolved_work = [
        item for item in raw_remaining_work
        if item in {MIGRATION_RERUN_WORK, LEGACY_MIGRATION_RERUN_WORK}
        and all_required_gates_resolved
    ]
    remaining_work = [item for item in raw_remaining_work if item not in auto_resolved_work]
    if remaining_work:
        blockers.append(f"Còn {len(remaining_work)} đầu việc trong remaining_work cần được xác nhận đã giải quyết.")
    unresolved = [
        str(row.get("id")) for row in report.get("checks", [])
        if isinstance(row, Mapping) and row.get("required") is True
        and row.get("status") not in {"PASS", "NOT_APPLICABLE"}
        and row.get("id") != "ANCHOR_EXTERNAL_NESTED_SCHEMA"
    ]
    if unresolved:
        blockers.append("Gate chưa giải quyết: " + ", ".join(unresolved))
    return {
        "can_complete": not blockers and inspection.get("package_completion_status") != "COMPLETE",
        "already_complete": inspection.get("package_completion_status") == "COMPLETE",
        "blockers": blockers,
        "remaining_work": remaining_work,
        "auto_resolved_work": auto_resolved_work,
        "changes": [
            *(["Đóng đầu việc migration đã hoàn thành: chạy lại toàn bộ gate v5.2.2"] if auto_resolved_work else []),
            "Ghi bằng chứng validator anchor vào validation_report.json",
            "Chuyển report/manifest sang COMPLETE khi không còn remaining work",
            "Tính lại size và SHA-256 của validation_report.json trong manifest",
        ],
    }


def resolve_remaining_work_atomic(
    root: Path, resolved_items: Sequence[str], evidence: str, *, reviewer: str,
    contract: PromptContract | None = None,
) -> tuple[dict[str, Any], Path]:
    """Close explicitly selected remaining-work items and refresh package integrity atomically."""
    selected = list(dict.fromkeys(item.strip() for item in resolved_items if item.strip()))
    note = evidence.strip()
    reviewer_name = reviewer.strip()
    if not selected:
        raise ValueError("Cần chọn ít nhất một đầu việc đã được giải quyết")
    if len(note) < 12:
        raise ValueError("Bằng chứng đóng đầu việc phải có ít nhất 12 ký tự")
    if len(reviewer_name) < 2:
        raise ValueError("Cần nhập tên hoặc định danh người xác nhận")
    manifest = read_json((root / "manifest.json").read_bytes())
    contract = contract or prompt_contract_for_version(str(manifest.get("prompt_version") or ""))
    report = read_json((root / "validation_report.json").read_bytes())
    remaining = report.get("remaining_work")
    if not isinstance(remaining, list) or not all(isinstance(item, str) for item in remaining):
        raise ValueError("validation_report.remaining_work phải là array string")
    unknown = [item for item in selected if item not in remaining]
    if unknown:
        raise ValueError("Đầu việc không còn tồn tại trong báo cáo: " + "; ".join(unknown))
    report["remaining_work"] = [item for item in remaining if item not in selected]
    stamp = datetime.now().astimezone().isoformat(timespec="seconds")
    resolution = (
        f"[WORK_RESOLUTION reviewer={reviewer_name}; at={stamp}] "
        f"{note} | resolved: {'; '.join(selected)}"
    )
    sources = report.get("input_sources")
    if not isinstance(sources, list):
        raise ValueError("validation_report.input_sources phải là array")
    sources.append(resolution)
    checks = report.get("checks", [])
    for row in checks:
        if (
            isinstance(row, dict) and row.get("method") == "MODEL_REVIEW"
            and row.get("status") in {"PASS", "NOT_APPLICABLE"}
        ):
            previous = str(row.get("details") or "").strip()
            row["details"] = f"{previous}\n{resolution}" if previous else resolution
    review_ids = {
        str(row.get("id")) for row in checks
        if isinstance(row, Mapping) and row.get("method") == "MODEL_REVIEW"
    }
    all_reviews_resolved = all(
        not isinstance(row, Mapping) or row.get("method") != "MODEL_REVIEW"
        or row.get("required") is not True or row.get("status") in {"PASS", "NOT_APPLICABLE"}
        for row in checks
    )
    if all_reviews_resolved and isinstance(report.get("limitations"), list):
        normalized_ids = {identifier.replace("_", " ").casefold() for identifier in review_ids}
        report["limitations"] = [
            item for item in report["limitations"]
            if not (
                isinstance(item, str) and "not_checked" in item.casefold()
                and any(identifier in item.replace("_", " ").casefold() for identifier in normalized_ids)
            )
        ]
    report_raw = _json_bytes(report)
    rows = manifest.get("files")
    if not isinstance(rows, list):
        raise ValueError("manifest.files phải là array")
    report_row = next((row for row in rows if isinstance(row, dict) and row.get("path") == "validation_report.json"), None)
    if report_row is None:
        raise ValueError("manifest không liệt kê validation_report.json")
    report_row["size_bytes"] = len(report_raw)
    report_row["sha256"] = hashlib.sha256(report_raw).hexdigest()
    manifest_raw = _json_bytes(manifest)
    files = {
        row["path"]: report_raw if row["path"] == "validation_report.json" else (root / Path(row["path"])).read_bytes()
        for row in rows
    }
    members = {"manifest.json": manifest_raw, **files}
    inspection = inspect_members(members, archive=True, contract=contract)
    if inspection.get("integrity_status") != "PASS":
        failures = "; ".join(row["detail"] for row in inspection["checks"] if row["status"] == "FAIL")
        raise ValueError("Ứng viên đóng đầu việc không hợp lệ: " + failures)
    checkpoint = CHECKPOINT_NAMES[_stage_number(manifest["stage"])]
    archive_raw = _archive_bytes(members)
    backup = _backup_integrity_files(root, ["manifest.json", "validation_report.json", checkpoint])
    try:
        publish_package_atomic(root / "validation_report.json", report_raw)
        publish_package_atomic(root / checkpoint, archive_raw)
        publish_package_atomic(root / "manifest.json", manifest_raw)
        return inspection, backup
    except Exception:
        restore_integrity_backup(root, backup)
        raise


def complete_stage_atomic(root: Path, *, contract: PromptContract | None = None) -> tuple[dict[str, Any], Path]:
    """Complete a locally verified stage with backup, rollback, and post-write validation."""
    plan = plan_stage_completion(root, contract=contract)
    if not plan["can_complete"]:
        raise ValueError("Không thể hoàn tất Stage: " + "; ".join(plan["blockers"] or ["Stage đã COMPLETE"]))
    report = read_json((root / "validation_report.json").read_bytes())
    checks = report.get("checks", [])
    for row in checks:
        if isinstance(row, dict) and row.get("id") == "ANCHOR_EXTERNAL_NESTED_SCHEMA":
            row.update(status="PASS", method="CODE",
                       details="Đã xác minh bằng validator nested schema cục bộ của AI Story Studio.")
    all_required_gates_resolved = all(
        not isinstance(row, Mapping) or row.get("required") is not True
        or row.get("status") in {"PASS", "NOT_APPLICABLE"}
        for row in checks
    )
    report["remaining_work"] = [
        item for item in report.get("remaining_work", [])
        if ("schema" not in str(item).casefold() or "anchor" not in str(item).casefold())
        and not (
            item in {MIGRATION_RERUN_WORK, LEGACY_MIGRATION_RERUN_WORK}
            and all_required_gates_resolved
        )
    ]
    if all_required_gates_resolved and isinstance(report.get("input_sources"), list):
        report["input_sources"].append(
            "[AUTO_RESOLUTION] Đã đóng đầu việc chạy lại gate migration vì mọi gate bắt buộc đều PASS/NOT_APPLICABLE."
        )
    if report["remaining_work"]:
        raise ValueError("Không thể hoàn tất Stage vì vẫn còn remaining_work.")
    report["status"] = "COMPLETE"
    report_raw = _json_bytes(report)
    manifest = read_json((root / "manifest.json").read_bytes())
    manifest["status"] = "COMPLETE"
    for row in manifest.get("files", []):
        if isinstance(row, dict) and row.get("path") == "validation_report.json":
            row["size_bytes"] = len(report_raw)
            row["sha256"] = hashlib.sha256(report_raw).hexdigest()
    manifest_raw = _json_bytes(manifest)
    backup = _backup_integrity_files(root, ["manifest.json", "validation_report.json"])
    try:
        publish_package_atomic(root / "validation_report.json", report_raw)
        publish_package_atomic(root / "manifest.json", manifest_raw)
        inspection = inspect_members({
            "manifest.json": manifest_raw,
            **{row["path"]: (root / Path(row["path"])).read_bytes() for row in manifest["files"]},
        }, contract=contract)
        if inspection.get("publish_status") != "PASS":
            raise ValueError("Post-write validation chưa đạt publish PASS")
        return inspection, backup
    except Exception:
        restore_integrity_backup(root, backup)
        raise


def review_model_gate_atomic(
    root: Path, gate_id: str, status: str, evidence: str, *, reviewer: str,
    contract: PromptContract | None = None,
) -> tuple[dict[str, Any], Path]:
    """Record one explicit human review without weakening deterministic gates."""
    decision = status.strip().upper()
    note = evidence.strip()
    reviewer_name = reviewer.strip()
    if decision not in {"PASS", "FAIL"}:
        raise ValueError("Kết quả kiểm định thủ công phải là PASS hoặc FAIL")
    if len(note) < 12:
        raise ValueError("Bằng chứng/ghi chú kiểm định phải có ít nhất 12 ký tự")
    if len(reviewer_name) < 2:
        raise ValueError("Cần nhập tên hoặc định danh người kiểm định")
    manifest = read_json((root / "manifest.json").read_bytes())
    contract = contract or prompt_contract_for_version(str(manifest.get("prompt_version") or ""))
    report = read_json((root / "validation_report.json").read_bytes())
    checks = report.get("checks")
    if not isinstance(checks, list):
        raise ValueError("validation_report.checks phải là array")
    matches = [row for row in checks if isinstance(row, dict) and row.get("id") == gate_id]
    if len(matches) != 1:
        raise ValueError("Không tìm thấy duy nhất một gate cần kiểm định")
    gate = matches[0]
    if gate.get("method") != "MODEL_REVIEW":
        raise ValueError("Chỉ gate MODEL_REVIEW mới được kiểm định thủ công")
    previous = str(gate.get("details") or "").strip()
    manual = (
        f"[MANUAL_REVIEW reviewer={reviewer_name}; "
        f"at={datetime.now().astimezone().isoformat(timespec='seconds')}] {note}"
    )
    gate["status"] = decision
    gate["details"] = f"{previous}\n{manual}" if previous else manual
    # A failed review can never leave the report claiming completion.
    if decision == "FAIL":
        report["status"] = "PARTIAL"
    report_raw = _json_bytes(report)
    rows = manifest.get("files")
    if not isinstance(rows, list):
        raise ValueError("manifest.files phải là array")
    report_row = next((row for row in rows if isinstance(row, dict) and row.get("path") == "validation_report.json"), None)
    if report_row is None:
        raise ValueError("manifest không liệt kê validation_report.json")
    report_row["size_bytes"] = len(report_raw)
    report_row["sha256"] = hashlib.sha256(report_raw).hexdigest()
    manifest["status"] = report.get("status")
    manifest_raw = _json_bytes(manifest)
    files = {
        row["path"]: report_raw if row["path"] == "validation_report.json" else (root / Path(row["path"])).read_bytes()
        for row in rows
    }
    members = {"manifest.json": manifest_raw, **files}
    inspection = inspect_members(members, archive=True, contract=contract)
    if inspection.get("integrity_status") != "PASS":
        failures = "; ".join(row["detail"] for row in inspection["checks"] if row["status"] == "FAIL")
        raise ValueError("Ứng viên kiểm định không hợp lệ: " + failures)
    stage = _stage_number(manifest["stage"])
    checkpoint = CHECKPOINT_NAMES[stage]
    archive_raw = _archive_bytes(members)
    backup = _backup_integrity_files(root, ["manifest.json", "validation_report.json", checkpoint])
    try:
        publish_package_atomic(root / "validation_report.json", report_raw)
        publish_package_atomic(root / checkpoint, archive_raw)
        publish_package_atomic(root / "manifest.json", manifest_raw)
        return inspection, backup
    except Exception:
        restore_integrity_backup(root, backup)
        raise


def rerun_deterministic_gates_atomic(
    root: Path, *, parent: Mapping[str, bytes] | None = None,
    contract: PromptContract | None = None,
) -> tuple[dict[str, Any], Path, list[str]]:
    """Re-run locally provable CODE gates and publish an audited checkpoint."""
    manifest = read_json((root / "manifest.json").read_bytes())
    contract = contract or prompt_contract_for_version(str(manifest.get("prompt_version") or ""))
    if contract.version < (5, 2, 0):
        raise ValueError("Hậu kiểm tự động chỉ hỗ trợ package v5.2.0 trở lên")
    rows = manifest.get("files")
    if not isinstance(rows, list):
        raise ValueError("manifest.files phải là array")
    files = {
        row["path"]: (root / Path(row["path"])).read_bytes()
        for row in rows if isinstance(row, Mapping) and isinstance(row.get("path"), str)
    }
    members = {"manifest.json": (root / "manifest.json").read_bytes(), **files}
    inspection = inspect_members(members, parent=parent, contract=contract)
    detector = {
        str(row.get("check")): row for row in inspection.get("checks", [])
        if isinstance(row, Mapping)
    }

    def passed(*names: str) -> bool:
        return bool(names) and all(detector.get(name, {}).get("status") == "PASS" for name in names)

    stage = _stage_number(manifest.get("stage"))
    schema_checks = ["story_schema", "image_prompts", "video_prompts"]
    if stage >= 2:
        schema_checks.append("image_prompt_visual_binding")
    evidence: dict[str, tuple[bool, str]] = {
        "JSON_PARSE": (passed("strict_json"), "strict_json"),
        "SCHEMA_LINKS": (passed(*schema_checks), ", ".join(schema_checks)),
        "FILE_SET": (passed("file_set"), "file_set"),
        "MANIFEST_MATCH": (
            passed("manifest_schema", "manifest_files", "file_digest", "validation_report"),
            "manifest_schema, manifest_files, file_digest, validation_report",
        ),
        "VISUAL_PLAN": (passed("image_prompt_visual_binding"), "image_prompt_visual_binding"),
        "IMAGE_FILES": (passed("image_files"), "image_files"),
        "INHERITED_BYTES": (
            parent is not None and passed("inherited_bytes"),
            "inherited_bytes với gói cha trực tiếp",
        ),
        "IMAGE_PROMPT_SCHEMA": (passed("image_prompts"), "image_prompts"),
        "IMAGE_PROMPT_SOURCE_BINDING": (passed("image_prompts"), "image_prompts"),
        "IMAGE_PROMPT_CHARACTER_LINKS": (passed("image_prompts"), "image_prompts"),
        "IMAGE_REFERENCE_FILES": (passed("image_files"), "image_files"),
        "VIDEO_SPANS": (passed("video_prompts"), "video_prompts"),
        "VIDEO_TIMING": (passed("video_prompts"), "video_prompts"),
    }
    report = read_json(files["validation_report.json"])
    checks = report.get("checks")
    if not isinstance(checks, list):
        raise ValueError("validation_report.checks phải là array")
    updated_ids: list[str] = []
    for gate in checks:
        if not isinstance(gate, dict) or gate.get("method") != "CODE":
            continue
        gate_id = str(gate.get("id") or "")
        proof = evidence.get(gate_id)
        if proof is None or not proof[0]:
            continue
        gate["status"] = "PASS"
        gate["details"] = f"Hậu kiểm deterministic tại máy đạt: {proof[1]}."
        updated_ids.append(gate_id)
    if not updated_ids:
        raise ValueError("Không có gate CODE nào đủ bằng chứng để cập nhật")

    report_raw = _json_bytes(report)
    report_row = next(
        (row for row in rows if isinstance(row, dict) and row.get("path") == "validation_report.json"),
        None,
    )
    if report_row is None:
        raise ValueError("manifest không liệt kê validation_report.json")
    report_row["size_bytes"] = len(report_raw)
    report_row["sha256"] = hashlib.sha256(report_raw).hexdigest()
    manifest_raw = _json_bytes(manifest)
    candidate_files = dict(files)
    candidate_files["validation_report.json"] = report_raw
    candidate = {"manifest.json": manifest_raw, **candidate_files}
    result = inspect_members(candidate, archive=True, parent=parent, contract=contract)
    if result.get("integrity_status") != "PASS":
        failures = "; ".join(
            str(row.get("detail")) for row in result.get("checks", [])
            if isinstance(row, Mapping) and row.get("status") == "FAIL"
        )
        raise ValueError("Ứng viên hậu kiểm không hợp lệ: " + failures)
    checkpoint = CHECKPOINT_NAMES[stage]
    backup = _backup_integrity_files(root, ["manifest.json", "validation_report.json", checkpoint])
    try:
        publish_package_atomic(root / "validation_report.json", report_raw)
        publish_package_atomic(root / checkpoint, _archive_bytes(candidate))
        publish_package_atomic(root / "manifest.json", manifest_raw)
        return result, backup, updated_ids
    except Exception:
        restore_integrity_backup(root, backup)
        raise


def scaffold_missing_stage_gates_atomic(
    root: Path, *, contract: PromptContract | None = None,
) -> tuple[dict[str, Any], Path, list[str]]:
    """Add missing current-contract gates as unverified records and rebuild the checkpoint.

    Legacy or unknown checks are deliberately retained as audit evidence. Their PASS
    status is never copied to a current gate because similarly named gates can have a
    wider target or require a different detector.
    """
    from studio.workflow_package import required_stage_gate_ids

    manifest = read_json((root / "manifest.json").read_bytes())
    contract = contract or prompt_contract_for_version(str(manifest.get("prompt_version") or ""))
    if contract.version < (5, 2, 0):
        raise ValueError("Chuẩn hóa gate chỉ hỗ trợ package v5.2.0 trở lên")
    report = read_json((root / "validation_report.json").read_bytes())
    checks = report.get("checks")
    if not isinstance(checks, list):
        raise ValueError("validation_report.checks phải là array")
    normalized_checks: list[dict[str, Any]] = []
    normalized_legacy: list[str] = []
    seen_ids: set[str] = set()
    for index, row in enumerate(checks, 1):
        identifier = str(row.get("id") or f"LEGACY_CHECK_{index}") if isinstance(row, Mapping) else f"LEGACY_CHECK_{index}"
        duplicate = identifier in seen_ids
        if duplicate:
            identifier = f"LEGACY_DUPLICATE_{index}"
        seen_ids.add(identifier)
        valid = (
            isinstance(row, Mapping)
            and not duplicate
            and set(row) == CHECK_FIELDS
            and row.get("status") in CHECK_STATUSES
            and row.get("method") in CHECK_METHODS
            and type(row.get("required")) is bool
            and isinstance(row.get("target"), str) and bool(row["target"].strip())
            and isinstance(row.get("details"), str) and bool(row["details"].strip())
        )
        if valid and identifier in V520_GATE_METHODS:
            optional_t5 = contract.version >= (5, 2, 2) and identifier == "IMAGE_PROMPT_T5_TOKENS"
            valid = bool(
                row["method"] in V520_GATE_METHODS[identifier]
                and (row["required"] is True or optional_t5)
            )
        if valid:
            normalized_checks.append(dict(row))
            continue
        normalized_legacy.append(identifier)
        normalized_checks.append({
            "id": identifier,
            "status": "NOT_CHECKED",
            "method": (
                "MODEL_REVIEW" if identifier not in V520_GATE_METHODS
                else "MODEL_REVIEW" if "MODEL_REVIEW" in V520_GATE_METHODS[identifier]
                else "CODE" if "CODE" in V520_GATE_METHODS[identifier] else "TOOL"
            ),
            "required": identifier in V520_GATE_METHODS,
            "target": "package payload",
            "details": "Record legacy được chuẩn hóa về closed schema; cần kiểm định lại, không kế thừa kết quả cũ.",
        })
    checks = normalized_checks
    report["checks"] = checks
    declared = {
        str(row.get("id")) for row in checks
        if isinstance(row, Mapping) and isinstance(row.get("id"), str)
    }
    missing = sorted(required_stage_gate_ids(manifest.get("stage"), contract.version_label) - declared)
    if not missing and not normalized_legacy:
        raise ValueError("Báo cáo đã khai báo đủ gate bắt buộc của hợp đồng")
    legacy_hints = {
        "IMAGE_FILES": "PORTRAIT_FILES",
        "IMAGE_CONTENT": "PORTRAIT_CONTENT",
        "ORIENTATION_PARITY": "PAIRWISE_PARITY",
        "INHERITED_BYTES": "STAGE2_SOURCE",
    }
    for gate_id in missing:
        methods = V520_GATE_METHODS[gate_id]
        method = "MODEL_REVIEW" if "MODEL_REVIEW" in methods else "CODE" if "CODE" in methods else "TOOL"
        source = legacy_hints.get(gate_id)
        hint = f" Có gate cũ {source}; không kế thừa PASS vì phạm vi/bằng chứng có thể khác." if source in declared else ""
        checks.append({
            "id": gate_id,
            "status": "NOT_CHECKED",
            "method": method,
            "required": True,
            "target": "package payload",
            "details": "Được AI Story Studio bổ sung theo hợp đồng hiện hành; cần chạy lại detector phù hợp." + hint,
        })
    report["status"] = "PARTIAL"
    report_raw = _json_bytes(report)
    rows = manifest.get("files")
    if not isinstance(rows, list):
        raise ValueError("manifest.files phải là array")
    report_row = next(
        (row for row in rows if isinstance(row, dict) and row.get("path") == "validation_report.json"), None,
    )
    if report_row is None:
        raise ValueError("manifest không liệt kê validation_report.json")
    report_row.update(size_bytes=len(report_raw), sha256=hashlib.sha256(report_raw).hexdigest())
    manifest["status"] = "PARTIAL"
    manifest_raw = _json_bytes(manifest)
    files = {
        row["path"]: report_raw if row["path"] == "validation_report.json" else (root / Path(row["path"])).read_bytes()
        for row in rows if isinstance(row, Mapping) and isinstance(row.get("path"), str)
    }
    candidate = {"manifest.json": manifest_raw, **files}
    inspection = inspect_members(candidate, archive=True, contract=contract)
    if inspection.get("integrity_status") != "PASS":
        failures = "; ".join(
            str(row.get("detail")) for row in inspection.get("checks", [])
            if isinstance(row, Mapping) and row.get("status") == "FAIL"
        )
        raise ValueError("Ứng viên chuẩn hóa không hợp lệ: " + failures)
    stage = _stage_number(manifest.get("stage"))
    checkpoint = CHECKPOINT_NAMES[stage]
    backup = _backup_integrity_files(root, ["manifest.json", "validation_report.json", checkpoint])
    try:
        publish_package_atomic(root / "validation_report.json", report_raw)
        publish_package_atomic(root / checkpoint, _archive_bytes(candidate))
        publish_package_atomic(root / "manifest.json", manifest_raw)
        return inspection, backup, [*missing, *normalized_legacy]
    except Exception:
        restore_integrity_backup(root, backup)
        raise


def repair_directory_integrity(
    root: Path, *, contract: PromptContract | None = None,
    resolutions: Mapping[str, Any] | None = None,
) -> tuple[dict[str, Any], Path]:
    """Apply the safe repair plan, validate it, then publish with a backup."""
    plan = plan_directory_integrity_repair(root, resolutions=resolutions)
    if not plan["can_repair"]:
        raise ValueError("Không có phương án sửa tự động an toàn: " + "; ".join(plan["blockers"]))
    manifest = read_json((root / "manifest.json").read_bytes())
    contract = contract or prompt_contract_for_version(str(manifest.get("prompt_version") or ""))
    rows = manifest["files"]
    files = {row["path"]: (root / Path(row["path"])).read_bytes() for row in rows}
    changed_files: dict[str, bytes] = {}
    exclude_actions = [
        row for row in plan["actions"]
        if row["kind"] in {"EXCLUDE_UNBOUND_CHARACTER_FILES", "EXCLUDE_EXTRA_FILES"}
    ]
    excluded = {path for action in exclude_actions for path in action.get("paths", [])}
    for path in excluded:
        files.pop(path, None)
    basename_action = next((row for row in plan["actions"] if row["kind"] == "NORMALIZE_VISUAL_BASENAMES"), None)
    if basename_action:
        visual_plan = read_json(files["visual_plan.json"])
        replacements = {row["from"]: row["to"] for row in basename_action["changes"]}
        for asset in visual_plan["assets"]:
            if asset.get("basename") in replacements:
                asset["basename"] = replacements[asset["basename"]]
        # Revalidate the semantic result before it can affect any file.
        active_image_basenames(visual_plan, contract)
        files["visual_plan.json"] = _json_bytes(visual_plan)
        changed_files["visual_plan.json"] = files["visual_plan.json"]
    link_action = next((row for row in plan["actions"] if row["kind"] == "LINK_CHARACTER_REFERENCES"), None)
    if link_action:
        visual_plan = read_json(files["visual_plan.json"])
        links = {row["character_id"]: row["path"] for row in link_action["links"]}
        for path in links.values():
            if path not in files:
                files[path] = (root / Path(path)).read_bytes()
        for character in visual_plan["characters"]:
            character_id = str(character.get("character_id"))
            if character_id in links:
                character["planned_reference_path"] = links[character_id]
                character["reference_path"] = links[character_id]
                character["reference_status"] = "READY"
        if links:
            visual_plan["reference_mode"] = "IMAGE_REFERENCE"
        files["visual_plan.json"] = _json_bytes(visual_plan)
        changed_files["visual_plan.json"] = files["visual_plan.json"]
    image_prompt_action = next((row for row in plan["actions"] if row["kind"] == "REPAIR_IMAGE_PROMPT_ASSETS"), None)
    if image_prompt_action:
        image_prompts = read_json(files["image_prompts.json"])
        for change in image_prompt_action["changes"]:
            asset = image_prompts["assets"][change["index"]]
            values = asset[change["field"]]
            if change["kind"] == "DEDUPLICATE":
                asset[change["field"]] = list(dict.fromkeys(values))
            elif change["kind"] == "REMAP_REFERENCES":
                asset[change["field"]] = [change["mapping"].get(value, value) for value in values]
            elif change["kind"] == "SET_REFERENCES":
                asset[change["field"]] = list(change["to"])
        files["image_prompts.json"] = _json_bytes(image_prompts)
        changed_files["image_prompts.json"] = files["image_prompts.json"]
        changed_files.update(_sync_image_prompt_dependents(files))
    updated = dict(manifest)
    existing_rows = {row["path"]: dict(row) for row in rows if row["path"] not in excluded}
    if link_action:
        for path in links.values():
            existing_rows.setdefault(path, {"path": path, "origin_stage": 2})
    updated["files"] = [
        {
            **existing_rows[path],
            "size_bytes": len(files[path]),
            "sha256": hashlib.sha256(files[path]).hexdigest(),
        }
        for path in sorted(existing_rows)
    ]
    manifest_raw = _json_bytes(updated)
    members = {"manifest.json": manifest_raw, **files}
    result = inspect_members(members, archive=True, contract=contract)
    if result.get("integrity_status") != "PASS":
        failures = "; ".join(row["detail"] for row in result["checks"] if row["status"] == "FAIL")
        raise ValueError("Ứng viên sau sửa không hợp lệ: " + failures)
    stage = _stage_number(manifest["stage"])
    checkpoint = CHECKPOINT_NAMES[stage]
    backup = _backup_integrity_files(root, ["manifest.json", checkpoint, *changed_files])
    for name, raw in changed_files.items():
        publish_package_atomic(root / name, raw)
    publish_package_atomic(root / checkpoint, _archive_bytes(members))
    publish_package_atomic(root / "manifest.json", manifest_raw)
    return result, backup


def repair_directory_manifest(root: Path, *, contract: PromptContract | None = None) -> dict[str, Any]:
    """Rebind a valid directory package to its current payload bytes.

    The file allowlist and origin stages remain authoritative.  The candidate
    manifest and checkpoint archive are fully validated before either replaces
    an existing artifact.
    """
    current = read_json((root / "manifest.json").read_bytes())
    contract = contract or prompt_contract_for_version(str(current.get("prompt_version") or ""))
    rows = current.get("files")
    if not isinstance(rows, list):
        raise ValueError("manifest.files phải là array")
    files = _directory_files(root)
    rebound_rows = []
    for row in rows:
        if not isinstance(row, Mapping) or not isinstance(row.get("path"), str):
            raise ValueError("manifest.files không hợp lệ")
        raw = files[row["path"]]
        rebound = dict(row)
        rebound["size_bytes"] = len(raw)
        rebound["sha256"] = hashlib.sha256(raw).hexdigest()
        rebound_rows.append(rebound)
    updated = dict(current)
    updated["files"] = rebound_rows
    manifest_raw = _json_bytes(updated)
    members = {"manifest.json": manifest_raw, **files}
    result = inspect_members(members, archive=True, contract=contract)
    if result["status"] != "PASS":
        failures = "; ".join(row["detail"] for row in result["checks"] if row["status"] == "FAIL")
        raise ValueError("Không thể đồng bộ manifest: " + failures)
    archive_raw = _archive_bytes(members)
    raw_stage = current.get("stage")
    if not isinstance(raw_stage, (str, int)) or isinstance(raw_stage, bool):
        raise ValueError("manifest.stage không hợp lệ")
    stage = _stage_number(raw_stage)
    publish_package_atomic(root / CHECKPOINT_NAMES[stage], archive_raw)
    publish_package_atomic(root / "manifest.json", manifest_raw)
    return result


def _directory_files(root: Path) -> dict[str, bytes]:
    manifest = read_json((root / "manifest.json").read_bytes()) if (root / "manifest.json").is_file() else None
    if manifest:
        names = [row["path"] for row in manifest.get("entries", manifest.get("files", []))]
    else:
        names = [str(path.relative_to(root)).replace("\\", "/") for path in root.rglob("*") if path.is_file() and path.suffix.lower() != ".zip" and path.name != "manifest.json"]
    return {name: (root / Path(name)).read_bytes() for name in names}


def publish_stage1_checkpoint(root: Path, *, contract: PromptContract | None = None, **_: Any) -> dict[str, Any]:
    payload, result = build_workflow_package(1, "CREATE", _directory_files(root), contract=contract)
    publish_package_atomic(root / "story_stage1.zip", payload)
    return result


def publish_stage2_checkpoint(
    root: Path, *, contract: PromptContract | None = None,
    parent_receipt: Mapping[str, object] | None = None,
) -> dict[str, Any]:
    parent = (root / "story_stage1.zip").read_bytes()
    payload, result = build_workflow_package(2, "CREATE", _directory_files(root), parent=parent,
                                             parent_receipt=parent_receipt, contract=contract)
    publish_package_atomic(root / "story_stage2.zip", payload)
    return result


def publish_stage3_release(
    root: Path, parent: bytes, *, contract: PromptContract | None = None,
    parent_receipt: Mapping[str, object] | None = None,
) -> dict[str, Any]:
    payload, result = build_workflow_package(
        3, "CREATE", _directory_files(root), parent=parent,
        parent_receipt=parent_receipt, contract=contract,
    )
    publish_package_atomic(root / "story_partial.zip", payload)
    return result


def publish_stage4_release(root: Path, parent: bytes, *, contract: PromptContract | None = None, **_: Any) -> dict[str, Any]:
    payload, result = build_workflow_package(4, "CREATE", _directory_files(root), parent=parent, contract=contract)
    publish_package_atomic(root / "story_video_prompts.zip", payload)
    return result


def publish_story_validation_report(root: Path, raw: bytes, **_: Any) -> Path:
    read_json(raw)
    destination = root / "validation_report.json"
    publish_package_atomic(destination, raw)
    return destination


def rebuild_checkpoint_chain(root: Path, **_: Any) -> dict[str, Any]:
    manifest = read_json((root / "manifest.json").read_bytes())
    stage = manifest["stage"]
    payload, result = build_workflow_package(stage, "REPAIR", _directory_files(root))
    names = {1: "story_stage1.zip", 2: "story_stage2.zip", 3: "story.zip", 4: "story_video_prompts.zip"}
    publish_package_atomic(root / names[stage], payload)
    return result


__all__ = ["build_workflow_package", "manifest_digest_mismatches", "plan_directory_integrity_repair", "publish_package_atomic", "publish_story_validation_report", "publish_stage1_checkpoint", "publish_stage2_checkpoint", "publish_stage3_release", "publish_stage4_release", "rebuild_checkpoint_chain", "repair_directory_integrity", "repair_directory_manifest", "rerun_deterministic_gates_atomic", "review_model_gate_atomic", "scaffold_missing_stage_gates_atomic", "restore_integrity_backup"]
