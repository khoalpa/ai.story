"""Shared package assessment for both Studio summaries."""
import hashlib
import json
from pathlib import Path
from typing import Any, Mapping

from studio.package_quality_report import _items, _object
from studio.project_assets import inspect_project_assets, inspect_report_bindings
from studio.prompt_contract import is_v5_prompt_version
from studio.report_semantics import gate_issues, gate_summary, series_required
from studio.studio_core import normalize_studio_status
from studio.video_prompt_validation import validate_video_prompt_plan
from studio.workflow_package import (
    STAGES,
    inspect_directory,
    inspect_members,
    read_archive,
)

VERIFICATION_SOURCE_KEY = "story_verification_source"
VERIFICATION_ROOT_KEY = "story_verification_root"
VERIFICATION_UPLOAD_BYTES_KEY = "story_verification_upload_bytes"
DIRECTORY_SOURCE = "DIRECTORY"
LOCAL_ZIP_SOURCE = "LOCAL_ZIP"
UPLOADED_ZIP_SOURCE = "UPLOADED_ZIP"
VERIFICATION_SOURCE_LABELS = {
    DIRECTORY_SOURCE: "Thư mục đang mở",
    LOCAL_ZIP_SOURCE: "story.zip trong thư mục",
    UPLOADED_ZIP_SOURCE: "ZIP đã tải lên",
}


def _summary_workflow(root: Path) -> dict[str, Any] | None:
    """Return the workflow view for an extracted canonical Summary package.

    Summary packages deliberately use ``summary_manifest.json`` and
    ``summary_stage.json``.  Treating their Story projection as a standalone
    Story package produces a false "missing manifest.json" failure.
    """
    summary_path = root / "summary.json"
    manifest_path = root / "summary_manifest.json"
    stage_path = root / "summary_stage.json"
    if not summary_path.is_file() or not manifest_path.is_file():
        return None

    checks: list[dict[str, str]] = []
    errors: list[str] = []
    manifest: dict[str, Any] = {}
    stage_document: dict[str, Any] = {}
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if not isinstance(manifest, dict):
            raise ValueError("root phải là object")
    except (OSError, UnicodeError, ValueError, json.JSONDecodeError) as exc:
        errors.append(f"summary_manifest.json không hợp lệ: {exc}")
    try:
        if stage_path.is_file():
            stage_document = json.loads(stage_path.read_text(encoding="utf-8"))
            if not isinstance(stage_document, dict):
                raise ValueError("root phải là object")
        else:
            errors.append("Thiếu summary_stage.json")
    except (OSError, UnicodeError, ValueError, json.JSONDecodeError) as exc:
        errors.append(f"summary_stage.json không hợp lệ: {exc}")

    stage_number = stage_document.get("stage")
    stage = f"STAGE{stage_number}" if type(stage_number) is int and stage_number in {1, 2, 3} else None
    if stage is None:
        errors.append("summary_stage.stage phải là số nguyên 1..3")
    manifest_status = manifest.get("status")
    stage_status = stage_document.get("status")
    if manifest_status not in {"COMPLETE", "PARTIAL", "BLOCKED"}:
        errors.append("summary_manifest.status không hợp lệ")
    if stage_status != manifest_status:
        errors.append("summary_stage.status không khớp summary_manifest.status")

    rows = manifest.get("files")
    declared: set[str] = set()
    if not isinstance(rows, list):
        errors.append("summary_manifest.files phải là array")
        rows = []
    for index, row in enumerate(rows, 1):
        if not isinstance(row, Mapping):
            errors.append(f"summary_manifest.files[{index}] không hợp lệ")
            continue
        name = row.get("path")
        if not isinstance(name, str) or not name or name in declared:
            errors.append(f"summary_manifest.files[{index}].path không hợp lệ hoặc trùng")
            continue
        declared.add(name)
        candidate = (root / name).resolve()
        try:
            if not candidate.is_relative_to(root.resolve()):
                raise ValueError("đường dẫn ngoài dự án")
            raw = candidate.read_bytes()
        except (OSError, ValueError) as exc:
            errors.append(f"Không đọc được {name}: {exc}")
            continue
        if row.get("size_bytes") != len(raw) or row.get("sha256") != hashlib.sha256(raw).hexdigest():
            errors.append(f"Manifest size/hash không khớp: {name}")

    actual = {
        path.relative_to(root).as_posix()
        for path in root.rglob("*")
        if path.is_file() and path.name != "summary_manifest.json"
    }
    if declared != actual:
        missing = sorted(declared - actual)
        extra = sorted(actual - declared)
        detail = []
        if missing:
            detail.append("thiếu " + ", ".join(missing[:3]))
        if extra:
            detail.append("ngoài manifest " + ", ".join(extra[:3]))
        errors.append("Manifest file set không khớp payload" + (": " + "; ".join(detail) if detail else ""))

    integrity = "FAIL" if errors else "PASS"
    checks.append({
        "check": "summary_manifest",
        "status": integrity,
        "detector_class": "DETERMINISTIC",
        "detail": "; ".join(errors) if errors else "Summary manifest, file set, size và SHA-256 đồng bộ.",
    })
    overall = "FAIL" if errors or manifest_status == "BLOCKED" else ("PASS" if manifest_status == "COMPLETE" else "PARTIAL")
    stage_gate = "PASS" if not errors and manifest_status == "COMPLETE" else ("FAIL" if errors else "PARTIAL")
    return {
        "stage": stage,
        "status": overall,
        "overall_status": overall,
        "integrity_status": integrity,
        "stage_gate_status": stage_gate,
        "publish_status": "PASS" if overall == "PASS" else overall,
        "package_completion_status": manifest_status,
        "manifest": manifest,
        "files": rows,
        "checks": checks,
        "verification_source": "SUMMARY_DIRECTORY",
        "source_comparison": None,
        "package_kind": "SUMMARY",
    }


