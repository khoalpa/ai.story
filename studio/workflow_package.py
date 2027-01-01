"""Strict reader and inspector for ChatGPT Audio Story packages v4.1.6.

The public data schema is 4.1.3 while the authoring prompt is 4.1.6. There is
deliberately no legacy adapter: a package is either current or rejected.
"""
from __future__ import annotations

import hashlib
import json
import stat
import unicodedata
import zipfile
from io import BytesIO
from pathlib import Path, PurePosixPath
from typing import Any, Mapping, Sequence
from zipfile import BadZipFile

from studio.artifact_validation import strict_json_bytes, validate_series_anchor_bytes
from studio.prompt_contract import (
    PromptContract,
    load_prompt_contract,
    prompt_contract_for_version,
)

WORKFLOW_FILES = {"workflow": "manifest.json", "image_prompts": "image_prompts.json", "visual_bible": "visual_plan.json", "video_prompts": "video_prompts.json"}
STAGES = ("STAGE1", "STAGE2", "STAGE3", "STAGE4")
PURPOSES: tuple[str, ...] = ()
MANIFEST_FIELDS = ("schema_version", "prompt_version", "stage", "status", "parent_package_sha256", "files")
FILE_FIELDS = ("path", "size_bytes", "sha256", "origin_stage")
VALIDATION_FIELDS: tuple[str, ...] = ()
# Delivery packages may contain a single high-resolution video larger than
# 128 MiB. Keep the per-member ceiling below the overall package ceiling so
# archive-bomb protection remains bounded while valid 4K media can be audited.
MAX_MEMBER_BYTES = 256 * 1024 * 1024
MAX_PACKAGE_BYTES = 512 * 1024 * 1024
MAX_JSON_BYTES = 5 * 1024 * 1024
ZONE_BASENAMES = ("cover.png", "greeting.png", "opening.png", "introduction.png", "development.png", "climax.png", "falling.png", "ending.png", "farewell.png", "outro.png")
CHECK_FIELDS = {"id", "status", "method", "required", "target", "details"}
CHECK_STATUSES = {"PASS", "FAIL", "NOT_CHECKED", "NOT_APPLICABLE"}
CHECK_METHODS = {"CODE", "TOOL", "MODEL_REVIEW"}
V520_COMMON_GATES = {"JSON_PARSE", "SCHEMA_LINKS", "FILE_SET", "MANIFEST_MATCH", "CONTENT_SAFETY"}
V520_STAGE_GATES = {
    1: {"STORY_NOVELTY", "STORY_ORDER", "STORY_TIMING", "STORY_COMPLETENESS", "STORY_CRAFT",
        "SERIAL_CONTINUITY", "IMAGE_PROMPT_SCHEMA", "IMAGE_PROMPT_SOURCE_BINDING",
        "IMAGE_PROMPT_CHARACTER_LINKS", "IMAGE_PROMPT_T5_TOKENS",
        "IMAGE_REFERENCE_FILES", "IMAGE_REFERENCE_CONTENT",
        "VIDEO_SPANS", "VIDEO_FEASIBILITY", "VIDEO_TIMING"},
    2: {"INHERITED_BYTES", "VISUAL_PLAN", "IMAGE_FILES", "IMAGE_CONTENT"},
    3: {"INHERITED_BYTES", "VISUAL_PLAN", "IMAGE_FILES", "IMAGE_CONTENT", "ORIENTATION_PARITY"},
}
V520_GATE_METHODS = {
    "JSON_PARSE": {"CODE", "TOOL"}, "SCHEMA_LINKS": {"CODE", "TOOL"},
    "FILE_SET": {"CODE", "TOOL"}, "MANIFEST_MATCH": {"CODE", "TOOL"},
    "CONTENT_SAFETY": {"MODEL_REVIEW"}, "STORY_NOVELTY": {"MODEL_REVIEW"},
    "STORY_ORDER": {"CODE", "TOOL"}, "STORY_TIMING": {"CODE", "TOOL"},
    "STORY_COMPLETENESS": {"MODEL_REVIEW"}, "STORY_CRAFT": {"MODEL_REVIEW"},
    "SERIAL_CONTINUITY": {"CODE", "TOOL", "MODEL_REVIEW"},
    "IMAGE_PROMPT_SCHEMA": {"CODE", "TOOL"}, "IMAGE_PROMPT_SOURCE_BINDING": {"CODE", "TOOL"},
    "IMAGE_PROMPT_CHARACTER_LINKS": {"CODE", "TOOL"},
    "IMAGE_PROMPT_T5_TOKENS": {"TOOL"}, "IMAGE_REFERENCE_FILES": {"CODE", "TOOL"},
    "IMAGE_REFERENCE_CONTENT": {"MODEL_REVIEW"}, "VIDEO_SPANS": {"CODE", "TOOL"},
    "VIDEO_FEASIBILITY": {"MODEL_REVIEW"}, "VIDEO_TIMING": {"CODE", "TOOL"},
    "INHERITED_BYTES": {"CODE", "TOOL"}, "VISUAL_PLAN": {"CODE", "TOOL"},
    "IMAGE_FILES": {"CODE", "TOOL"}, "IMAGE_CONTENT": {"MODEL_REVIEW"},
    "ORIENTATION_PARITY": {"MODEL_REVIEW"},
}


