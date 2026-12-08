from studio.prompt_contract import PROJECT_ROOT, canonical_prompt_path
from studio.prompt_library import load_prompt
from studio.story_catalog import DEFAULT_CATALOG_ROOT
from studio.unified_package import schema_registry


def test_default_catalog_root_is_samples() -> None:
    assert DEFAULT_CATALOG_ROOT == PROJECT_ROOT / "samples"


def test_current_story_prompt_defines_three_stages_and_embeds_schemas() -> None:
    raw = canonical_prompt_path().read_bytes()
    modules = {module.name: module.title for module in load_prompt(canonical_prompt_path()).modules}
    for stage in range(1, 4):
        assert modules[f"M0{stage + 3}"].startswith(f"STAGE {stage}:")

    schemas = schema_registry(raw)
    assert schemas["package.json"]["properties"]["stage"] == {
        "type": "integer", "minimum": 1, "maximum": 3,
    }
    assert {"content_STORY.json", "series_anchor.json", "image_prompts.json",
            "video_prompts.json", "validation_report.json", "manifest.json"} <= schemas.keys()