def selected_verification_source(root: Path, state: Mapping[str, Any]) -> str:
    if state.get(VERIFICATION_ROOT_KEY) != str(root.resolve()):
        return DIRECTORY_SOURCE
    source = str(state.get(VERIFICATION_SOURCE_KEY) or DIRECTORY_SOURCE)
    return source if source in VERIFICATION_SOURCE_LABELS else DIRECTORY_SOURCE


def verification_source_label(root: Path, state: Mapping[str, Any]) -> str:
    source = selected_verification_source(root, state)
    return VERIFICATION_SOURCE_LABELS[source]


def inspect_selected_workflow(root: Path, state: Mapping[str, Any], *, overridden: bool = False,
                              parent: Mapping[str, bytes] | None = None) -> dict[str, Any]:
    """Inspect the shared verification source and compare ZIP bytes with the content directory."""
    source = selected_verification_source(root, state)
    summary = _summary_workflow(root) if source == DIRECTORY_SOURCE else None
    if summary is not None:
        return summary
    directory_result = inspect_directory(root, overridden=overridden, parent=parent)
    if source == DIRECTORY_SOURCE:
        directory_result["verification_source"] = source
        directory_result["source_comparison"] = None
        return directory_result

    zip_source: Path | bytes
    if source == LOCAL_ZIP_SOURCE:
        zip_source = root / "story.zip"
        if not zip_source.is_file():
            result = dict(directory_result)
            result.update(status="NOT_VERIFIED", overall_status="NOT_VERIFIED",
                          integrity_status="NOT_VERIFIED", stage_gate_status="NOT_VERIFIED",
                          publish_status="NOT_VERIFIED",
                          verification_source=source, source_comparison=None)
            result["checks"] = [*directory_result["checks"], {
                "check": "verification_source", "status": "NOT_VERIFIED", "detector_class": "HOST_UNAVAILABLE",
                "detail": "Không tìm thấy story.zip trong thư mục nội dung.",
            }]
            return result
    else:
        uploaded = state.get(VERIFICATION_UPLOAD_BYTES_KEY)
        if not isinstance(uploaded, bytes) or not uploaded:
            result = dict(directory_result)
            result.update(status="NOT_VERIFIED", overall_status="NOT_VERIFIED",
                          integrity_status="NOT_VERIFIED", stage_gate_status="NOT_VERIFIED",
                          publish_status="NOT_VERIFIED",
                          verification_source=source, source_comparison=None)
            result["checks"] = [*directory_result["checks"], {
                "check": "verification_source", "status": "NOT_VERIFIED", "detector_class": "HOST_UNAVAILABLE",
                "detail": "Chưa có bytes của ZIP đã tải lên.",
            }]
            return result
        zip_source = uploaded

    members = read_archive(zip_source)
    result = inspect_members(members, archive=True, parent=parent)
    left = directory_result.get("actual_package_digest_sha256")
    right = result.get("actual_package_digest_sha256")
    matches = bool(left and right and left == right)
    comparison = {
        "status": "PASS" if matches else "FAIL",
        "directory_digest_sha256": left,
        "zip_digest_sha256": right,
        "detail": "ZIP khớp dữ liệu thư mục." if matches else "ZIP và thư mục là hai phiên bản khác nhau.",
    }
    result["verification_source"] = source
    result["source_comparison"] = comparison
    result["checks"] = [*result["checks"], {
        "check": "source_match", "status": comparison["status"], "detector_class": "DETERMINISTIC",
        "detail": comparison["detail"],
    }]
    if not matches:
        result.update(status="FAIL", overall_status="FAIL", integrity_status="FAIL", publish_status="FAIL")
    return result