def _required_stage_gates(stage: Any, version: tuple[int, int, int]) -> set[str]:
    """Return the gates required by the selected prompt revision.

    Prompt v5.2.2 revision r3 retired the T5-512 token gate while retaining
    the legacy check identifier for readers that still emit it.
    """
    required = V520_COMMON_GATES | V520_STAGE_GATES.get(stage, set())
    if version >= (5, 2, 2):
        required = required - {"IMAGE_PROMPT_T5_TOKENS"}
    return required


def required_stage_gate_ids(stage: Any, prompt_version: str) -> set[str]:
    """Return the public, version-aware gate contract used by Studio diagnostics."""
    # Diagnostics for archived reports need only the gate revision.
    if prompt_version in {"5.2.0", "5.2.1", "5.2.2"}:
        return _required_stage_gates(stage, (5, 2, int(prompt_version[-1])))
    return _required_stage_gates(stage, prompt_contract_for_version(prompt_version).version)


def stage_gate_contract_diagnostics(report: Mapping[str, Any]) -> dict[str, Any]:
    """Compare declared checks with the gate contract without trusting their verdicts."""
    prompt_version = str(report.get("prompt_version") or "")
    required = required_stage_gate_ids(report.get("stage"), prompt_version)
    checks = report.get("checks")
    rows = checks if isinstance(checks, list) else []
    declared = {
        str(row.get("id")) for row in rows
        if isinstance(row, Mapping) and isinstance(row.get("id"), str)
    }
    resolved = {
        str(row.get("id")) for row in rows
        if isinstance(row, Mapping) and row.get("required") is True
        and row.get("status") in {"PASS", "NOT_APPLICABLE"}
    }
    return {
        "required": sorted(required),
        "declared": sorted(declared),
        "missing": sorted(required - declared),
        "unexpected": sorted(declared - required),
        "resolved_required": sorted(required & resolved),
    }


def _v520_not_applicable(identifier: str, members: Mapping[str, bytes]) -> bool:
    """Return whether payload facts make a required v5.2 gate inapplicable."""
    if identifier == "SERIAL_CONTINUITY":
        story = read_json(members.get("story.json", b"{}"))
        return isinstance(story.get("meta"), Mapping) and story["meta"].get("profile") != "SERIAL_DETECTIVE"
    if identifier == "STORY_TIMING":
        story = read_json(members.get("story.json", b"{}"))
        return isinstance(story.get("meta"), Mapping) and story["meta"].get("language") not in {"vi", "en"}
    if identifier in {"IMAGE_REFERENCE_FILES", "IMAGE_REFERENCE_CONTENT"}:
        prompts = read_json(members.get("image_prompts.json", b"{}"))
        locks = prompts.get("character_locks")
        return isinstance(locks, list) and bool(locks) and all(
            isinstance(row, Mapping) and row.get("planned_reference_path") is None for row in locks
        )
    return False


