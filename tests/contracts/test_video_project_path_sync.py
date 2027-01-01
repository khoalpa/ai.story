from __future__ import annotations

from video.gui.state import (
    VIDEO_PROJECT_PATH_DEFAULTS_KEY,
    VIDEO_PROJECT_PATH_SYNC_KEY,
    capture_project_path_defaults,
    prepare_project_path_defaults,
)


def test_video_paths_survive_inactive_widget_cleanup() -> None:
    state: dict[str, object] = {
        VIDEO_PROJECT_PATH_DEFAULTS_KEY: {
            "project_directory": r"D:\Audio Story\DDKA-0902",
            "values": {
                "video_input_root": r"D:\Audio Story\DDKA-0902",
                "video_output_dir": r"D:\Audio Story\DDKA-0902",
                "video_audio_input": r"D:\Audio Story\DDKA-0902\story.wav",
            },
        }
    }
    prepare_project_path_defaults(state)
    assert state["video_input_root"] == r"D:\Audio Story\DDKA-0902"
    assert state["video_output_dir"] == r"D:\Audio Story\DDKA-0902"

    for key in ("video_input_root", "video_output_dir", "video_audio_input"):
        state.pop(key)
    prepare_project_path_defaults(state)

    assert state["video_audio_input"] == r"D:\Audio Story\DDKA-0902\story.wav"


def test_new_project_overrides_previous_video_widget_values() -> None:
    state: dict[str, object] = {
        VIDEO_PROJECT_PATH_SYNC_KEY: r"D:\old",
        "video_input_root": r"D:\manual",
        VIDEO_PROJECT_PATH_DEFAULTS_KEY: {
            "project_directory": r"D:\new",
            "values": {"video_input_root": r"D:\new"},
        },
    }
    prepare_project_path_defaults(state)
    assert state["video_input_root"] == r"D:\new"


def test_new_project_updates_concat_clips_directory() -> None:
    state: dict[str, object] = {
        VIDEO_PROJECT_PATH_SYNC_KEY: r"D:\old",
        "concat_clips_dir": r"D:\manual\clips",
        VIDEO_PROJECT_PATH_DEFAULTS_KEY: {
            "project_directory": r"D:\new",
            "values": {"concat_clips_dir": r"D:\new\clips"},
        },
    }
    prepare_project_path_defaults(state)
    assert state["concat_clips_dir"] == r"D:\new\clips"


def test_new_project_updates_concat_output_file() -> None:
    state: dict[str, object] = {
        VIDEO_PROJECT_PATH_SYNC_KEY: r"D:\old",
        "concat_output": r"D:\manual\joined.mp4",
        VIDEO_PROJECT_PATH_DEFAULTS_KEY: {
            "project_directory": r"D:\new",
            "values": {"concat_output": r"D:\new\final.mp4"},
        },
    }
    prepare_project_path_defaults(state)
    assert state["concat_output"] == r"D:\new\final.mp4"


def test_manual_video_path_edits_are_captured_durably() -> None:
    state: dict[str, object] = {
        "video_input_root": r"D:\manual",
        VIDEO_PROJECT_PATH_DEFAULTS_KEY: {
            "project_directory": r"D:\project",
            "values": {"video_input_root": r"D:\project"},
        },
    }
    capture_project_path_defaults(state)
    payload = state[VIDEO_PROJECT_PATH_DEFAULTS_KEY]
    assert isinstance(payload, dict)
    assert payload["values"]["video_input_root"] == r"D:\manual"

def test_plan_default_migration_and_manual_override(tmp_path, monkeypatch):
    from video.gui import tabs
    from video.gui.state import ensure_session_defaults
    state = {"video_visual_plan_input": "output/visual_plan.json"}
    monkeypatch.setattr(tabs.st, "session_state", state)
    ensure_session_defaults(state)
    assert state["video_visual_plan_input"] == ""
    for name in ("content.json", "visual_plan.json"):
        (tmp_path / name).touch()
    settings = {"input_root": tmp_path / "other"}
    audio = tmp_path / "story.wav"
    assert tabs._resolve_scene_paths(settings, audio) == (tmp_path / "content.json", tmp_path / "visual_plan.json")
    manual = tmp_path / "custom.json"
    state["video_visual_plan_input"] = str(manual)
    ensure_session_defaults(state)
    assert tabs._resolve_scene_paths(settings, audio)[1] == manual