def required_report_keys(reports: Mapping[str, Any]) -> set[str]:
    manifest = _object(reports.get("workflow"))
    stage_number = manifest.get("stage")
    stage = f"STAGE{stage_number}" if type(stage_number) is int and stage_number in range(1, 5) else None
    validation = _object(reports.get("validation"))
    required = {"story", "validation"}
    if stage in STAGES:
        anchor_required = any(row.get("path") == "series_anchor.json" for row in _items(manifest.get("files")))
    else:
        anchor_required = series_required(validation)
    if anchor_required:
        required.add("anchor")
    return required


def story_production_status(
    reports: Mapping[str, Any], review: Mapping[str, Any]
) -> dict[str, str]:
    """Project Story review data onto the shared five-part Studio dashboard."""
    issues = review.get("issues")
    content_issues = [
        row for row in (issues if isinstance(issues, list) else [])
        if isinstance(row, Mapping) and row.get("section") in {"Nội dung", "Kiểm định"}
    ]
    content = (
        "PASS"
        if review.get("story_ready") is True
        else "FAIL"
        if content_issues
        else "NOT_VERIFIED"
    )
    has_image_plan = isinstance(reports.get("image_prompts"), Mapping)
    has_video_plan = isinstance(reports.get("video_prompts"), Mapping)
    projection = "PASS" if has_image_plan and has_video_plan else "PARTIAL"
    assets = review.get("assets") if isinstance(review.get("assets"), list) else []
    media = (
        "FAIL"
        if review.get("asset_issues")
        else "PASS"
        if assets
        else "NOT_VERIFIED"
    )
    workflow_value = review.get("workflow")
    workflow = workflow_value if isinstance(workflow_value, Mapping) else {}
    package = normalize_studio_status(workflow.get("overall_status"))
    publish = (
        "PASS"
        if review.get("package_ready") is True
        else normalize_studio_status(workflow.get("publish_status"))
    )
    return {
        "content": content,
        "projection": projection,
        "media": media,
        "package": package,
        "publish": publish,
    }