def validate_visual_plan(document: Mapping[str, Any]) -> list[str]:
    """Validate the closed v5.2 visual-plan schema and reference state machine."""
    errors: list[str] = []
    if set(document) != {"schema_version", "image_mode", "reference_mode", "targets", "characters", "assets"}:
        errors.append("visual_plan root không đúng closed schema")
    if document.get("schema_version") != "4.1.3":
        errors.append("visual_plan.schema_version phải là 4.1.3")
    mode = document.get("reference_mode")
    if mode not in {"IMAGE_REFERENCE", "DESCRIPTION_ONLY"}:
        errors.append("visual_plan.reference_mode không hợp lệ")
    targets = document.get("targets")
    target_fields = {"size_policy", "preferred_aspect_ratio", "width", "height"}
    if not isinstance(targets, Mapping) or set(targets) != {"landscape", "portrait"}:
        errors.append("visual_plan.targets không đúng closed schema")
    else:
        for aspect, ratio in (("landscape", "16:9"), ("portrait", "9:16")):
            target = targets.get(aspect)
            if not isinstance(target, Mapping) or set(target) != target_fields:
                errors.append(f"visual_plan.targets.{aspect} không đúng closed schema")
                continue
            policy, width, height = target.get("size_policy"), target.get("width"), target.get("height")
            if target.get("preferred_aspect_ratio") != ratio or policy not in {"EXACT", "MODEL_DEFAULT"}:
                errors.append(f"visual_plan.targets.{aspect} không hợp lệ")
            if policy == "EXACT" and not (type(width) is int and width > 0 and type(height) is int and height > 0):
                errors.append(f"visual_plan.targets.{aspect} EXACT thiếu kích thước")
            if policy == "MODEL_DEFAULT" and (width is not None or height is not None):
                errors.append(f"visual_plan.targets.{aspect} MODEL_DEFAULT phải có width/height null")
    characters = document.get("characters")
    character_fields = {"character_id", "planned_reference_path", "reference_path", "reference_status", "description_lock"}
    if not isinstance(characters, list):
        errors.append("visual_plan.characters phải là array")
    else:
        ids: list[str] = []
        for row in characters:
            if not isinstance(row, Mapping) or set(row) != character_fields:
                errors.append("visual_plan.characters[] không đúng closed schema")
                continue
            identifier, planned, path = row.get("character_id"), row.get("planned_reference_path"), row.get("reference_path")
            if not isinstance(identifier, str) or not identifier or not isinstance(row.get("description_lock"), str) or not row["description_lock"].strip():
                errors.append("visual_plan.characters[] thiếu character_id/description_lock")
                continue
            ids.append(identifier)
            status = row.get("reference_status")
            if mode == "DESCRIPTION_ONLY" and (planned is not None or path is not None or status != "NOT_APPLICABLE"):
                errors.append(f"{identifier}: trạng thái reference không khớp DESCRIPTION_ONLY")
            if mode == "IMAGE_REFERENCE":
                expected = f"characters/{identifier}.png"
                if planned != expected or status not in {"PENDING", "READY", "FAILED"}:
                    errors.append(f"{identifier}: trạng thái reference không khớp IMAGE_REFERENCE")
                elif (status == "READY" and path != planned) or (status != "READY" and path is not None):
                    errors.append(f"{identifier}: reference_path không khớp reference_status")
        if len(ids) != len(set(ids)):
            errors.append("visual_plan.characters có character_id trùng")
    assets = document.get("assets")
    asset_fields = {"basename", "role", "source_script_ids", "character_ids", "brief", "landscape_prompt", "portrait_prompt"}
    if not isinstance(assets, list) or not assets:
        errors.append("visual_plan.assets phải là array không rỗng")
    elif any(not isinstance(row, Mapping) or set(row) != asset_fields for row in assets):
        errors.append("visual_plan.assets[] không đúng closed schema")
    try:
        active_image_basenames(document)
    except ValueError as exc:
        errors.append(str(exc))
    return errors


def read_json(raw: bytes) -> dict[str, Any]:
    if len(raw) > MAX_JSON_BYTES:
        raise ValueError("JSON vượt giới hạn 5 MiB")
    return dict(strict_json_bytes(raw))


def safe_name(name: str) -> bool:
    if not isinstance(name, str) or not name or "\\" in name or ":" in name or "\x00" in name:
        return False
    path = PurePosixPath(name)
    return (not path.is_absolute() and path.as_posix() == name
            and all(part not in {"", ".", ".."} and not part.endswith((".", " ")) for part in path.parts)
            and unicodedata.normalize("NFC", name) == name)


