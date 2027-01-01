import pytest

from video.gui import input_recovery as recovery
from video.gui import repair_panel
from video.gui.state import prepare_project_path_defaults


def test_video_repairs_old_package_paths_while_preserving_manual_choice(tmp_path):
    for name in ("package.json", "content.json", "visual_plan.json"):
        (tmp_path / name).touch()
    state = {"studio_project_data_dir": str(tmp_path)}
    prepare_project_path_defaults(state)
    state.update(video_story_json_input="old/content.json", video_input_scenes_dir="old/portrait",
                 video_visual_plan_input="manual/visual_plan.json", video_visual_plan_input_manual=True)
    prepare_project_path_defaults(state)
    assert state["video_story_json_input"] == str(tmp_path / "content.json")
    assert state["video_input_scenes_dir"] == str(tmp_path / "landscape")
    assert state["video_visual_plan_input"] == "manual/visual_plan.json"


def test_video_targeted_repair_keeps_custom_output(tmp_path, monkeypatch):
    state = {"video_output_input": "custom.mp4", "video_manual_aspect_paths": {"video_input_scenes_dir": "old"}}
    monkeypatch.setattr(repair_panel.st, "session_state", state)
    repair_panel.sync_paths(tmp_path, "9x16", ("video_input_scenes_dir", "video_auto_scenes_dir"))
    assert state["video_input_scenes_dir"] == str(tmp_path / "portrait")
    assert state["video_output_input"] == "custom.mp4"
    assert not state["video_manual_aspect_paths"]


def test_video_recovery_checks_preview_and_backs_up(tmp_path, monkeypatch):
    changes = {"narration.txt": b"correct", "portrait/s01.png": b"image"}
    monkeypatch.setattr(recovery, "candidate", lambda *args: changes)
    path = tmp_path / "narration.txt"
    path.write_bytes(b"old")
    pending = recovery.preview(tmp_path, changes)
    path.write_bytes(b"edited")
    with pytest.raises(ValueError):
        recovery.restore(tmp_path, "zip", pending)
    assert path.read_bytes() == b"edited"
    backup = recovery.restore(tmp_path, "zip", recovery.preview(tmp_path, changes))
    assert (backup / path.name).read_bytes() == b"edited"
    assert path.read_bytes() == b"correct"
    assert (tmp_path / "portrait/s01.png").read_bytes() == b"image"


def test_video_recovery_blocks_invalid_zip(tmp_path):
    from zipfile import BadZipFile

    (tmp_path / "package.zip").write_bytes(b"invalid")
    with pytest.raises((ValueError, BadZipFile)):
        recovery.candidate(tmp_path, "zip")