def review_package(root: Path, reports: Mapping[str, Any], statuses: Mapping[str, str], state: Mapping[str, Any]) -> dict[str, Any]:
    validation = _object(reports.get("validation"))
    overrides = state.get("story_overrides", {}) if state.get("story_override_root") == str(root.resolve()) else {}
    workflow = inspect_selected_workflow(
        root, state,
        overridden=any(key in {"story", "validation", "quality", "anchor"} for key in overrides),
    )
    video_plan_result: dict[str, Any] | None = None
    video_plan_issue: str | None = None
    workflow_prompt = _object(workflow.get("manifest")).get("prompt_version")
    if workflow.get("stage") == "STAGE4" or is_v5_prompt_version(workflow_prompt):
        video_plan_result = validate_video_prompt_plan(_object(reports.get("video_prompts")), root=root)
        errors = list(video_plan_result.get("errors") or [])
        clips = _items(_object(reports.get("video_prompts")).get("clips"))
        span_errors = sum("source_text_digest/offset" in str(error) for error in errors)
        if errors:
            span_detail = f"{span_errors}/{len(clips)} clip có source digest hoặc offset không khớp story.json; " if span_errors else ""
            video_plan_issue = f"video_prompt_plan: {span_detail}{len(errors)} lỗi canonical; export bị khóa."
            workflow["checks"] = [*workflow["checks"], {
                "check": "video_prompt_plan", "status": "FAIL", "detector_class": "DETERMINISTIC",
                "detail": video_plan_issue.removeprefix("video_prompt_plan: "),
            }]
            workflow.update(status="FAIL", overall_status="FAIL", stage_gate_status="FAIL", publish_status="FAIL")
        else:
            workflow["checks"] = [*workflow["checks"], {
                "check": "video_prompt_plan", "status": "PASS", "detector_class": "DETERMINISTIC",
                "detail": f"{len(clips)} clip đạt kiểm tra cấu trúc canonical và source span.",
            }]
    workflow["video_prompt_validation"] = video_plan_result
    bindings = inspect_report_bindings(root, reports, story_bytes=overrides.get("story"))
    assets = inspect_project_assets(root, reports)
    if workflow.get("package_kind") == "SUMMARY":
        declared_files = {
            str(row.get("path"))
            for row in _items(_object(workflow.get("manifest")).get("files"))
            if row.get("path")
        }
        # ``story.json`` is only a production projection for Summary packages.
        # Its visual plan may expose Story-only convenience slots (cover,
        # greeting, farewell, outro); they are not package requirements unless
        # the Summary manifest actually declares them.
        assets = [row for row in assets if str(row.get("name")) in declared_files]
    issues = ([] if str(validation.get("prompt_version")) in {"4.1.6", "4.2.0"} or is_v5_prompt_version(validation.get("prompt_version")) else
              [{"section": "Kiểm định", "text": text} for text in gate_issues(validation)])
    if video_plan_issue:
        issues.append({"section": "Kế hoạch video", "text": video_plan_issue})
    if workflow["stage"] or workflow["status"] == "FAIL":
        issues.extend({"section": "Gói & quy trình", "text": f"{c['check']}: {c['detail']}"}
                      for c in workflow["checks"]
                      if c["status"] not in {"PASS", "WARN"} and c["check"] != "video_prompt_plan")
    for key, label in (("story", "Nội dung"), ("validation", "Kiểm định"), ("quality", "Chất lượng"), ("anchor", "Series")):
        if statuses.get(key, "").startswith("Không hợp lệ"):
            issues.append({"section": label, "text": f"{label}: {statuses[key]}"})
    for row in bindings:
        if "đã cũ" in row["status"]:
            issues.append({"section": "Kiểm định" if row["report"] == "validation" else "Chất lượng", "text": f"{row['report']}: {row['status']}"})
    if validation.get("active_profile") == "SERIAL_DETECTIVE" and not reports.get("anchor"):
        issues.append({"section": "Series", "text": "Hồ sơ SERIAL_DETECTIVE cần series_anchor.json."})
    defects = int(_object(validation.get("summary")).get("material_defect_remaining_count") or 0)
    validation_ready = (validation.get("status") == "COMPLETE" if str(validation.get("prompt_version")) in {"4.1.6", "4.2.0"} or is_v5_prompt_version(validation.get("prompt_version"))
                        else gate_summary(validation)["ready"] and defects == 0)
    story_ready = bool(reports.get("story")) and validation_ready and not any(i["section"] in {"Kiểm định", "Nội dung"} for i in issues)
    asset_issues = [row for row in assets if row["issues"]]
    package_ready = story_ready and not issues and not asset_issues
    locally_verified = (
        workflow.get("overall_status") == "PASS"
        and workflow.get("publish_status") == "PASS"
        and not overrides
    )
    package_ready = bool(package_ready and locally_verified)
    return {"workflow": workflow, "locally_verified": locally_verified, "story_ready": story_ready, "package_ready": package_ready, "issues": issues,
            "assets": assets, "asset_issues": asset_issues, "bindings": bindings}
