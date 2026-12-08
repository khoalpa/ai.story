from studio.story_mapping import (
    story_affected_artifacts,
    story_mapping_issues,
    story_projection_mapping,
)


def test_story_mapping_connects_script_images_and_v5_clips() -> None:
    story = {"script": [
        {"id": "s0001", "zone": "OPENING", "scene_id": "sc001", "speaker": "narrator", "text": "Một"},
        {"id": "s0002", "zone": "OPENING", "scene_id": "sc001", "speaker": "c001", "text": "Hai"},
    ]}
    images = {"assets": [{"asset_id": "asset_001", "source_script_ids": ["s0001", "s0002"]}]}
    videos = {"clips": [{
        "clip_id": "clip_0001",
        "source_script": {"start_item_index": 0, "end_item_index": 1},
    }]}

    rows = story_projection_mapping(story, images, videos)

    assert [row["image_status"] for row in rows] == ["LINKED", "LINKED"]
    assert [row["video_status"] for row in rows] == ["LINKED", "LINKED"]
    assert rows[1]["image_assets"] == ["asset_001"]
    assert rows[1]["video_clips"] == ["clip_0001"]
    assert story_mapping_issues(rows) == []


def test_story_mapping_reports_coverage_gaps_without_declaring_package_failure() -> None:
    rows = story_projection_mapping({"script": [{
        "id": "s0001", "zone": "OPENING", "scene_id": "sc001", "speaker": "narrator", "text": "Một",
    }]})

    assert rows[0]["image_status"] == "UNLINKED"
    assert rows[0]["video_status"] == "UNLINKED"
    assert story_mapping_issues(rows) == [
        "1 mục script chưa liên kết image asset",
        "1 mục script chưa liên kết video clip",
    ]


def test_story_mapping_deduplicates_overlapping_clip_bindings() -> None:
    story = {"script": [{"id": "s0001", "text": "Một"}]}
    videos = {"clips": [{
        "clip_id": "clip_0001",
        "source_script": {"start_item_index": 0, "end_item_index": 0},
        "source_spans": [{"start_item_index": 0, "end_item_index": 0}],
    }]}

    rows = story_projection_mapping(story, video_plan=videos)

    assert rows[0]["video_clips"] == ["clip_0001"]


def test_story_dependency_invalidation_is_ordered_and_deduplicated() -> None:
    affected = story_affected_artifacts(["character", "script"])

    assert affected[0] == "validation_report.json"
    assert "visual_bible.json" in affected
    assert "audio" in affected
    assert affected.count("video_prompts.json") == 1
    assert affected[-1] == "subtitle"

    meta = story_affected_artifacts(["meta"])
    assert meta == [
        "validation_report.json",
        "workflow_manifest.json",
        "audio metadata",
        "video_prompts.json",
        "video output",
    ]
