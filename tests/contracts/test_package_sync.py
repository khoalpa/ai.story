import json
import os
from pathlib import Path

import pytest

from studio import package_sync as sync


@pytest.fixture(params=["STORY", "SUMMARY"])
def project(tmp_path, monkeypatch, request):
    package = json.dumps({"stage": 1, "package_type": request.param}).encode()
    members = {"package.json": package, "content.json": b'{"text":"new"}',
               "narration.txt": b"new", "manifest.json": b"{}"}
    monkeypatch.setattr(sync, "read_archive", lambda raw: members)
    monkeypatch.setattr(sync, "validate_repack", lambda *args: {"stage": 1, "status": "COMPLETE"})
    for name, raw in members.items():
        (tmp_path / name).write_bytes(raw)
    (tmp_path / "package.zip").write_bytes(b"old archive")
    (tmp_path / "content.json").write_bytes(b'{"text":"old"}')
    (tmp_path / "narration.txt").write_bytes(b"old")
    (tmp_path / "story.wav").write_bytes(b"sound")
    return tmp_path


def test_sync_backup_and_preserve(project):
    plan = sync.preview_sync(project, [b"new archive"])
    with pytest.raises(ValueError):
        sync.install_sync(plan)
    backup = sync.install_sync(plan, confirmed=True)
    assert (backup / "narration.txt").read_bytes() == b"old"
    assert (backup / "package.zip").read_bytes() == b"old archive"
    assert (project / "package.zip").read_bytes() == b"new archive"
    assert (project / "story.wav").read_bytes() == b"sound"
    assert not sync.preview_sync(project).changes


def test_stale_preview(project):
    plan = sync.preview_sync(project)
    (project / "narration.txt").write_bytes(b"other edit")
    with pytest.raises(ValueError, match="vừa thay đổi"):
        sync.install_sync(plan, confirmed=True)
    assert (project / "narration.txt").read_bytes() == b"other edit"


def test_rollback(project, monkeypatch):
    plan = sync.preview_sync(project)
    replace = os.replace

    def fail_second(src, dst):
        if dst.name == "narration.txt":
            raise PermissionError("locked")
        replace(src, dst)

    monkeypatch.setattr(os, "replace", fail_second)
    with pytest.raises(PermissionError):
        sync.install_sync(plan, confirmed=True)
    assert (project / "content.json").read_bytes() == b'{"text":"old"}'
    assert (project / "narration.txt").read_bytes() == b"old"


def test_partial_blocked(project, monkeypatch):
    monkeypatch.setattr(sync, "validate_repack", lambda *args: {"stage": 1, "status": "PARTIAL"})
    with pytest.raises(ValueError, match="COMPLETE"):
        sync.preview_sync(project)


def test_parent_repair(tmp_path, monkeypatch):
    def members(raw):
        stage = int(raw)
        parent = sync._digest(str(stage - 1).encode()) if stage > 1 else None
        meta = {"stage": stage, "package_type": "SUMMARY", "status": "COMPLETE",
                "parent_package_sha256": parent}
        return {"package.json": json.dumps(meta).encode(), "content.json": b"{}"}

    monkeypatch.setattr(sync, "read_archive", members)
    monkeypatch.setattr(sync, "validate_repack", lambda files, *_: json.loads(files["package.json"]))
    for name, raw in members(b"3").items():
        (tmp_path / name).write_bytes(raw)
    (tmp_path / "package.zip").write_bytes(b"3")
    (tmp_path / "stage2.zip").write_bytes(b"old")
    with pytest.raises(ValueError, match="stage2.zip"):
        sync.preview_parent_repair(tmp_path, [b"1"])
    with pytest.raises(ValueError, match="stage1.zip"):
        sync.preview_parent_repair(tmp_path, [b"2"])
    plan = sync.preview_parent_repair(tmp_path, [b"2", b"1"])
    assert plan.changes == ["stage1.zip", "stage2.zip"]
    backup = sync.install_sync(plan)
    assert (backup / "stage2.zip").read_bytes() == b"old"
    assert not sync.preview_parent_repair(tmp_path, []).changes
    (tmp_path / "content.json").write_bytes(b'{"edited":true}')
    with pytest.raises(ValueError, match="package.zip"):
        sync.preview_parent_repair(tmp_path, [])


def test_reconstruct_summary_from_final(tmp_path):
    samples = Path(__file__).resolve().parents[2] / "samples"
    archive = next(samples.glob("*TDK-01*/package.zip"), None)
    if archive is None:
        pytest.skip("Local TDK-01 integration sample unavailable")
    raw = archive.read_bytes()
    (tmp_path / "package.zip").write_bytes(raw)
    files = sync.read_archive(raw)
    for name, data in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    plan = sync.preview_final_repair(tmp_path)
    first, second = (sync.read_archive(plan.target[n]) for n in plan.archives[:2])
    assert "media_review.json" not in first
    assert not any(n.startswith(("landscape/", "portrait/")) for n in first)
    assert any(n.startswith("landscape/") for n in second)
    assert not any(n.startswith("portrait/") for n in second)
    for name in files.keys() - {"package.json", "validation_report.json", "manifest.json"}:
        assert plan.target[name] == files[name]
    backup = sync.install_sync(plan, confirmed=True)
    assert (backup / "package.zip").read_bytes() == raw
    assert not sync.preview_sync(tmp_path).changes