def test_switch_and_audio_package_handoff(tmp_path, monkeypatch):
    from studio.project_context import apply_project_directory
    from video.gui import tabs
    from video.gui.state import ensure_session_defaults, prepare_package_handoff
    state = {}
    monkeypatch.setattr(tabs.st, "session_state", state)
    first, second = tmp_path / "TDK-01", tmp_path / "TDK-02"
    for root in (first, second):
        root.mkdir()
        for name in ("package.json", "content.json", "visual_plan.json", "story.wav", "story.srt"):
            (root / name).touch()
    for root in (first, second, first):
        apply_project_directory(state, root)
        prepare_project_path_defaults(state)
        ensure_session_defaults(state)
        assert state["video_visual_plan_input"] == str(root / "visual_plan.json")
        assert tabs._resolve_scene_paths({"input_root": root}, root / "story.wav")[1] == root / "visual_plan.json"
    state.update(video_lock_to_audio_handoff=True, video_story_json_input=str(first / "content.json"),
                 video_visual_plan_input=str(first / "visual_plan.json"),
                 workspace_audio_output_path=str(second / "story.wav"),
                 workspace_audio_srt_path=str(second / "story.srt"))
    prepare_package_handoff(state)
    assert state["video_input_root"] == str(second)
    assert state["video_subtitle_input"] == str(second / "story.srt")
    assert tabs._resolve_scene_paths({"input_root": second}, second / "story.wav") == (
        second / "content.json", second / "visual_plan.json")

def test_manual_plan_survives_handoff(tmp_path, monkeypatch):
    from video.gui import tabs
    from video.gui.state import prepare_package_handoff
    new = tmp_path / "new"
    new.mkdir()
    (new / "content.json").touch()
    manual = str(tmp_path / "visual_plan.json")
    state = dict(video_input_root=str(tmp_path), video_visual_plan_input=manual,
                 workspace_audio_output_path=str(new / "story.wav"))
    monkeypatch.setattr(tabs.st, "session_state", state)
    tabs._mark_manual_path("video_visual_plan_input")
    prepare_package_handoff(state)
    assert state["video_input_root"] == str(new)
    assert state["video_visual_plan_input"] == manual


def test_project_repair_and_explicit_autodetect(tmp_path, monkeypatch):
    from studio.project_context import apply_project_directory
    from video.gui import tabs

    state = {}
    monkeypatch.setattr(tabs.st, "session_state", state)
    (tmp_path / "landscape").mkdir()
    cover = tmp_path / "landscape" / "cover.webp"
    cover.touch()
    apply_project_directory(state, tmp_path)
    prepare_project_path_defaults(state)
    state["video_audio_input"] = ""
    state["video_input_cover_path"] = ""
    state["video_subtitle_input"] = ""
    tabs._mark_manual_path("video_subtitle_input")
    capture_project_path_defaults(state)
    state[VIDEO_PROJECT_PATH_DEFAULTS_KEY]["values"]["video_audio_input"] = ""
    prepare_project_path_defaults(state)
    assert state["video_audio_input"] == str(tmp_path / "story.wav")
    assert state["video_input_cover_path"] == str(cover)
    assert state["video_subtitle_input"] == ""
    tabs._reload_video_project()
    assert state["video_subtitle_input"] == str(tmp_path / "story.srt")


def test_verified_package_replaces_all_project_paths(tmp_path, monkeypatch):
    from studio.project_context import apply_project_directory
    from video.gui import tabs

    state = {"video_aspect": "9x16"}
    monkeypatch.setattr(tabs.st, "session_state", state)
    monkeypatch.setattr("studio.project_context.remember_project", lambda path: None)
    apply_project_directory(state, tmp_path)
    other = tmp_path / "other"
    other.mkdir()
    for name in ("package.json", "content.json", "visual_plan.json"):
        (other / name).touch()
    state["video_story_package_input"] = str(other)
    monkeypatch.setattr("video.gui.project_inputs._inspect_video_package", lambda root, aspect: (root / "portrait", {"stage": 2}))
    tabs._on_load_story_package()
    prepare_project_path_defaults(state)
    assert state["video_story_package_status"] == {"stage": 2}
    for key in ("studio_project_data_dir", "video_input_root", "video_output_dir"):
        assert state[key] == str(other)
    for key, name in {
        "video_audio_input": "story.wav", "video_subtitle_input": "story.srt",
        "video_audio_handoff_manifest": "audio_video_handoff.json",
        "video_input_cover_path": "portrait/cover.png", "video_output_input": "video_portrait.mp4",
    }.items():
        assert state[key] == str(other / name)


