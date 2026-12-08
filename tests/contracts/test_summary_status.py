from __future__ import annotations

import hashlib
import json
import wave
from pathlib import Path

from PIL import Image

from studio.summary_status import (
    summary_asset_inventory,
    summary_delivery_audit_status,
    summary_delivery_inventory,
    summary_production_status,
)
from studio.summary_workflow import rebuild_summary_manifest


def _write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value), encoding="utf-8")


def _package(root: Path, *, review_status: str = "PASS") -> None:
    for name in (
        "summary.json",
        "summary_visual_plan.json",
        "summary_image_prompts.json",
        "story.json",
        "visual_plan.json",
        "video_prompts.json",
    ):
        _write_json(root / name, {})
    _write_json(root / "summary_validation_report.json", {
        "status": "COMPLETE",
        "checks": [{"id": "SCHEMA", "status": "PASS"}],
        "remaining_work": [],
    })
    _write_json(root / "summary_stage.json", {
        "stage": 3, "status": "COMPLETE", "prompt_version": "1.5.2",
        "parent_package_sha256": None,
    })
    _write_json(root / "summary_render_plan.json", {"assets": [{
        "asset_id": "scene_0001_landscape",
        "scene_id": "scene_0001",
        "orientation": "landscape",
        "required": True,
        "output_path": "landscape/scene_0001.png",
    }]})
    _write_json(root / "summary_media_review.json", {"assets": [{
        "asset_id": "scene_0001_landscape",
        "status": review_status,
        "checks": {"visual_fact": review_status},
    }]})
    media = root / "landscape" / "scene_0001.png"
    media.parent.mkdir()
    Image.new("RGB", (16, 9)).save(media)
    _write_json(root / "summary_manifest.json", {
        "status": "COMPLETE", "files": [], "prompt_version": "1.5.2",
        "parent_package_sha256": None,
    })
    (root / "summary_manifest.json").write_bytes(rebuild_summary_manifest(root, status="COMPLETE"))


def test_summary_status_separates_readiness_dimensions(tmp_path: Path) -> None:
    _package(tmp_path)

    status = summary_production_status(tmp_path)

    assert status["content"] == "PASS"
    assert status["projection"] == "PASS"
    assert status["media"] == "PASS"
    assert status["package"] == "PASS"
    assert status["publish"] == "PASS"


def test_summary_asset_inventory_keeps_semantic_review_separate(tmp_path: Path) -> None:
    _package(tmp_path, review_status="FAIL")

    rows = summary_asset_inventory(tmp_path)
    status = summary_production_status(tmp_path)

    assert rows[0]["width"] == 16
    assert rows[0]["height"] == 9
    assert rows[0]["issues"] == []
    assert rows[0]["review_status"] == "FAIL"
    assert rows[0]["status"] == "FAIL"
    assert status["media"] == "PARTIAL"
    assert status["publish"] == "PARTIAL"


def test_missing_projection_is_reported_without_hiding_valid_content(tmp_path: Path) -> None:
    _package(tmp_path)
    (tmp_path / "video_prompts.json").unlink()

    status = summary_production_status(tmp_path)

    assert status["content"] == "PASS"
    assert status["projection"] == "PARTIAL"
    assert "video_prompts.json" in status["blockers"]["projection"]
    assert status["package"] == "FAIL"
    assert status["publish"] == "PARTIAL"


