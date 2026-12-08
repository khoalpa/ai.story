from __future__ import annotations

from pathlib import Path

import pytest

from studio.prompt_contract import PROJECT_ROOT
from studio.prompt_library import (
    discover_summary_prompt_files,
    load_summary_prompt,
    search_prompt,
)
from studio.summary_prompt_contract import (
    CURRENT_SUMMARY_PROMPT_FILENAME,
    CURRENT_SUMMARY_PROMPT_VERSION,
    SUPPORTED_SUMMARY_PROMPT_FILENAMES,
    current_summary_prompt_path,
    discover_summary_prompts,
    load_summary_prompt_contract,
)

SUMMARY_PROMPT = PROJECT_ROOT / "prompts" / CURRENT_SUMMARY_PROMPT_FILENAME


def test_summary_prompt_contract_is_self_consistent() -> None:
    contract = load_summary_prompt_contract(SUMMARY_PROMPT)

    assert contract.version == CURRENT_SUMMARY_PROMPT_VERSION
    assert contract.summary_schema_version == "1.0.0"
    assert contract.story_projection_schema_version == "4.1.3"
    assert contract.plain_script_format_version == "1.1.0"
    assert contract.default_image_mode == "SCENE"
    assert len(contract.sha256) == 64


def test_summary_prompt_library_parses_and_searches() -> None:
    document = load_summary_prompt(SUMMARY_PROMPT)

    assert document.modules[0].name == "M01"
    assert any(module.name == "M08" for module in document.modules)
    assert search_prompt(document, "source_map.json")


def test_summary_discovery_is_separate_from_story_prompts(tmp_path: Path) -> None:
    for name in (*SUPPORTED_SUMMARY_PROMPT_FILENAMES, "summary_prompt_v0.9.0.txt", "notes.txt"):
        (tmp_path / name).write_text("x", encoding="utf-8")

    expected = [tmp_path / "summary_prompt_v0.9.0.txt", *(tmp_path / name for name in SUPPORTED_SUMMARY_PROMPT_FILENAMES)]
    assert discover_summary_prompts(tmp_path) == expected
    assert discover_summary_prompt_files(tmp_path) == expected


def test_current_summary_prompt_automatically_uses_latest_valid_version(tmp_path: Path) -> None:
    current = PROJECT_ROOT / "prompts" / CURRENT_SUMMARY_PROMPT_FILENAME
    current_label = ".".join(map(str, CURRENT_SUMMARY_PROMPT_VERSION))
    valid = current.read_text(encoding="utf-8").replace(f"v{current_label}", "v1.6.0")
    (tmp_path / "summary_prompt_v1.6.0.txt").write_text(valid, encoding="utf-8")
    assert current_summary_prompt_path(tmp_path).name == "summary_prompt_v1.6.0.txt"
    (tmp_path / "summary_prompt_v1.7.0.txt").write_text("not a prompt", encoding="utf-8")
    with pytest.raises(ValueError, match="Incompatible prompt.*1.7.0"):
        current_summary_prompt_path(tmp_path)


def test_summary_loader_rejects_renamed_or_incomplete_prompt(tmp_path: Path) -> None:
    renamed = tmp_path / "summary_prompt_v0.9.0.txt"
    renamed.write_text(SUMMARY_PROMPT.read_text(encoding="utf-8"), encoding="utf-8")
    with pytest.raises(ValueError, match="0.9.0"):
        load_summary_prompt_contract(renamed)

    incomplete = tmp_path / CURRENT_SUMMARY_PROMPT_FILENAME
    incomplete.write_text(
        "CHATGPT SUMMARY & ANALYSIS PACKAGE — v"
        + ".".join(map(str, CURRENT_SUMMARY_PROMPT_VERSION))
        + "\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="thiếu contract"):
        load_summary_prompt_contract(incomplete)


def test_summary_prompt_declares_the_unified_package_artifacts() -> None:
    text = SUMMARY_PROMPT.read_text(encoding="utf-8")

    for artifact in (
        "package.json",
        "content.json",
        "narration.txt",
        "source_map.json",
        "series_anchor.json",
        "visual_plan.json",
        "image_prompts.json",
        "video_prompts.json",
        "render_plan.json",
        "media_review.json",
        "validation_report.json",
        "manifest.json",
        "landscape/<scene_id>.png",
        "portrait/<scene_id>.png",
    ):
        assert artifact in text


def test_summary_prompt_is_in_distribution_configuration() -> None:
    root_pyproject = (PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    studio_pyproject = (PROJECT_ROOT / "packages" / "studio" / "pyproject.toml").read_text(
        encoding="utf-8"
    )
    manifest = (PROJECT_ROOT / "MANIFEST.in").read_text(encoding="utf-8")

    assert "summary_prompt_v*.txt" in root_pyproject
    assert "summary_prompt_v*.txt" in studio_pyproject
    for command in (
        "ai-summary-render",
        "ai-summary-stage1",
        "ai-summary-stage2",
        "ai-summary-stage3",
    ):
        assert command in root_pyproject
        assert command in studio_pyproject
    assert "summary_prompt_v*.txt" in manifest
