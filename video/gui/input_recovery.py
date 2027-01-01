"""Verified, opt-in recovery of video inputs. Never extract arbitrary ZIP paths."""
import json
import re
import tempfile
from hashlib import sha256
from pathlib import Path

from studio.unified_package import inspect_unified
from studio.workflow_package import read_archive


def _digest(data):
    return sha256(data).hexdigest() if data is not None else None


def _read(root, name):
    path = root / name
    if path.resolve() != path or not path.is_relative_to(root):
        raise ValueError(f"Đường dẫn không an toàn: {name}")
    return path.read_bytes() if path.exists() else None


def _checked(source):
    kind = json.loads(source["package.json"])["package_type"]
    if kind not in ("SUMMARY", "STORY"):
        raise ValueError("Loại gói không được hỗ trợ.")
    package, errors = inspect_unified(source, kind)
    if errors:
        raise ValueError(" · ".join(errors[:3]))
    if package["status"] != "COMPLETE" or package["stage"] not in (2, 3):
        raise ValueError("Cần gói COMPLETE có ảnh cảnh.")
    return source


def _metadata(root, manifest, aspect):
    # Only recover a plan whose original bytes are attested by the local manifest.
    from video.scene_timeline import _build_narration_scene_segments, parse_srt

    source = {"manifest.json": manifest}
    for row in json.loads(manifest)["entries"]:
        name = row["path"]
        if not re.fullmatch(r"(?:landscape/|portrait/)?[\w.-]+", name):
            raise ValueError("Tên tệp manifest không hợp lệ.")
        source[name] = _read(root, name)
        if source[name] is None:
            raise ValueError(f"Thiếu {name}")
    source["package.json"] = _read(root, "package.json")
    digest = _digest(source["narration.txt"])
    raw = source["visual_plan.json"]
    fixed = re.sub(rb'("narration_sha256"\s*:\s*")[^"]*"', lambda m: m[1] + digest.encode() + b'"', raw, count=1)
    if fixed == raw:
        raise ValueError("Không có mã SHA-256 cần sửa.")
    source["visual_plan.json"] = fixed
    _checked(source)
    _build_narration_scene_segments(json.loads(fixed), root / "narration.txt",
                                    parse_srt(root / "story.srt"), root / ("portrait" if aspect == "9x16" else "landscape"))
    return {"visual_plan.json": fixed}


def candidate(root, mode, aspect="16x9"):
    root = root.resolve()
    manifest = _read(root, "manifest.json")
    if mode == "metadata":
        return _metadata(root, manifest, aspect)
    source = _checked(read_archive((root / "package.zip").read_bytes()))
    if not manifest or json.loads(manifest) != json.loads(source["manifest.json"]):
        raise ValueError("Manifest dự án khác gói cuối. Hãy kiểm tra phiên bản trước khi khôi phục.")
    names = {"content.json", "visual_plan.json", "narration.txt", "render_plan.json"}
    names.update(name for name in source if re.fullmatch(
        r"(?:landscape|portrait)/s\d+\.(?:png|jpe?g|webp)", name, re.I))
    return {name: source[name] for name in sorted(names)
            if name in source and _read(root, name) != source[name]}


def preview(root, changes):
    return {name: (_digest(_read(root.resolve(), name)), _digest(data)) for name, data in changes.items()}


def restore(root, mode, expected, aspect="16x9"):
    root = root.resolve()
    changes = candidate(root, mode, aspect)
    if not changes or preview(root, changes) != expected:
        raise ValueError("Dữ liệu đã thay đổi. Hãy kiểm tra lại.")
    backup = Path(tempfile.mkdtemp(prefix=".video-backup-", dir=root))
    applied = []
    with tempfile.TemporaryDirectory(dir=root) as temp:
        try:
            for name, data in changes.items():
                previous = _read(root, name)
                if _digest(previous) != expected[name][0]:
                    raise ValueError(f"Tệp đã thay đổi: {name}")
                if previous is not None:
                    saved = backup / name
                    saved.parent.mkdir(parents=True, exist_ok=True)
                    saved.write_bytes(previous)
                path = root / name
                path.parent.mkdir(exist_ok=True)
                staged = Path(temp) / "pending"
                staged.write_bytes(data)
                staged.replace(path)
                applied.append(name)
        except Exception:
            for name in reversed(applied):
                if expected[name][0] is None:
                    (root / name).unlink()
                else:
                    (root / name).write_bytes((backup / name).read_bytes())
            raise
    return backup