def test_summary_delivery_inventory_inspects_wav_and_subtitle(tmp_path: Path) -> None:
    with wave.open(str(tmp_path / "summary.wav"), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(8_000)
        audio.writeframes(b"\0\0" * 8_000)
    (tmp_path / "summary.srt").write_text(
        "1\n00:00:00,000 --> 00:00:01,000\nXin chào\n",
        encoding="utf-8",
    )

    rows = summary_delivery_inventory(tmp_path)

    audio = next(row for row in rows if row["kind"] == "AUDIO")
    subtitle = next(row for row in rows if row["kind"] == "SUBTITLE")
    assert audio["duration_seconds"] == 1.0
    assert audio["status"] == "NOT_VERIFIED"
    assert subtitle["cue_count"] == 1
    assert subtitle["issues"] == []


def test_summary_delivery_inventory_rejects_empty_subtitle(tmp_path: Path) -> None:
    (tmp_path / "empty.vtt").write_text("WEBVTT\n", encoding="utf-8")

    rows = summary_delivery_inventory(tmp_path)

    assert rows[0]["status"] == "FAIL"
    assert rows[0]["issues"] == ["NO_CUES"]


def test_delivery_audit_verifies_exact_manifest_and_media_binding(tmp_path: Path) -> None:
    _package(tmp_path)
    with wave.open(str(tmp_path / "summary.wav"), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(8_000)
        audio.writeframes(b"\0\0" * 8_000)
    (tmp_path / "summary_manifest.json").write_bytes(
        rebuild_summary_manifest(tmp_path, status="COMPLETE")
    )
    manifest_digest = hashlib.sha256(
        (tmp_path / "summary_manifest.json").read_bytes()
    ).hexdigest()
    media_digest = hashlib.sha256((tmp_path / "summary.wav").read_bytes()).hexdigest()
    _write_json(tmp_path / "summary_delivery_audit.json", {
        "schema_version": "1.0.0",
        "status": "COMPLETE",
        "package": {
            "directory": tmp_path.name,
            "summary_manifest_sha256": manifest_digest,
        },
        "verification": {
            "directory_audit": "PASS",
            "zip_audit": "PASS",
            "extracted_audit": "PASS",
            "manifest_issues": 0,
        },
        "media": [{"path": "summary.wav", "sha256": media_digest, "status": "PASS"}],
    })

    audit = summary_delivery_audit_status(tmp_path)
    row = next(item for item in summary_delivery_inventory(tmp_path) if item["path"] == "summary.wav")

    assert audit["status"] == "PASS"
    assert row["manifest_match"] is True
    assert row["status"] == "PASS"


def test_delivery_audit_fails_after_manifest_changes(tmp_path: Path) -> None:
    _package(tmp_path)
    _write_json(tmp_path / "summary_delivery_audit.json", {
        "status": "COMPLETE",
        "package": {
            "directory": tmp_path.name,
            "summary_manifest_sha256": "0" * 64,
        },
        "verification": {
            "directory_audit": "PASS",
            "zip_audit": "PASS",
            "extracted_audit": "PASS",
            "manifest_issues": 0,
        },
    })

    audit = summary_delivery_audit_status(tmp_path)

    assert audit["status"] == "FAIL"
    assert any("không bind exact" in issue for issue in audit["issues"])


def test_package_audit_without_per_media_rows_does_not_verify_media(tmp_path: Path) -> None:
    _package(tmp_path)
    with wave.open(str(tmp_path / "summary.wav"), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(8_000)
        audio.writeframes(b"\0\0" * 8_000)
    (tmp_path / "summary_manifest.json").write_bytes(
        rebuild_summary_manifest(tmp_path, status="COMPLETE")
    )
    digest = hashlib.sha256((tmp_path / "summary_manifest.json").read_bytes()).hexdigest()
    _write_json(tmp_path / "summary_delivery_audit.json", {
        "status": "COMPLETE",
        "package": {"directory": tmp_path.name, "summary_manifest_sha256": digest},
        "verification": {
            "directory_audit": "PASS", "zip_audit": "PASS",
            "extracted_audit": "PASS", "manifest_issues": 0,
        },
    })

    row = next(item for item in summary_delivery_inventory(tmp_path) if item["path"] == "summary.wav")

    assert summary_delivery_audit_status(tmp_path)["status"] == "PASS"
    assert row["delivery_audit"] == "NOT_VERIFIED"
    assert row["status"] == "NOT_VERIFIED"


def test_delivery_media_blocks_publish_until_exact_audit_is_available(tmp_path: Path) -> None:
    _package(tmp_path)
    with wave.open(str(tmp_path / "summary.wav"), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(8_000)
        audio.writeframes(b"\0\0" * 8_000)
    (tmp_path / "summary_manifest.json").write_bytes(
        rebuild_summary_manifest(tmp_path, status="COMPLETE")
    )

    before = summary_production_status(tmp_path)

    assert before["media"] == "NOT_VERIFIED"
    assert before["publish"] == "PARTIAL"
    digest = hashlib.sha256((tmp_path / "summary_manifest.json").read_bytes()).hexdigest()
    media_digest = hashlib.sha256((tmp_path / "summary.wav").read_bytes()).hexdigest()
    _write_json(tmp_path.parent / f"{tmp_path.name}.delivery_audit.json", {
        "status": "COMPLETE",
        "package": {
            "directory": tmp_path.name,
            "summary_manifest_sha256": digest,
        },
        "verification": {
            "directory_audit": "PASS",
            "zip_audit": "PASS",
            "extracted_audit": "PASS",
            "manifest_issues": 0,
        },
        "media": [{"path": "summary.wav", "sha256": media_digest, "status": "PASS"}],
    })

    after = summary_production_status(tmp_path)

    assert after["delivery_audit"] == "PASS"
    assert after["media"] == "PASS"
    assert after["publish"] == "PASS"