def test_video_navigation_keeps_custom_output(tmp_path, monkeypatch):
    from pathlib import Path

    from streamlit.testing.v1 import AppTest

    monkeypatch.setattr("studio.project_context.recent_projects", lambda: [tmp_path])
    app = AppTest.from_file(str(Path(__file__).resolve().parents[2] / "studio/gui_entry.py"), default_timeout=60).run()
    app.radio(key="studio_workspace").set_value("Video Studio").run()
    app.radio(key="video_aspect").set_value("9x16").run()
    app.text_input(key="video_output_input").set_value("custom.mp4").run()
    app.radio(key="studio_workspace").set_value("Audio Studio").run()
    app.radio(key="studio_workspace").set_value("Video Studio").run()
    assert not app.exception
    assert app.text_input(key="video_output_input").value == "custom.mp4"
    app.button(key="video_reload_project").click().run()
    assert not app.exception
    assert app.text_input(key="video_output_input").value == str(tmp_path / "video_portrait.mp4")

def test_video_paths_after_tab_switch():
    from streamlit.testing.v1 import AppTest

    app = AppTest.from_string("""
import streamlit as st
from video.gui.app import render_video_workspace
st.session_state.setdefault("studio_project_data_dir", "samples/tdk-01")
render_video_workspace(embedded=True)
""", default_timeout=30).run()
    assert not app.exception
    keys = ("video_story_package_input", "video_audio_handoff_manifest", "video_audio_input", "video_output_input")
    app.text_input(key="video_audio_input").input("manual.wav").run()
    paths = {key: app.text_input(key=key).value for key in keys}
    assert paths["video_audio_input"] == "manual.wav"
    assert all(paths.values())
    for view in ("history", "history", "inputs"):
        app.session_state["video_embedded_view_selector"] = view
        app.run()
        assert not app.exception

    assert all(app.text_input(key=key).proto.set_value for key in keys)
    assert {key: app.text_input(key=key).value for key in keys} == paths


def test_aspect_repairs_stale_paths_across_hidden_tabs(tmp_path):
    from studio.project_context import project_path_defaults

    old = project_path_defaults(tmp_path, aspect="16x9")
    new = project_path_defaults(tmp_path, aspect="9x16")
    state = {"studio_project_data_dir": str(tmp_path), "video_aspect": "9x16",
             VIDEO_PROJECT_PATH_SYNC_KEY: str(tmp_path),
             VIDEO_PROJECT_PATH_DEFAULTS_KEY: {"project_directory": str(tmp_path),
                                               "aspect": "9x16", "values": dict(old)}}
    state.update({k: v for k, v in new.items() if k.startswith("video_auto_")})
    keys = ("video_input_cover_path", "video_input_scenes_dir", "video_output_input")
    for aspect, expected in (("9x16", new), ("16x9", old), ("9x16", new)):
        state["video_aspect"] = aspect
        prepare_project_path_defaults(state)
        for key in keys:
            assert state.pop(key) == expected[key]
            assert state[VIDEO_PROJECT_PATH_DEFAULTS_KEY]["values"][key] == expected[key]
    state.update({k: "custom_" + k for k in keys})
    state["video_aspect"] = "16x9"
    prepare_project_path_defaults(state)
    assert all(state[k] == "custom_" + k for k in keys)


def test_orientation_choices_survive_tab_switch_but_not_project_switch(tmp_path, monkeypatch):
    from studio import project_context as projects

    one, two = tmp_path / "TDK-01", tmp_path / "TDK-02"
    one.mkdir()
    two.mkdir()
    monkeypatch.setattr(projects, "recent_projects", lambda: [one, two])
    state = {}
    projects.initialize_project_directory(state)
    prepare_project_path_defaults(state)
    custom = {"video_input_cover_path": str(one / "intro.png"),
              "video_input_outro_path": str(one / "end.png"),
              "video_input_scenes_dir": str(one / "custom"),
              "video_output_input": str(one / "custom.mp4")}
    state.update(custom)
    state["video_manual_aspect_paths"] = dict(custom)
    capture_project_path_defaults(state)
    for key in custom:
        state.pop(key)
    state.update(video_aspect="9x16", video_mode="static")
    prepare_project_path_defaults(state)
    portrait = projects.project_path_defaults(one, aspect="9x16")
    assert all(state[key] == portrait[key] for key in custom)
    state.update(video_aspect="16x9", video_mode="slideshow")
    prepare_project_path_defaults(state)
    assert all(state[key] == value for key, value in custom.items())
    for root in (two, one):
        projects.apply_project_directory(state, root)
        prepare_project_path_defaults(state)
        assert all(state[key] == projects.project_path_defaults(root)[key] for key in custom)


def test_preflight_rejects_directory_as_mp4_and_file_as_parent(tmp_path):
    from video.gui.render_validation import validate_inputs

    audio = tmp_path / "story.wav"
    audio.touch()
    for output in (tmp_path, audio / "out.mp4"):
        errors = validate_inputs(audio=audio, output=output, mode="static", cover=audio,
                                 scenes_dir=None, subtitle=None, story_json=None)
        assert any("Invalid output file path" in error for error in errors)
