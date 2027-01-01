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
    if allow_warnings and strict_json_bytes(members["package.json"])["status"] != "PARTIAL":
        raise ValueError("Chỉ bản nháp PARTIAL được phép còn cảnh báo.")
    payload = write_unified_archive(members)
    archived = read_archive(payload)
    if not allow_warnings:
        validate_repack(archived, kind, parent)
    return payload


def rebuild_from_final(payload: bytes) -> list[bytes]:
    """Derive local checkpoints from a validated final summary, preserving media bytes."""
    source = read_archive(payload)
    package, errors = inspect_unified(source, "SUMMARY")
    if errors:
        raise ValueError("\n".join(errors))
    final = package["stage"]
    if final not in (2, 3) or package["status"] != "COMPLETE":
        raise ValueError("Cần package.zip SUMMARY COMPLETE ở Stage 2 hoặc 3.")
    origin = hashlib.sha256(payload).hexdigest()
    media_checks = {"ASSET_FILE", "IMAGE_SEMANTIC", "IMAGE_PROVENANCE", "RIGHTS_LICENSE"}
    chain = []
    parent: bytes | None = None
    for stage in range(1, final + 1):
        files = dict(source)
        if stage < final:
            for name in source:
                if name.startswith("portrait/") or (stage == 1 and name.startswith("landscape/")):
                    del files[name]
            if stage == 1:
                del files["media_review.json"]
                files.pop("attribution.txt", None)
            else:
                review = dict(strict_json_bytes(source["media_review.json"]))
                review["assets"] = [
                    dict(row, parity_status="NOT_APPLICABLE") for row in review["assets"]
                    if row["output_path"] in files
                ]
                files["media_review.json"] = _encode(review)
        digest = hashlib.sha256(parent).hexdigest() if parent else None
        files["package.json"] = _encode(dict(package, stage=stage, parent_package_sha256=digest))
        report = dict(strict_json_bytes(source["validation_report.json"]))
        report["stage"] = stage
        report["checks"] = [
            check for check in report["checks"]
            if not (stage == 1 and check["id"] in media_checks)
            and not (stage < 3 and check["id"] == "IMAGE_PARITY")
        ]
        for check in report["checks"]:
            if check["id"] == "LINEAGE":
                check["details"] = (
                    f"Local reconstruction from package.zip SHA-256 {origin}. "
                    f"Parent SHA-256 {digest or 'none'}. Reviews inherited from Stage {final}."
                )
        files["validation_report.json"] = _encode(report)
        members, _ = prepare_repack(files)
        parent = create_repacked_zip(members, "SUMMARY", parent)
        chain.append(parent)
    return chain


def unpack_repacked_project(payload: bytes, directory: Path, parents=()) -> Path:
    members = read_archive(payload)
    target = Path(tempfile.mkdtemp(prefix=f"{directory.name}-repacked-", dir=directory.parent))
    try:
        for stage, archive in enumerate((*parents, payload), 1):
            name = "package.zip" if stage > len(parents) else f"stage{stage}.zip"
            if archive is None:
                continue
            with (target / name).open("xb") as output:
                output.write(archive)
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

def _encode(doc):
    return json.dumps(doc, ensure_ascii=False, indent=2).encode("utf-8")


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def synchronize_text(base, source, kind):
    """Only transfer wording edits. Never infer new claims or scene boundaries."""
    key = "sections" if kind == "SUMMARY" else "script"
    old = strict_json_bytes(base["content.json"])
    new = strict_json_bytes(source["content.json"])
    before = base["narration.txt"].decode()
    after = source["narration.txt"].decode()
    rows = old[key]
    if not rows or len(rows) != len(new[key]):
        raise ValueError("Cần lập lại cảnh khi đổi cấu trúc nội dung.")
    starts = []
    cursor = 0
    for row in rows:
        pos = before.find(row["text"], cursor)
        if pos < 0 or before[cursor:pos].strip():
            raise ValueError("Không thể tự đối chiếu lời kể với từng đoạn.")
        starts.append(pos)
        cursor = pos + len(row["text"])
    if before[cursor:].strip():
        raise ValueError("Lời kể có phần dư ngoài nội dung.")
    if new == old and after != before:
        lines = after.splitlines()
        if len(lines) != len(rows):
            raise ValueError("Hãy cập nhật content.json tương ứng với lời kể.")
        for row, line in zip(new[key], lines):
            row["text"] = line
    pieces = []
    offsets = {0: 0}
    cursor = size = 0
    for pos, row, edited in zip(starts, rows, new[key]):
        text = edited["text"]
        if not text.strip():
            raise ValueError("Đoạn lời kể trống.")
        gap = before[cursor:pos]
        pieces.extend([gap, text])
        offsets[pos] = size + len(gap)
        size += len(gap) + len(text)
        cursor = pos + len(row["text"])
        offsets[cursor] = size
        row["text"] = text
    expected = "".join(pieces) + before[cursor:]
    if old != new or after not in (before, expected):
        raise ValueError("Nội dung và lời kể mâu thuẫn hoặc đã đổi thông tin ngoài lời đọc.")
    offsets[len(before)] = len(expected)
    visual = strict_json_bytes(base["visual_plan.json"])
    for scene in visual["scenes"]:
        for field in ("narration_start", "narration_end"):
            pos = scene[field]
            if pos not in offsets:
                raise ValueError(f"Cần kiểm tra thủ công mốc cảnh {scene['scene_id']}.")
            scene[field] = offsets[pos]
        if not expected[scene["narration_start"]:scene["narration_end"]].strip():
            raise ValueError("Cảnh không có lời kể.")
    narration = expected.encode()
    visual["narration_sha256"] = _sha(narration)
    plan = strict_json_bytes(base["render_plan.json"])
    plan["visual_plan_sha256"] = _sha(_encode(visual))
    return {"content.json": _encode(new), "narration.txt": narration,
            "visual_plan.json": _encode(visual), "render_plan.json": _encode(plan)}


