import json

from audio.gui.story_editor import editor_image


def test_editor_preview_never_reads_images_outside_asset_directory(tmp_path):
    (tmp_path / "landscape").mkdir()
    outside = tmp_path / "outside.png"
    outside.write_bytes(b"image")
    (tmp_path / "visual_plan.json").write_text(json.dumps({"image_mode": "SCENE", "assets": [
        {"basename": "../outside.png", "source_script_ids": ["s001"]},
    ]}))
    assert editor_image(tmp_path, "s001", "GREETING") is None
