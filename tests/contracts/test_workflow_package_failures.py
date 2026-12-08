from __future__ import annotations

import hashlib
import io
import json
import stat
import zipfile
from pathlib import Path

import pytest

from studio import workflow_package as packages


def encoded(value):
    return json.dumps(value, ensure_ascii=False).encode("utf-8")


@pytest.fixture
def story_stage1_members() -> dict[str, bytes]:
    samples = Path(__file__).resolve().parents[2] / "samples"
    archive = next(samples.glob("[[]ST01-0102] */stage1.zip"), None)
    if archive is None:
        pytest.skip("Unified Story Stage 1 reference ZIP is absent")
    members = packages.read_archive(archive)
    assert packages.inspect_members(members)["integrity_status"] == "PASS"
    return members


def assert_failed(result, name, detail=None):
    assert result["status"] == "FAIL"
    assert result["publish_status"] == "FAIL"
    assert any(
        check["check"] == name and check["status"] == "FAIL"
        and (detail is None or detail in check["detail"])
        for check in result["checks"]
    ), result["checks"]


@pytest.mark.parametrize(("field", "value"), [
    ("schema_version", "invalid"), ("entries", None), ("entries", [None]), ("entries", []),
])
def test_invalid_manifest_is_reported(story_stage1_members, field, value):
    manifest = json.loads(story_stage1_members["manifest.json"])
    manifest[field] = value
    story_stage1_members["manifest.json"] = encoded(manifest)
    assert_failed(packages.inspect_members(story_stage1_members), "canonical_package", "manifest.json")


@pytest.mark.parametrize("raw", [b'{', b'[]', b'{"entries":[],"entries":[]}', bytes([255])])
def test_invalid_manifest_json_is_reported(raw):
    assert_failed(packages.inspect_members({"manifest.json": raw}), "manifest_schema")


@pytest.mark.parametrize(("mutation", "detail"), [
    ("missing", "Missing content.json"),
    ("tampered", "digest mismatch for content.json"),
    ("unlisted", "Unexpected member unexpected.txt"),
    ("invalid_json", "content.json:"),
])
def test_missing_tampered_and_unlisted_payloads_fail(story_stage1_members, mutation, detail):
    members = story_stage1_members
    if mutation == "missing":
        del members["content.json"]
    elif mutation == "tampered":
        members["content.json"] += b" "
    elif mutation == "unlisted":
        members["unexpected.txt"] = b"not declared"
    else:
        raw = b'{"schema_version":NaN}'
        members["content.json"] = raw
        manifest = json.loads(members["manifest.json"])
        row = next(entry for entry in manifest["entries"] if entry["path"] == "content.json")
        row.update(size=len(raw), sha256=hashlib.sha256(raw).hexdigest())
        members["manifest.json"] = encoded(manifest)
    assert_failed(packages.inspect_members(members), "canonical_package", detail)


@pytest.mark.parametrize("name", ["../outside.json", "/absolute.json", "C:/escape.json", "bad\\path.json"])
def test_directory_does_not_read_unsafe_manifest_paths(tmp_path, monkeypatch, name):
    (tmp_path / "manifest.json").write_bytes(encoded({"entries": [{"path": name}]}))
    contract = packages.load_prompt_contract()
    original = type(tmp_path).read_bytes
    reads = []

    def record(path):
        reads.append(path)
        return original(path)

    monkeypatch.setattr(type(tmp_path), "read_bytes", record)
    result = packages.inspect_directory(tmp_path, contract=contract)
    assert result["status"] == "FAIL"
    assert reads == [tmp_path / "manifest.json"]
    assert any("không an toàn" in row["detail"] for row in result["checks"])


def test_directory_reports_invalid_entries_array(tmp_path):
    (tmp_path / "manifest.json").write_bytes(encoded({"entries": None}))
    assert packages.inspect_directory(tmp_path)["status"] == "FAIL"


@pytest.mark.parametrize("names", [["../story.json"], ["Story.json", "story.json"], ["path./story.json"]])
def test_archive_rejects_unsafe_or_colliding_members(names):
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w") as archive:
        for name in names:
            archive.writestr(name, b"{}")
    with pytest.raises(ValueError, match="không an toàn"):
        packages.read_archive(raw.getvalue())


def test_archive_rejects_symlinks_and_resource_limit(monkeypatch):
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w") as archive:
        info = zipfile.ZipInfo("story.json")
        info.create_system = 3
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        archive.writestr(info, "outside.json")
    with pytest.raises(ValueError, match="không an toàn"):
        packages.read_archive(raw.getvalue())
    monkeypatch.setattr(packages, "MAX_PACKAGE_BYTES", 1)
    with pytest.raises(ValueError, match="giới hạn"):
        packages.read_archive(raw.getvalue())


def test_archive_limits_allow_one_high_resolution_video_member():
    assert packages.MAX_MEMBER_BYTES == 256 * 1024 * 1024
    assert packages.MAX_MEMBER_BYTES < packages.MAX_PACKAGE_BYTES
