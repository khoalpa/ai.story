from __future__ import annotations

import hashlib
import json
import wave
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from studio.project_context import PROJECT_DIRECTORY_KEY, STORY_DIRECTORY_KEY
from studio.story_editing import replace_story_rows, update_story_meta
from studio.story_ingestion import build_story_draft_from_source
from studio.story_mapping import story_affected_artifacts
from studio.story_projection_draft import (
    build_story_draft_projections,
    revalidate_story_draft_projections,
)
from studio.story_schema import validate_story_document
from studio.summary_editing import replace_summary_rows, update_summary_meta
from studio.summary_exports import affected_artifacts
from studio.summary_ingestion import build_summary_draft, extract_source
from studio.summary_package import build_summary_members, build_summary_package_bytes
from studio.summary_status import summary_delivery_inventory
from studio.summary_workflow import rebuild_summary_manifest
from studio.workflow_builder import build_workflow_package
from studio.workflow_package import inspect_members, read_archive

TEXT = (
    "Mở đầu giới thiệu hành trình. Người kể bước qua cánh cửa. "
    "Một dấu vết xuất hiện trên bàn. Nhân vật suy nghĩ về lựa chọn. "
    "Xung đột tăng lên giữa cơn mưa. Sự thật cuối cùng được hé lộ. "
    "Mọi người giải quyết hậu quả. Lời kết khép lại câu chuyện."
)


def _write_members(root: Path, members: dict[str, bytes]) -> None:
    root.mkdir(parents=True, exist_ok=True)
    for name, raw in members.items():
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw)


def test_story_ui_journey_from_empty_directory_to_audited_package(tmp_path: Path) -> None:
    workspace = tmp_path / "story"
    workspace.mkdir()
    assert not any(workspace.iterdir())
    source = extract_source("story.txt", TEXT.encode("utf-8"), "text/plain")
    story = build_story_draft_from_source(source, title="Bản nháp E2E")

    story = update_story_meta(story, {"title": "Story E2E", "genre": "Tư liệu"})
    characters = [dict(row) for row in story["characters"]]
    characters[0]["name"] = "Người dẫn E2E"
    story = replace_story_rows(story, "characters", characters)
    outline = [dict(row) for row in story["outline"]]
    outline[0]["summary"] = "Outline đã chỉnh qua hành trình E2E."
    story = replace_story_rows(story, "outline", outline)
    story["script"][0]["text"] += " Script đã chỉnh."
    assert validate_story_document(story) == []

    invalidated = story_affected_artifacts(["meta", "character", "outline", "script"])
    assert {"image_prompts.json", "video_prompts.json", "audio", "video output"} <= set(invalidated)
    projection = build_story_draft_projections(story)
    assert projection["status"] == "PASS"
    changed = update_story_meta(story, {"title": "Story E2E revision"})
    assert revalidate_story_draft_projections(projection, changed)["stale"] is True

    samples = Path(__file__).resolve().parents[2] / "samples"
    sample = next(samples.glob("[[]ST01-0102] */stage1.zip"), None)
    if sample is None:
        pytest.skip("Unified Story Stage 1 reference ZIP is absent")
    files = read_archive(sample)
    del files["manifest.json"]
    package = json.loads(files["package.json"])
    package["status"] = "PARTIAL"
    files["package.json"] = json.dumps(package).encode()
    report = json.loads(files["validation_report.json"])
    report["status"] = "PARTIAL"
    files["validation_report.json"] = json.dumps(report).encode()
    package_bytes, build_result = build_workflow_package(1, "CREATE", files)
    assert build_result["integrity_status"] == "PASS"
    assert any(name.endswith(".png") for name in read_archive(package_bytes))
    package_path = workspace / "story_stage1.zip"
    package_path.write_bytes(package_bytes)
    assert inspect_members(read_archive(package_path), archive=True)["integrity_status"] == "PASS"
    _write_members(workspace, dict(read_archive(package_bytes)))

    app = AppTest.from_string(
        "from studio.story_studio import render_story_studio_workspace\n"
        "render_story_studio_workspace(embedded=True)\n",
        default_timeout=60,
    )
    app.session_state[STORY_DIRECTORY_KEY] = str(workspace)
    app.session_state["story_studio_section"] = "Nội dung"
    app.run()
    assert not app.exception
    title = json.loads(files["content.json"])["title"]
    assert any(heading.value == title for heading in app.subheader)


def test_summary_ui_journey_from_empty_directory_to_media_delivery_audit(tmp_path: Path) -> None:
    workspace = tmp_path / "summary"
    workspace.mkdir()
    assert not any(workspace.iterdir())
    source = extract_source("summary.txt", TEXT.encode("utf-8"), "text/plain")
    summary = build_summary_draft([source])

    summary = update_summary_meta(summary, {"title": "Summary E2E"})
    claims = [dict(row) for row in summary["claims"]]
    claims[0]["statement"] += " Đã chỉnh claim."
    summary = replace_summary_rows(summary, "claims", claims)
    narration = [dict(row) for row in summary["narration"]]
    narration[0]["text"] += " Đã chỉnh narration."
    summary = replace_summary_rows(summary, "narration", narration)
    invalidated = affected_artifacts(["claim", "narration"])
    assert "story.json" in invalidated and "summary_package.zip" in invalidated

    package_bytes = build_summary_package_bytes(
        summary, targets=("story", "video"), include_media_workflow=False
    )
    assert package_bytes.startswith(b"PK")
    members = build_summary_members(
        summary, targets=("story", "video"), include_media_workflow=False
    )
    _write_members(workspace, dict(members))
    with wave.open(str(workspace / "narration.wav"), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(8_000)
        audio.writeframes(b"\0\0" * 8_000)
    (workspace / "summary_manifest.json").write_bytes(rebuild_summary_manifest(workspace))
    manifest_hash = hashlib.sha256((workspace / "summary_manifest.json").read_bytes()).hexdigest()
    media_hash = hashlib.sha256((workspace / "narration.wav").read_bytes()).hexdigest()
    (workspace / "summary_delivery_audit.json").write_text(json.dumps({
        "status": "COMPLETE",
        "package": {"directory": workspace.name, "summary_manifest_sha256": manifest_hash},
        "verification": {
            "directory_audit": "PASS", "zip_audit": "PASS",
            "extracted_audit": "PASS", "manifest_issues": 0,
        },
        "media": [{"path": "narration.wav", "sha256": media_hash, "status": "PASS"}],
    }), encoding="utf-8")
    delivery = next(row for row in summary_delivery_inventory(workspace) if row["path"] == "narration.wav")
    assert delivery["status"] == "PASS"

    app = AppTest.from_string(
        "from studio.summary_studio import render_summary_studio_workspace\n"
        "render_summary_studio_workspace(embedded=True)\n",
        default_timeout=60,
    )
    app.session_state[PROJECT_DIRECTORY_KEY] = str(workspace)
    app.run()
    assert not app.exception
    assert any(widget.label == "Workflow preset" for widget in app.selectbox)
