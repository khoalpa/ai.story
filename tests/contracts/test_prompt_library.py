from __future__ import annotations

from pathlib import Path

import pytest

from studio.prompt_contract import (
    CURRENT_PROMPT_VERSION,
    PROJECT_ROOT,
    SUPPORTED_PROMPT_FILENAME,
    SUPPORTED_PROMPT_FILENAMES,
)
from studio.prompt_library import (
    _select_prompt_page,
    discover_prompt_files,
    load_prompt,
    search_prompt,
)

PROMPT = PROJECT_ROOT / "prompts" / SUPPORTED_PROMPT_FILENAME


def test_discovery_returns_all_supported_prompts(tmp_path: Path) -> None:
    for name in (*SUPPORTED_PROMPT_FILENAMES, "story_prompt_v3.16.13.txt", "notes.txt"):
        (tmp_path / name).write_text("x", encoding="utf-8")
    assert discover_prompt_files(tmp_path) == [tmp_path / name for name in (*SUPPORTED_PROMPT_FILENAMES, "story_prompt_v3.16.13.txt")]


def test_prompt_loader_parses_current_numbered_sections() -> None:
    document = load_prompt(PROMPT)

    assert document.version == CURRENT_PROMPT_VERSION
    assert document.modules[0].name == "M01"
    assert document.modules[0].title == "CORE CONTRACT & VERSIONING"
    assert any(module.name == "M12" for module in document.modules)


@pytest.mark.parametrize("family", ["story", "summary"])
def test_default_discovery_prefers_newer_valid_prompt_across_locations(tmp_path, monkeypatch, family):
    from studio import prompt_contract, summary_prompt_contract

    checkout = tmp_path / "checkout"
    installed = tmp_path / "installed"
    checkout.mkdir()
    installed.mkdir()
    current = PROJECT_ROOT / "prompts" / f"{family}_prompt_v1.1.1.txt"
    older = checkout / f"{family}_prompt_v1.1.0.txt"
    original = current.read_text(encoding="utf-8")
    older.write_text(original.replace("v1.1.1", "v1.1.0", 1), encoding="utf-8")
    newest = installed / f"{family}_prompt_v2.10.0.txt"
    new_text = original.replace("v1.1.1", "v2.10.0", 1)
    if family == "summary":
        new_text = new_text.replace('"const": "1.1.1"', '"const": "2.10.0"')
    newest.write_text(new_text, encoding="utf-8")
    for module in (prompt_contract, summary_prompt_contract):
        monkeypatch.setattr(module, "prompt_directories", lambda: (checkout, installed))
    monkeypatch.delenv("AI_STUDIO_PROMPTS_DIR", raising=False)
    monkeypatch.delenv("AI_STUDIO_PROMPT_FILE", raising=False)

    resolve = (
        prompt_contract.canonical_prompt_path if family == "story"
        else summary_prompt_contract.current_summary_prompt_path
    )
    assert resolve() == newest
    assert resolve(checkout) == older

    from studio.unified_package import package_schemas

    version = "1.0.0" if family == "story" else "2.10.0"
    kind = family.upper()
    metadata = {
        "package_type": kind, "schema_version": "1.0.0",
        "contract_version": "1.0.0", "prompt_version": version,
    }
    assert package_schemas(metadata, kind, active_only=True)
    newest.write_text("invalid", encoding="utf-8")
    with pytest.raises(ValueError, match="Incompatible prompt"):
        resolve()


def test_current_prompt_requires_anchor_and_prior_contract_for_later_episodes() -> None:
    prompt = PROMPT.read_text(encoding="utf-8")

    required_rules = (
        "series_anchor.json",
        "CREATE_NEXT",
        "SERIES tập N>1 cần anchor/canon",
    )
    assert all(rule in prompt for rule in required_rules)


def test_prompt_loader_rejects_old_or_renamed_prompt(tmp_path: Path) -> None:
    old = tmp_path / "story_prompt_v3.16.13.txt"
    old.write_text(PROMPT.read_text(encoding="utf-8"), encoding="utf-8")

    with pytest.raises(ValueError, match="v3.16.13"):
        load_prompt(old)


def test_search_returns_line_and_numbered_section() -> None:
    results = search_prompt(load_prompt(PROMPT), "CHARACTER IMAGE PACK")

    assert results
    assert results[0]["Dòng"] > 1
    assert "character image pack" in str(results[0]["Nội dung"]).casefold()


def test_single_page_module_does_not_render_zero_range_slider() -> None:
    class StreamlitStub:
        def select_slider(self, *_args, **_kwargs):
            raise AssertionError("single-page module must not create a slider")

    assert _select_prompt_page(
        StreamlitStub(), page_count=1, version="v4.1.6", module="0."
    ) == 1


def test_multi_page_module_uses_slider() -> None:
    class StreamlitStub:
        def select_slider(self, *_args, **kwargs):
            assert kwargs["options"] == [1, 2, 3]
            return 2

    assert _select_prompt_page(
        StreamlitStub(), page_count=3, version="v4.1.6", module="10."
    ) == 2


def test_prompt_library_has_no_old_version_picker_or_compare_view() -> None:
    source = Path("studio/prompt_library.py").read_text(encoding="utf-8")

    assert "choose_prompt_directory" not in source
    assert "So sánh phiên bản" not in source
    assert "difflib" not in source
    assert "discover_canonical_prompts" in source
