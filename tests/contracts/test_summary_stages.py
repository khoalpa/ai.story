from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from studio.summary_cli import stage1_main
from studio.summary_stages import (
    build_summary_stage1,
    build_summary_stage2,
    build_summary_stage3,
)
from studio.unified_package import inspect_unified
from studio.workflow_package import read_archive

SAMPLES = Path(__file__).resolve().parents[2] / "samples"


@pytest.fixture
def reference_folder() -> Path:
    return Path(__file__).resolve().parents[1] / "fixtures" / "summary_v117"


def test_legacy_stage1_still_readable():
    members = read_archive(SAMPLES / "tdk-01" / "stage1.zip")
    package, errors = inspect_unified(members, "SUMMARY")
    assert not errors
    assert package["prompt_version"] == "1.1.6"


def _receipt(parent: Path, stage: int) -> dict:
    raw = parent.read_bytes()
    package = json.loads(read_archive(raw)["package.json"])
    return {
        "zip_sha256": hashlib.sha256(raw).hexdigest(),
        "stage": stage,
        "prompt_version": package["prompt_version"],
        "postzip_status": "PASS",
        "package_type": "SUMMARY",
    }


def test_media_stages_preserve_exact_parent_lineage(tmp_path, reference_folder):
    media = tmp_path / "media"
    media.mkdir()
    stage1 = reference_folder / "stage1.zip"
    stage2 = reference_folder / "stage2.zip"
    if not stage2.is_file():
        stage2 = next((p for p in SAMPLES.glob("[[]TDK-01] */stage2.zip")
                       if p.with_name("stage1.zip").is_file()
                       and p.with_name("stage1.zip").read_bytes() == stage1.read_bytes()), stage2)
    if not stage2.is_file():
        pytest.skip("Local COMPLETE Summary Stage 2 reference ZIP is absent")

    for stage, parent, builder in (
        (2, stage1, build_summary_stage2),
        (3, stage2, build_summary_stage3),
    ):
        receipt = _receipt(parent, stage - 1)
        output = tmp_path / f"stage{stage}.zip"
        metadata = json.loads(read_archive(parent)["package.json"])
        review = {key: metadata[key] for key in ("schema_version", "prompt_version")}
        review["assets"] = []
        with pytest.raises(ValueError, match="receipt mismatch: zip_sha256"):
            builder(parent, output, media, review, parent_receipt=dict(receipt, zip_sha256="0" * 64))
        assert not output.exists()

        builder(parent, output, media, review, parent_receipt=receipt)
        members = read_archive(output)
        package, errors = inspect_unified(members, "SUMMARY")
        assert errors == []
        assert (package["stage"], package["status"]) == (stage, "PARTIAL")
        assert package["parent_package_sha256"] == receipt["zip_sha256"]
        assert members["content.json"] == read_archive(parent)["content.json"]

    with pytest.raises(ValueError, match="Expected COMPLETE Summary Stage 2"):
        build_summary_stage3(tmp_path / "stage2.zip", tmp_path / "invalid.zip", media, review)


def test_stage1_cli_reports_zip_metadata(tmp_path, capsys, reference_folder):
    members = read_archive(reference_folder / "stage1.zip")
    source = tmp_path / "source"
    source.mkdir()
    members.pop("manifest.json")
    for name in ("package.json", "validation_report.json"):
        document = json.loads(members[name])
        document["status"] = "PARTIAL"
        if name == "validation_report.json":
            document["remaining_work"] = ["Independent production review"]
        members[name] = json.dumps(document).encode()
    for name, raw in members.items():
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
    output = tmp_path / "stage1.zip"

    assert stage1_main([str(source), "--output", str(output)]) == 0
    package, errors = inspect_unified(read_archive(output), "SUMMARY")
    assert errors == []
    assert json.loads(capsys.readouterr().out)["status"] == package["status"] == "PARTIAL"

    (source / "content.json").unlink()
    with pytest.raises(ValueError, match=r"content\.json"):
        build_summary_stage1(source, tmp_path / "incomplete.zip")
    assert not (tmp_path / "incomplete.zip").exists()


def test_stage1_cli_rejects_json_file(tmp_path, capsys):
    source = tmp_path / "summary.json"
    source.write_text("{}", encoding="utf-8")
    output = tmp_path / "stage1.zip"
    with pytest.raises(SystemExit) as exc:
        stage1_main([str(source), "--output", str(output)])
    assert exc.value.code == 2
    assert "directory containing canonical Summary Stage 1 artifacts" in capsys.readouterr().err
    assert not output.exists()


def test_stage1_requires_package_metadata(tmp_path):
    source = tmp_path / "artifacts"
    source.mkdir()
    (source / "content.json").write_text("{}", encoding="utf-8")
    output = tmp_path / "stage1.zip"
    with pytest.raises(ValueError, match="Expected Summary Stage 1 package.json"):
        build_summary_stage1(source, output)
    assert not output.exists()


def test_prompt_verifier_requires_explicit_reference(tmp_path, monkeypatch):
    from scripts import verify_prompt_release

    original_glob = Path.glob

    def glob(path, pattern):
        if path.name == "samples":
            pytest.fail("Unexpected sample discovery")
        return original_glob(path, pattern)

    monkeypatch.setattr(Path, "glob", glob)
    report = verify_prompt_release.verify()
    assert report["status"] == "PASS"
    assert report["reference_sample"]["status"] == "NOT_EXECUTED"

    sample = tmp_path / "stage1.zip"
    sample.write_bytes(b"invalid zip")
    report = verify_prompt_release.verify(sample, "0" * 64)
    assert report["status"] == "FAIL"
    assert report["errors"] == ["Summary reference SHA-256 mismatch"]