def read_archive(source: Path | bytes) -> dict[str, bytes]:
    size = source.stat().st_size if isinstance(source, Path) else len(source)
    if size > MAX_PACKAGE_BYTES:
        raise ValueError("ZIP vượt giới hạn 512 MiB")
    result: dict[str, bytes] = {}
    folded: set[str] = set()
    try:
        archive = zipfile.ZipFile(source if isinstance(source, Path) else BytesIO(source))
    except BadZipFile as exc:
        raise ValueError("Invalid ZIP archive") from exc
    with archive:
        infos = archive.infolist()
        if len(infos) > 1024 or sum(item.file_size for item in infos) > MAX_PACKAGE_BYTES:
            raise ValueError("ZIP vượt giới hạn số file/dung lượng giải nén")
        for item in infos:
            if item.is_dir():
                continue
            mode = item.external_attr >> 16
            key = unicodedata.normalize("NFC", item.filename).casefold()
            file_type = stat.S_IFMT(mode)
            if (not safe_name(item.filename) or key in folded or stat.S_ISLNK(mode)
                    or file_type not in {0, stat.S_IFREG} or item.file_size > MAX_MEMBER_BYTES):
                raise ValueError(f"Thành viên ZIP không an toàn: {item.filename}")
            folded.add(key)
            result[item.filename] = archive.read(item)
        bad = archive.testzip()
        if bad:
            raise ValueError(f"CRC lỗi: {bad}")
    return result


def active_image_basenames(visual_plan: Mapping[str, Any], contract: PromptContract | None = None) -> tuple[str, ...]:
    mode, assets = visual_plan.get("image_mode"), visual_plan.get("assets")
    if mode not in {"ZONE", "SCENE"} or not isinstance(assets, list) or not assets:
        raise ValueError("visual_plan.image_mode/assets không hợp lệ")
    names: list[str] = []
    for row in assets:
        name = row.get("basename") if isinstance(row, Mapping) else None
        if not isinstance(name, str) or not safe_name(name) or "/" in name or not name.endswith(".png"):
            raise ValueError("visual_plan.assets[].basename không hợp lệ")
        names.append(name)
    if len(names) != len(set(name.casefold() for name in names)):
        raise ValueError("visual_plan có basename trùng")
    if mode == "ZONE" and tuple(names) != ZONE_BASENAMES:
        raise ValueError("Bộ basename ZONE không đúng v4.1.6")
    if mode == "SCENE":
        middle = names[2:-2]
        if names[:2] != ["cover.png", "greeting.png"] or names[-2:] != ["farewell.png", "outro.png"]:
            raise ValueError("Bộ basename SCENE thiếu đầu/cuối chuẩn")
        if middle != [f"scene_{index:04d}.png" for index in range(1, len(middle) + 1)]:
            raise ValueError("Tên ảnh SCENE không liên tục")
    return tuple(names)


def _stage_label(stage: Any, contract: PromptContract) -> str | None:
    label = f"STAGE{stage}" if type(stage) is int else None
    return label if label in contract.workflow_package_stages else None


def _expected_payload(members: Mapping[str, bytes], stage: int, contract: PromptContract | None = None) -> set[str]:
    contract = contract or load_prompt_contract()
    expected = {"story.json", "validation_report.json"}
    story = read_json(members.get("story.json", b"{}"))
    if isinstance(story.get("meta"), Mapping) and story["meta"].get("profile") == "SERIAL_DETECTIVE":
        expected.add("series_anchor.json")
    is_v5 = contract.version >= (5, 0, 0)
    if is_v5:
        expected.update({"image_prompts.json", "video_prompts.json"})
        if contract.version >= (5, 2, 0):
            image_prompts = read_json(members.get("image_prompts.json", b"{}"))
            for row in image_prompts.get("character_locks", []):
                if isinstance(row, Mapping) and isinstance(row.get("planned_reference_path"), str):
                    expected.add(row["planned_reference_path"])
    story_only = False
    if not is_v5 and stage == 4 and "video_prompts.json" in members:
        story_only = read_json(members["video_prompts.json"]).get("source_mode") == "STORY_ONLY"
    if stage >= 2 and not story_only:
        expected.update({"visual_plan.json", "visual_bible.txt"})
        plan = read_json(members.get("visual_plan.json", b"{}"))
        for name in active_image_basenames(plan):
            expected.add(f"landscape/{name}")
            if stage >= 3:
                expected.add(f"portrait/{name}")
        for row in plan.get("characters", []):
            if isinstance(row, Mapping) and isinstance(row.get("reference_path"), str):
                expected.add(row["reference_path"])
    if not is_v5 and stage == 4:
        expected.add("video_prompts.json")
    return expected


