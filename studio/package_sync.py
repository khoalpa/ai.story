"""Preview and transactionally install a verified, complete archive chain."""
import hashlib
import os
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

from studio.artifact_validation import strict_json_bytes
from studio.package_repack import rebuild_from_final, validate_repack
from studio.workflow_package import MAX_PACKAGE_BYTES, read_archive, safe_name


def _path(root, name):
    path = root / name
    if not safe_name(name) or path.resolve() != path or not path.resolve().is_relative_to(root):
        raise ValueError(f"Đường dẫn không an toàn: {name}")
    return path


def _read(root, name):
    path = _path(root, name)
    if not path.exists():
        return None
    if path.stat().st_size > MAX_PACKAGE_BYTES:
        raise ValueError(f"Tệp quá lớn: {name}")
    return path.read_bytes()


def _digest(data):
    return hashlib.sha256(data).hexdigest() if data is not None else None


def archive_names(stage):
    if stage not in (1, 2, 3):
        raise ValueError("Stage không hợp lệ.")
    return [f"stage{i}.zip" for i in range(1, stage)] + ["package.zip"]


@dataclass
class SyncPlan:
    root: Path
    kind: str
    archives: list[str]
    target: dict[str, bytes]
    before: dict[str, str | None]
    changes: list[str]
    conflicts: list[str]
    token: str


def _verify(files, names, kind):
    parent = None
    for stage, name in enumerate(names, 1):
        raw = files[name]
        if not raw:
            raise ValueError(f"Thiếu {name}")
        members = read_archive(raw)
        meta = validate_repack(members, kind, parent)
        if meta["stage"] != stage or meta["status"] != "COMPLETE":
            raise ValueError(f"{name} chưa đạt COMPLETE hoặc sai Stage.")
        parent = raw
    return members


def preview_sync(directory, chain=None):
    root = directory.resolve()
    package = strict_json_bytes(_read(root, "package.json"))
    kind = package["package_type"]
    names = archive_names(package["stage"])
    if chain is None:
        chain = [_read(root, n) for n in names]
    archives = dict(zip(names, chain, strict=True))
    members = _verify(archives, names, kind)
    target = {**members, **archives}
    before, changes, conflicts = {}, [], []
    for name, raw in target.items():
        old = _read(root, name)
        before[name] = _digest(old)
        if old == raw:
            continue
        changes.append(name)
        if old is None or name in names or name == "manifest.json":
            continue
        if name.endswith(".json"):
            try:
                if strict_json_bytes(raw) == strict_json_bytes(old):
                    continue
            except ValueError:
                pass
        conflicts.append(name)
    token = _digest(repr((root, before, [_digest(raw) for raw in chain])).encode())
    return SyncPlan(root, kind, names, target, before, sorted(changes), sorted(conflicts), token)


def preview_final_repair(directory):
    root = directory.resolve()
    raw = _read(root, "package.zip")
    if not raw:
        raise ValueError("Thiếu package.zip.")
    plan = preview_sync(root, rebuild_from_final(raw))
    if plan.before["package.zip"] != _digest(raw):
        raise ValueError("package.zip vừa thay đổi. Hãy kiểm tra lại.")
    for name, data in read_archive(raw).items():
        if plan.before.get(name) != _digest(data):
            raise ValueError(f"{name} khác package.zip. Hãy đối chiếu trước khi sửa.")
    return plan


def preview_parent_repair(directory, uploads):
    """Resolve original ancestors by digest, never rewriting the current payload."""
    root = directory.resolve()
    current = _read(root, "package.zip")
    if not current:
        raise ValueError("Cần package.zip của Stage hiện tại.")
    meta = strict_json_bytes(read_archive(current)["package.json"])
    names = archive_names(meta["stage"])[:-1]
    candidates = {}
    for raw in uploads:
        if len(raw) > MAX_PACKAGE_BYTES:
            raise ValueError("ZIP tải lên quá lớn.")
        candidates[_digest(raw)] = raw
    chain = [current]
    for name in reversed(names):
        expected = meta["parent_package_sha256"]
        raw = _read(root, name)
        if not raw or _digest(raw) != expected:
            raw = candidates.get(expected)
        if not raw:
            raise ValueError(f"Cần {name} gốc có SHA-256 {expected}.")
        chain.insert(0, raw)
        meta = strict_json_bytes(read_archive(raw)["package.json"])
    plan = preview_sync(root, chain)
    if set(plan.changes) - set(names):
        raise ValueError("Dữ liệu dự án khác package.zip. Hãy đối chiếu trước khi sửa ZIP cha.")
    return plan


def _check_copy(root, plan):
    archives = {name: _read(root, name) for name in plan.archives}
    members = _verify(archives, plan.archives, plan.kind)
    if archives | members != plan.target or any(_read(root, n) != b for n, b in members.items()):
        raise ValueError("Dữ liệu trên đĩa khác bản ZIP đã kiểm định.")


def install_sync(plan, *, confirmed=False):
    if plan.conflicts and not confirmed:
        raise ValueError("Cần xác nhận các tệp khác nội dung trước khi ghi.")
    if not plan.changes:
        return None
    root = plan.root
    backup = Path(tempfile.mkdtemp(prefix="backup_sync_", dir=root))
    written = []
    try:
        with tempfile.TemporaryDirectory(prefix=".sync-", dir=root) as folder:
            staged = Path(folder)
            for name, raw in plan.target.items():
                path = _path(staged, name)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(raw)
            _check_copy(staged, plan)
            for name, digest in plan.before.items():
                old = _read(root, name)
                if _digest(old) != digest:
                    raise ValueError(f"{name} vừa thay đổi. Hãy kiểm tra lại.")
                if name in plan.changes and old is not None:
                    saved = backup / name
                    saved.parent.mkdir(parents=True, exist_ok=True)
                    saved.write_bytes(old)
                    if _digest(saved.read_bytes()) != digest:
                        raise OSError(f"Lỗi sao lưu {name}")
            for name in plan.changes:
                if _digest(_read(root, name)) != plan.before[name]:
                    raise ValueError(f"{name} vừa thay đổi. Hãy kiểm tra lại.")
                dest = _path(root, name)
                dest.parent.mkdir(parents=True, exist_ok=True)
                os.replace(staged / name, dest)
                written.append(name)
            _check_copy(root, plan)
    except Exception as error:
        failed = []
        for name in reversed(written):
            try:
                dest = _path(root, name)
                if _read(root, name) != plan.target[name]:
                    raise ValueError("Có thay đổi bên ngoài")
                if plan.before[name] is None:
                    dest.unlink()
                else:
                    with tempfile.NamedTemporaryFile(dir=backup, delete=False) as tmp:
                        tmp.write((backup / name).read_bytes())
                    os.replace(tmp.name, dest)
            except (OSError, ValueError):
                failed.append(name)
        if failed:
            raise RuntimeError(f"Hoàn tác chưa đủ: {failed}. Bản sao: {backup}") from error
        if not written:
            shutil.rmtree(backup, ignore_errors=True)
        raise
    return backup