def rebuild_chain(source, kind, archives, *, restore=False, confirmed=False):
    """archives is ordered from Stage 1 through the original current ZIP."""
    from datetime import datetime, timezone

    current = strict_json_bytes(source["package.json"])
    if len(archives) != current["stage"]:
        raise ValueError("Thiếu ZIP gốc trong chuỗi Stage.")
    originals = []
    parent = None
    for stage, payload in enumerate(archives, 1):
        files = read_archive(payload)
        meta = validate_repack(files, kind, parent)
        if meta["stage"] != stage or meta["status"] != "COMPLETE":
            raise ValueError(f"Cần ZIP gốc COMPLETE của Stage {stage}.")
        originals.append(files)
        parent = payload
    base = originals[-1]
    if restore:
        return archives
    ignored = {"manifest.json", "validation_report.json", "package.json",
               "content.json", "narration.txt"}
    changed = sorted(k for k in (source.keys() | base.keys()) - ignored
                     if source.get(k) != base.get(k))
    if changed:
        raise ValueError("Cần duyệt lại các tệp đã thay đổi: " + ", ".join(changed))
    if any(current.get(k) != v for k, v in meta.items() if k not in ("status", "limitations")):
        raise ValueError("ZIP gốc không khớp thông tin dự án.")
    report = strict_json_bytes(source["validation_report.json"])
    original_report = strict_json_bytes(base["validation_report.json"])
    limitations = meta.get("limitations", [])
    if (report != dict(original_report, status=current["status"])
            or current.get("limitations", []) not in (
                limitations, [*limitations, "Đã chỉnh sửa từ gói COMPLETE. Cần kiểm định lại."]
            )):
        raise ValueError("Báo cáo hoặc giới hạn đã thay đổi. Cần duyệt lại trước khi đóng gói.")
    if not confirmed:
        raise ValueError("Cần xác nhận nội dung và hình ảnh trước khi sử dụng lại.")
    if all(source[n] == base[n] for n in ("content.json", "narration.txt")):
        if current != meta or source["validation_report.json"] != base["validation_report.json"]:
            raise ValueError("Thông tin kiểm định đã thay đổi. Hãy đối chiếu hoặc khôi phục ZIP gốc.")
        return archives
    updates = synchronize_text(base, source, kind)
    result = []
    parent = None
    now = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    for files in originals:
        package = strict_json_bytes(files["package.json"])
        package.update(created_at=now, parent_package_sha256=_sha(parent) if parent else None)
        report = strict_json_bytes(files["validation_report.json"])
        for check in report["checks"]:
            if check["required"] and check["status"] != "PASS":
                raise ValueError("Chưa đạt kiểm định " + check["id"])
            if check["id"] == "LINEAGE" and parent:
                check["details"] = "SHA-256 parent " + _sha(parent)
            if check["id"] == "CONTENT_QUALITY":
                check["details"] = ("Giữ đánh giá gốc sau xác nhận chỉnh lời không đổi ý. "
                                    "Đã đối chiếu văn bản và mốc cảnh. SHA-256 lời kể "
                                    + _sha(updates["narration.txt"]))
        files.update(updates)
        files["package.json"] = _encode(package)
        files["validation_report.json"] = _encode(report)
        members, _ = prepare_repack(files)
        parent = create_repacked_zip(members, kind, parent)
        result.append(parent)
    return result