def package_digest(rows: Sequence[Mapping[str, Any]]) -> str:
    canonical = json.dumps(rows, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _stage_gate_assessment(members: Mapping[str, bytes], contract: PromptContract) -> tuple[str, str]:
    """Resolve required report gates, replacing the legacy external anchor check locally."""
    try:
        report = read_json(members["validation_report.json"])
    except (KeyError, ValueError):
        return "FAIL", "Không đọc được validation_report.json để tổng hợp gate."
    checks = report.get("checks")
    if not isinstance(checks, list):
        return "FAIL", "validation_report.checks phải là array."
    unresolved: list[str] = []
    failed: list[str] = []
    seen: set[str] = set()
    resolved_anchor = False
    if "series_anchor.json" in members:
        anchor_result = validate_series_anchor_bytes(members["series_anchor.json"], contract)
        resolved_anchor = anchor_result.status == "PASS"
        if not resolved_anchor:
            failed.extend(f"ANCHOR_NESTED_SCHEMA: {message}" for message in anchor_result.errors)
    for row in checks:
        if not isinstance(row, Mapping):
            failed.append("CHECK_SCHEMA: record không phải object")
            continue
        identifier = str(row.get("id") or "UNKNOWN_GATE")
        if (set(row) != CHECK_FIELDS or identifier in seen
                or row.get("status") not in CHECK_STATUSES or row.get("method") not in CHECK_METHODS
                or type(row.get("required")) is not bool
                or not isinstance(row.get("target"), str) or not row["target"].strip()
                or not isinstance(row.get("details"), str) or not row["details"].strip()):
            failed.append(f"CHECK_SCHEMA: {identifier}")
            continue
        if contract.version >= (5, 2, 0) and identifier in V520_GATE_METHODS:
            optional_t5 = (
                contract.version >= (5, 2, 2)
                and identifier == "IMAGE_PROMPT_T5_TOKENS"
            )
            if ((row.get("required") is not True and not optional_t5)
                    or row.get("method") not in V520_GATE_METHODS[identifier]):
                failed.append(f"CHECK_POLICY: {identifier}")
                continue
        seen.add(identifier)
        if row.get("required") is not True:
            continue
        status = str(row.get("status") or "NOT_CHECKED")
        if identifier == "ANCHOR_EXTERNAL_NESTED_SCHEMA" and resolved_anchor:
            continue
        if status == "FAIL":
            failed.append(identifier)
        elif status == "NOT_APPLICABLE" and contract.version >= (5, 2, 0) and not _v520_not_applicable(identifier, members):
            failed.append(f"NOT_APPLICABLE: {identifier}")
        elif status not in {"PASS", "NOT_APPLICABLE"}:
            unresolved.append(identifier)
    if contract.version >= (5, 2, 0):
        manifest = read_json(members.get("manifest.json", b"{}"))
        stage = manifest.get("stage")
        required = _required_stage_gates(stage, contract.version)
        missing = sorted(required - seen)
        if missing:
            unresolved.extend(f"MISSING:{identifier}" for identifier in missing)
    if failed:
        visible = failed[:8]
        suffix = f"; và {len(failed) - len(visible)} lỗi khác" if len(failed) > len(visible) else ""
        return "FAIL", "Gate bắt buộc không đạt: " + "; ".join(visible) + suffix
    if unresolved:
        return "NOT_VERIFIED", "Gate bắt buộc chưa có bằng chứng: " + ", ".join(unresolved)
    return "PASS", "Mọi gate bắt buộc đã đạt bằng chứng deterministic hoặc report hợp lệ."


def aggregate_package_status(integrity_status: str, gate_status: str, completion_status: str) -> tuple[str, str]:
    """Return user-facing aggregate and publish status without conflating its three inputs."""
    if integrity_status == "FAIL" or gate_status == "FAIL":
        return "FAIL", "FAIL"
    if integrity_status != "PASS" or gate_status != "PASS":
        return "NOT_VERIFIED", "FAIL"
    if completion_status != "COMPLETE":
        return "PARTIAL", "FAIL"
    return "PASS", "PASS"


def inspect_members(members: Mapping[str, bytes], *, archive: bool = False, parent: bytes | Mapping[str, bytes] | None = None,
                    contract: PromptContract | None = None, overridden: bool = False) -> dict[str, Any]:
    checks: list[dict[str, str]] = []
    def check(name: str, ok: bool, good: str, bad: str) -> None:
        checks.append({"check": name, "status": "PASS" if ok else "FAIL", "detector_class": "DETERMINISTIC", "detail": good if ok else bad})
    if "manifest.json" not in members:
        check("manifest_schema", False, "", "Thiếu manifest.json v4.1.6")
        return {"status": "FAIL", "overall_status": "FAIL", "integrity_status": "FAIL",
                "stage_gate_status": "NOT_VERIFIED", "package_completion_status": "UNKNOWN",
                "publish_status": "FAIL", "compatibility": "UNSUPPORTED", "stage": None,
                "checks": checks, "files": [], "manifest": {}, "actual_package_digest_sha256": None}
    try:
        manifest = read_json(members["manifest.json"])
    except ValueError as exc:
        check("manifest_schema", False, "", f"manifest.json không hợp lệ: {exc}")
        return {"status": "FAIL", "overall_status": "FAIL", "integrity_status": "FAIL",
                "stage_gate_status": "NOT_VERIFIED", "package_completion_status": "UNKNOWN",
                "publish_status": "FAIL", "compatibility": "UNSUPPORTED", "stage": None,
                "checks": checks, "files": [], "manifest": {}, "actual_package_digest_sha256": None}
    from studio.unified_package import inspect_unified, lineage_errors

    package, errors = inspect_unified(members, "STORY")
    if not errors and parent is not None:
        if isinstance(parent, bytes) and package.get("stage") in (2, 3):
            errors.extend(lineage_errors(members, "STORY", parent))
        else:
            errors.append("Lineage verification requires a Stage 2/3 child and original parent ZIP bytes")
    for error in errors:
        check("canonical_package", False, "", error)
    if not errors:
        check("canonical_package", True, "Canonical structure and hashes verified", "")
    integrity = "FAIL" if errors else "PASS"
    stage = package.get("stage")
    return {
        "status": "FAIL" if errors else "NOT_VERIFIED",
        "overall_status": "FAIL" if errors else "NOT_VERIFIED",
        "integrity_status": integrity, "stage_gate_status": "NOT_VERIFIED",
        "package_completion_status": package.get("status", "UNKNOWN"),
        "publish_status": "FAIL" if errors else "NOT_VERIFIED",
        "compatibility": "UNSUPPORTED" if errors else "NATIVE_CURRENT",
        "stage": f"STAGE{stage}" if stage else None,
        "checks": checks, "manifest": manifest, "files": manifest.get("entries", []),
        "actual_package_digest_sha256": None,
    }


def inspect_directory(root: Path, *, overridden: bool = False, parent: bytes | Mapping[str, bytes] | None = None,
                      contract: PromptContract | None = None) -> dict[str, Any]:
    try:
        manifest = read_json((root / "manifest.json").read_bytes())
        rows = manifest.get("entries")
        if not isinstance(rows, list):
            raise ValueError("manifest.entries phải là array")
        names = {"manifest.json", *(row["path"] for row in rows if isinstance(row, Mapping) and isinstance(row.get("path"), str))}
        resolved_root = root.resolve()
        if any(not safe_name(name) or not (root / name).resolve().is_relative_to(resolved_root) for name in names):
            raise ValueError("Đường dẫn payload không an toàn")
        members = {name: (root / Path(name)).read_bytes() for name in names}
        return inspect_members(members, parent=parent, contract=contract, overridden=overridden)
    except (OSError, ValueError, KeyError) as exc:
        result = inspect_members({}, contract=contract)
        result["checks"].append({"check": "directory", "status": "FAIL", "detector_class": "DETERMINISTIC", "detail": str(exc)})
        return result


__all__ = ["FILE_FIELDS", "MANIFEST_FIELDS", "PURPOSES", "STAGES", "VALIDATION_FIELDS", "WORKFLOW_FILES", "active_image_basenames", "aggregate_package_status", "inspect_directory", "inspect_members", "load_prompt_contract", "package_digest", "read_archive", "read_json", "required_stage_gate_ids", "safe_name", "stage_gate_contract_diagnostics"]
