from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, MutableMapping, cast

import streamlit as st

SessionState = MutableMapping[str, Any]

VIDEO_AUDIO_INPUT_KEY = "video_audio_input"
VIDEO_SUBTITLE_INPUT_KEY = "video_subtitle_input"
VIDEO_OUTPUT_INPUT_KEY = "video_output_input"
VIDEO_COVER_INPUT_KEY = "video_cover_input"
VIDEO_SCENES_INPUT_KEY = "video_scenes_input"
VIDEO_LAST_SUMMARY_KEY = "video_last_summary"
VIDEO_LAST_STDOUT_KEY = "video_last_stdout"
VIDEO_LAST_STDERR_KEY = "video_last_stderr"
VIDEO_LAST_ERROR_KEY = "video_last_error"
VIDEO_LAST_OUTPUT_KEY = "video_last_output"
VIDEO_RUN_HISTORY_KEY = "video_run_history"
WORKSPACE_VIDEO_LAST_AUTO_AUDIO_INPUT_KEY = "workspace_video_last_auto_audio_input"
STUDIO_VIDEO_LAST_AUTO_AUDIO_INPUT_KEY = "studio_video_last_auto_audio_input"
LEGACY_STUDIO_VIDEO_LAST_AUTO_AUDIO_INPUT_KEY = STUDIO_VIDEO_LAST_AUTO_AUDIO_INPUT_KEY
WORKSPACE_VIDEO_LAST_AUTO_SUBTITLE_INPUT_KEY = "workspace_video_last_auto_subtitle_input"
STUDIO_VIDEO_LAST_AUTO_SUBTITLE_INPUT_KEY = "studio_video_last_auto_subtitle_input"
LEGACY_STUDIO_VIDEO_LAST_AUTO_SUBTITLE_INPUT_KEY = STUDIO_VIDEO_LAST_AUTO_SUBTITLE_INPUT_KEY
WORKSPACE_VIDEO_LAST_AUTO_OUTPUT_INPUT_KEY = "workspace_video_last_auto_output_input"
STUDIO_VIDEO_LAST_AUTO_OUTPUT_INPUT_KEY = "studio_video_last_auto_output_input"
LEGACY_STUDIO_VIDEO_LAST_AUTO_OUTPUT_INPUT_KEY = STUDIO_VIDEO_LAST_AUTO_OUTPUT_INPUT_KEY
WORKSPACE_VIDEO_LAST_AUTO_COVER_INPUT_KEY = "workspace_video_last_auto_cover_input"
STUDIO_VIDEO_LAST_AUTO_COVER_INPUT_KEY = "studio_video_last_auto_cover_input"
LEGACY_STUDIO_VIDEO_LAST_AUTO_COVER_INPUT_KEY = STUDIO_VIDEO_LAST_AUTO_COVER_INPUT_KEY
WORKSPACE_VIDEO_LAST_AUTO_SCENES_INPUT_KEY = "workspace_video_last_auto_scenes_input"
STUDIO_VIDEO_LAST_AUTO_SCENES_INPUT_KEY = "studio_video_last_auto_scenes_input"
LEGACY_STUDIO_VIDEO_LAST_AUTO_SCENES_INPUT_KEY = STUDIO_VIDEO_LAST_AUTO_SCENES_INPUT_KEY
VIDEO_LOCK_TO_AUDIO_HANDOFF_KEY = "video_lock_to_audio_handoff"
VIDEO_LAST_RESULT_HISTORY_FILE_KEY = "video_last_result_history_file"
VIDEO_INPUT_COVER_PATH_KEY = "video_input_cover_path"
VIDEO_INPUT_SCENES_DIR_KEY = "video_input_scenes_dir"
VIDEO_VISUAL_PLAN_INPUT_KEY = "video_visual_plan_input"
VIDEO_STORY_PACKAGE_INPUT_KEY = "video_story_package_input"
VIDEO_STORY_PACKAGE_STATUS_KEY = "video_story_package_status"
VIDEO_AUTO_COVER_PATH_KEY = "video_auto_cover_path"
VIDEO_AUTO_SCENES_DIR_KEY = "video_auto_scenes_dir"
VIDEO_AUTO_OUTPUT_PATH_KEY = "video_auto_output_path"
VIDEO_CONCAT_CLIPS_DIR_KEY = "concat_clips_dir"
VIDEO_CONCAT_OUTPUT_KEY = "concat_output"
VIDEO_PROJECT_PATH_DEFAULTS_KEY = "video_project_path_defaults"
VIDEO_PROJECT_PATH_SYNC_KEY = "video_project_path_sync_seen"

VIDEO_PROJECT_PATH_KEYS = (
    "video_input_root",
    "video_output_dir",
    VIDEO_AUDIO_INPUT_KEY,
    VIDEO_SUBTITLE_INPUT_KEY,
    "video_story_json_input",
    VIDEO_STORY_PACKAGE_INPUT_KEY,
    "video_audio_handoff_manifest",
    VIDEO_INPUT_COVER_PATH_KEY,
    "video_input_outro_path", "video_auto_outro_path",
    VIDEO_INPUT_SCENES_DIR_KEY,
    VIDEO_VISUAL_PLAN_INPUT_KEY,
    VIDEO_OUTPUT_INPUT_KEY,
    VIDEO_AUTO_COVER_PATH_KEY,
    VIDEO_AUTO_SCENES_DIR_KEY,
    VIDEO_AUTO_OUTPUT_PATH_KEY,
    VIDEO_CONCAT_CLIPS_DIR_KEY,
    VIDEO_CONCAT_OUTPUT_KEY,
)

VIDEO_INPUT_DEFAULTS: dict[str, object] = {
    VIDEO_AUDIO_INPUT_KEY: "output/story.wav",
    VIDEO_SUBTITLE_INPUT_KEY: "",
    VIDEO_OUTPUT_INPUT_KEY: "output/video_landscape.mp4",
    VIDEO_COVER_INPUT_KEY: "",
    VIDEO_SCENES_INPUT_KEY: "",
    VIDEO_INPUT_COVER_PATH_KEY: "output/landscape/cover.png",
    VIDEO_INPUT_SCENES_DIR_KEY: "output/landscape",
    VIDEO_VISUAL_PLAN_INPUT_KEY: "",
    VIDEO_STORY_PACKAGE_INPUT_KEY: "output",
    VIDEO_STORY_PACKAGE_STATUS_KEY: None,
    VIDEO_AUTO_COVER_PATH_KEY: "output/landscape/cover.png",
    VIDEO_AUTO_SCENES_DIR_KEY: "output/landscape",
    VIDEO_AUTO_OUTPUT_PATH_KEY: "output/video_landscape.mp4",
    VIDEO_CONCAT_CLIPS_DIR_KEY: "output/clips",
    VIDEO_CONCAT_OUTPUT_KEY: "output/final.mp4",
}

VIDEO_RESULT_DEFAULTS: dict[str, object] = {
    VIDEO_LAST_SUMMARY_KEY: None,
    VIDEO_LAST_STDOUT_KEY: "",
    VIDEO_LAST_STDERR_KEY: "",
    VIDEO_LAST_ERROR_KEY: "",
    VIDEO_LAST_OUTPUT_KEY: "",
    VIDEO_RUN_HISTORY_KEY: [],
    VIDEO_LAST_RESULT_HISTORY_FILE_KEY: "",
}

VIDEO_AUTO_INPUT_DEFAULTS: dict[str, object] = {
    WORKSPACE_VIDEO_LAST_AUTO_AUDIO_INPUT_KEY: "",
    WORKSPACE_VIDEO_LAST_AUTO_SUBTITLE_INPUT_KEY: "",
    WORKSPACE_VIDEO_LAST_AUTO_OUTPUT_INPUT_KEY: "",
    WORKSPACE_VIDEO_LAST_AUTO_COVER_INPUT_KEY: "",
    WORKSPACE_VIDEO_LAST_AUTO_SCENES_INPUT_KEY: "",
}

VIDEO_HANDOFF_DEFAULTS: dict[str, object] = {
    VIDEO_LOCK_TO_AUDIO_HANDOFF_KEY: False,
}

VIDEO_DEFAULTS: dict[str, object] = {
    **VIDEO_INPUT_DEFAULTS,
    **VIDEO_RESULT_DEFAULTS,
    **VIDEO_AUTO_INPUT_DEFAULTS,
    **VIDEO_HANDOFF_DEFAULTS,
}

LEGACY_AUTO_INPUT_PAIRS = [
    (LEGACY_STUDIO_VIDEO_LAST_AUTO_AUDIO_INPUT_KEY, WORKSPACE_VIDEO_LAST_AUTO_AUDIO_INPUT_KEY),
    (LEGACY_STUDIO_VIDEO_LAST_AUTO_SUBTITLE_INPUT_KEY, WORKSPACE_VIDEO_LAST_AUTO_SUBTITLE_INPUT_KEY),
    (LEGACY_STUDIO_VIDEO_LAST_AUTO_OUTPUT_INPUT_KEY, WORKSPACE_VIDEO_LAST_AUTO_OUTPUT_INPUT_KEY),
    (LEGACY_STUDIO_VIDEO_LAST_AUTO_COVER_INPUT_KEY, WORKSPACE_VIDEO_LAST_AUTO_COVER_INPUT_KEY),
    (LEGACY_STUDIO_VIDEO_LAST_AUTO_SCENES_INPUT_KEY, WORKSPACE_VIDEO_LAST_AUTO_SCENES_INPUT_KEY),
]


def _get_session_state(state: SessionState | None = None) -> SessionState:
    if state is not None:
        return state
    return cast(SessionState, st.session_state)


def ensure_session_defaults(state: SessionState | None = None) -> None:
    session = _get_session_state(state)
    for legacy_key, new_key in LEGACY_AUTO_INPUT_PAIRS:
        if legacy_key in session and new_key not in session:
            session[new_key] = session[legacy_key]
    if not session.get("video_plan_default_migrated"):
        old = str(session.get(VIDEO_VISUAL_PLAN_INPUT_KEY) or "").strip()
        if Path(old).as_posix() == "output/visual_plan.json" and not session.get("video_visual_plan_input_manual"):
            session[VIDEO_VISUAL_PLAN_INPUT_KEY] = ""
            capture_project_path_defaults(session)
        session["video_plan_default_migrated"] = True
    for key, value in VIDEO_DEFAULTS.items():
        session.setdefault(key, value)
    for legacy_key, new_key in LEGACY_AUTO_INPUT_PAIRS:
        if new_key in session:
            session[legacy_key] = session[new_key]


def prepare_project_path_defaults(state: SessionState | None = None) -> None:
    """Restore Video path widgets from durable Studio project state.

    Widget keys may be removed while the Video workspace is inactive. The payload
    itself is not widget-owned and therefore survives workspace navigation.
    """
    session = _get_session_state(state)
    payload = session.get(VIDEO_PROJECT_PATH_DEFAULTS_KEY)
    root = session.get("studio_project_data_dir")
    if root and (not isinstance(payload, dict) or payload.get("project_directory") != root
                 or not isinstance(payload.get("values"), dict)):
        payload = {"project_directory": root, "values": {}}
        session[VIDEO_PROJECT_PATH_DEFAULTS_KEY] = payload
        session.pop(VIDEO_PROJECT_PATH_SYNC_KEY, None)
    if not isinstance(payload, dict):
        return
    project_directory = str(payload.get("project_directory") or "")
    values = payload.get("values")
    if not isinstance(values, dict):
        return
    project_changed = project_directory != str(session.get(VIDEO_PROJECT_PATH_SYNC_KEY) or "")
    blanks = session.get("video_explicit_blanks", set())
    if root:
        from studio.project_context import project_path_defaults

        aspect = session.get("video_aspect") or payload.get("aspect") or "16x9"
        if "video_aspect" not in session:
            session["video_aspect"] = aspect
        defaults = project_path_defaults(Path(root), aspect=aspect)
        # Repair stale automatic package paths before widgets capture them again.
        if (Path(root) / "package.json").is_file() and session.get("video_input_root", root) == root:
            for key in ("video_story_json_input", VIDEO_VISUAL_PLAN_INPUT_KEY, VIDEO_INPUT_SCENES_DIR_KEY):
                if key in blanks or session.get(key + "_manual") or key in session.get("video_manual_aspect_paths", {}):
                    continue
                current = session.get(key) or values.get(key)
                if current and Path(current).name in {"content.json", "visual_plan.json", "landscape", "portrait"}:
                    session[key] = values[key] = defaults[key]
        previous = payload.get("aspect", aspect)
        if previous != aspect:
            # Keep explicit choices with their project and orientation, even across hidden tabs.
            saved = payload.setdefault("manual_by_aspect", {})
            manual = session.setdefault("video_manual_aspect_paths", {})
            saved[previous] = dict(manual)
            restored = saved.get(aspect, {})
            for key in manual.keys() | restored.keys():
                if key in defaults:
                    session[key] = values[key] = restored.get(key, defaults[key])
            session["video_manual_aspect_paths"] = dict(restored)
            session.pop("video_story_package_status", None)
            session.pop("video_story_package_error", None)
        payload["aspect"] = aspect
        # Restore widget and durable paths together, including older sessions
        # whose auto markers already changed while the input tab was hidden.
        opposite = project_path_defaults(Path(root), aspect="16x9" if aspect == "9x16" else "9x16")
        for key, marker in (
            ("video_input_outro_path", "video_auto_outro_path"),
            (VIDEO_INPUT_COVER_PATH_KEY, VIDEO_AUTO_COVER_PATH_KEY),
            (VIDEO_INPUT_SCENES_DIR_KEY, VIDEO_AUTO_SCENES_DIR_KEY),
            (VIDEO_OUTPUT_INPUT_KEY, VIDEO_AUTO_OUTPUT_PATH_KEY),
        ):
            current = values.get(key) if project_changed else session.get(key, values.get(key))
            if session.get("video_manual_aspect_paths", {}).get(key) == current and current:
                continue
            if key not in blanks and current in (opposite[key], defaults[key]):
                values[key] = values[marker] = defaults[key]
                if current != defaults[key] or session.get(marker) != defaults[key]:
                    session[key] = session[marker] = defaults[key]
        for key in VIDEO_PROJECT_PATH_KEYS:
            if key in defaults and not values.get(key) and key not in blanks:
                values[key] = defaults[key]
    for key in VIDEO_PROJECT_PATH_KEYS:
        if key in values and (project_changed or key not in session or
                              (not str(session.get(key) or "").strip() and key not in blanks)):
            session[key] = values[key]
    if project_changed:
        session[VIDEO_PROJECT_PATH_SYNC_KEY] = project_directory


def prepare_package_handoff(state: SessionState | None = None) -> None:
    """Update package defaults before the sidebar creates its input-root widget."""
    from video.gui.workspace_handoff import workspace_handoff_state

    session = _get_session_state(state)
    incoming = workspace_handoff_state(session).audio_output_path
    if not incoming:
        return
    video = video_session(session)
    current = video.audio_input
    if incoming == video.auto_audio_input or not (
        video.lock_to_audio_handoff or current in ("", "output/story.wav", incoming, video.auto_audio_input)
    ):
        return
    root = Path(incoming).parent
    if not (root / "content.json").is_file():
        return
    old = Path(str(session.get("video_input_root") or "output"))
    video.audio_input = incoming
    if old.resolve() == root.resolve():
        return
    from studio.project_context import project_path_defaults

    aspect = session.get("video_aspect") or "16x9"
    before = project_path_defaults(old, aspect=aspect)
    after = project_path_defaults(root, aspect=aspect)
    manual = session.get("video_manual_aspect_paths", {})
    for key in VIDEO_PROJECT_PATH_KEYS:
        if key.startswith(("video_input_", "video_output_", "video_auto_", "video_audio_handoff_")):
            if key not in manual and session.get(key) in (None, "", before.get(key)):
                session[key] = after[key]
    for key, names in (("video_story_json_input", ("content.json", "story.json")),
                       (VIDEO_VISUAL_PLAN_INPUT_KEY, ("visual_plan.json",))):
        value = str(session.get(key) or "")
        if value and not session.get(key + "_manual") and Path(value).resolve() in {
            (old / name).resolve() for name in names
        }:
            session[key] = after[key]
    session["video_input_root"] = str(root)
    session[VIDEO_STORY_PACKAGE_INPUT_KEY] = str(root)
    session[VIDEO_STORY_PACKAGE_STATUS_KEY] = None
    if video.lock_to_audio_handoff or video.subtitle_input == str(old / "story.srt"):
        video.subtitle_input = workspace_handoff_state(session).audio_srt_path


def capture_project_path_defaults(state: SessionState | None = None) -> None:
    """Persist current Video path edits outside widget-owned session keys."""
    session = _get_session_state(state)
    payload = session.get(VIDEO_PROJECT_PATH_DEFAULTS_KEY)
    if not isinstance(payload, dict):
        return
    values = payload.get("values")
    if not isinstance(values, dict):
        values = {}
        payload["values"] = values
    for key in VIDEO_PROJECT_PATH_KEYS:
        if key in session and (str(session[key] or "").strip() or key in session.get("video_explicit_blanks", set())):
            values[key] = session[key]


@dataclass
class VideoInputsState:
    state: SessionState

    @property
    def audio_input(self) -> str:
        return str(self.state.get(VIDEO_AUDIO_INPUT_KEY) or "")

    @audio_input.setter
    def audio_input(self, value: str) -> None:
        self.state[VIDEO_AUDIO_INPUT_KEY] = value or ""

    @property
    def subtitle_input(self) -> str:
        return str(self.state.get(VIDEO_SUBTITLE_INPUT_KEY) or "")

    @subtitle_input.setter
    def subtitle_input(self, value: str) -> None:
        self.state[VIDEO_SUBTITLE_INPUT_KEY] = value or ""

    @property
    def output_input(self) -> str:
        return str(self.state.get(VIDEO_OUTPUT_INPUT_KEY) or "")

    @output_input.setter
    def output_input(self, value: str) -> None:
        self.state[VIDEO_OUTPUT_INPUT_KEY] = value or ""

    @property
    def cover_input(self) -> str:
        return str(self.state.get(VIDEO_COVER_INPUT_KEY) or "")

    @cover_input.setter
    def cover_input(self, value: str) -> None:
        self.state[VIDEO_COVER_INPUT_KEY] = value or ""

    @property
    def scenes_input(self) -> str:
        return str(self.state.get(VIDEO_SCENES_INPUT_KEY) or "")

    @scenes_input.setter
    def scenes_input(self, value: str) -> None:
        self.state[VIDEO_SCENES_INPUT_KEY] = value or ""


@dataclass
class VideoAutoInputsState:
    state: SessionState

    def _read(self, primary_key: str, legacy_key: str) -> str:
        return str(self.state.get(primary_key) or self.state.get(legacy_key) or "")

    def _write(self, primary_key: str, legacy_key: str, value: str) -> None:
        normalized = value or ""
        self.state[primary_key] = normalized
        self.state[legacy_key] = normalized

    @property
    def audio_input(self) -> str:
        return self._read(WORKSPACE_VIDEO_LAST_AUTO_AUDIO_INPUT_KEY, LEGACY_STUDIO_VIDEO_LAST_AUTO_AUDIO_INPUT_KEY)

    @audio_input.setter
    def audio_input(self, value: str) -> None:
        self._write(WORKSPACE_VIDEO_LAST_AUTO_AUDIO_INPUT_KEY, LEGACY_STUDIO_VIDEO_LAST_AUTO_AUDIO_INPUT_KEY, value)

    @property
    def subtitle_input(self) -> str:
        return self._read(WORKSPACE_VIDEO_LAST_AUTO_SUBTITLE_INPUT_KEY, LEGACY_STUDIO_VIDEO_LAST_AUTO_SUBTITLE_INPUT_KEY)

    @subtitle_input.setter
    def subtitle_input(self, value: str) -> None:
        self._write(WORKSPACE_VIDEO_LAST_AUTO_SUBTITLE_INPUT_KEY, LEGACY_STUDIO_VIDEO_LAST_AUTO_SUBTITLE_INPUT_KEY, value)

    @property
    def output_input(self) -> str:
        return self._read(WORKSPACE_VIDEO_LAST_AUTO_OUTPUT_INPUT_KEY, LEGACY_STUDIO_VIDEO_LAST_AUTO_OUTPUT_INPUT_KEY)

    @output_input.setter
    def output_input(self, value: str) -> None:
        self._write(WORKSPACE_VIDEO_LAST_AUTO_OUTPUT_INPUT_KEY, LEGACY_STUDIO_VIDEO_LAST_AUTO_OUTPUT_INPUT_KEY, value)

    @property
    def cover_input(self) -> str:
        return self._read(WORKSPACE_VIDEO_LAST_AUTO_COVER_INPUT_KEY, LEGACY_STUDIO_VIDEO_LAST_AUTO_COVER_INPUT_KEY)

    @cover_input.setter
    def cover_input(self, value: str) -> None:
        self._write(WORKSPACE_VIDEO_LAST_AUTO_COVER_INPUT_KEY, LEGACY_STUDIO_VIDEO_LAST_AUTO_COVER_INPUT_KEY, value)

    @property
    def scenes_input(self) -> str:
        return self._read(WORKSPACE_VIDEO_LAST_AUTO_SCENES_INPUT_KEY, LEGACY_STUDIO_VIDEO_LAST_AUTO_SCENES_INPUT_KEY)

    @scenes_input.setter
    def scenes_input(self, value: str) -> None:
        self._write(WORKSPACE_VIDEO_LAST_AUTO_SCENES_INPUT_KEY, LEGACY_STUDIO_VIDEO_LAST_AUTO_SCENES_INPUT_KEY, value)


@dataclass
class VideoHandoffState:
    state: SessionState

    @property
    def lock_to_audio_handoff(self) -> bool:
        return bool(self.state.get(VIDEO_LOCK_TO_AUDIO_HANDOFF_KEY, False))

    @lock_to_audio_handoff.setter
    def lock_to_audio_handoff(self, value: bool) -> None:
        self.state[VIDEO_LOCK_TO_AUDIO_HANDOFF_KEY] = bool(value)



@dataclass
class VideoResultsState:
    state: SessionState

    @property
    def last_output(self) -> str:
        return str(self.state.get(VIDEO_LAST_OUTPUT_KEY) or "")

    @last_output.setter
    def last_output(self, value: str) -> None:
        self.state[VIDEO_LAST_OUTPUT_KEY] = value or ""


@dataclass
class VideoSession:
    state: SessionState

    @property
    def inputs(self) -> VideoInputsState:
        return VideoInputsState(self.state)

    @property
    def auto_inputs(self) -> VideoAutoInputsState:
        return VideoAutoInputsState(self.state)

    @property
    def handoff(self) -> VideoHandoffState:
        return VideoHandoffState(self.state)

    @property
    def results(self) -> VideoResultsState:
        return VideoResultsState(self.state)

    @property
    def audio_input(self) -> str:
        return self.inputs.audio_input

    @audio_input.setter
    def audio_input(self, value: str) -> None:
        self.inputs.audio_input = value

    @property
    def subtitle_input(self) -> str:
        return self.inputs.subtitle_input

    @subtitle_input.setter
    def subtitle_input(self, value: str) -> None:
        self.inputs.subtitle_input = value

    @property
    def output_input(self) -> str:
        return self.inputs.output_input

    @output_input.setter
    def output_input(self, value: str) -> None:
        self.inputs.output_input = value

    @property
    def cover_input(self) -> str:
        return self.inputs.cover_input

    @cover_input.setter
    def cover_input(self, value: str) -> None:
        self.inputs.cover_input = value

    @property
    def scenes_input(self) -> str:
        return self.inputs.scenes_input

    @scenes_input.setter
    def scenes_input(self, value: str) -> None:
        self.inputs.scenes_input = value

    @property
    def auto_audio_input(self) -> str:
        return self.auto_inputs.audio_input

    @auto_audio_input.setter
    def auto_audio_input(self, value: str) -> None:
        self.auto_inputs.audio_input = value

    @property
    def auto_subtitle_input(self) -> str:
        return self.auto_inputs.subtitle_input

    @auto_subtitle_input.setter
    def auto_subtitle_input(self, value: str) -> None:
        self.auto_inputs.subtitle_input = value

    @property
    def auto_output_input(self) -> str:
        return self.auto_inputs.output_input

    @auto_output_input.setter
    def auto_output_input(self, value: str) -> None:
        self.auto_inputs.output_input = value

    @property
    def auto_cover_input(self) -> str:
        return self.auto_inputs.cover_input

    @auto_cover_input.setter
    def auto_cover_input(self, value: str) -> None:
        self.auto_inputs.cover_input = value

    @property
    def auto_scenes_input(self) -> str:
        return self.auto_inputs.scenes_input

    @auto_scenes_input.setter
    def auto_scenes_input(self, value: str) -> None:
        self.auto_inputs.scenes_input = value

    @property
    def lock_to_audio_handoff(self) -> bool:
        return self.handoff.lock_to_audio_handoff

    @lock_to_audio_handoff.setter
    def lock_to_audio_handoff(self, value: bool) -> None:
        self.handoff.lock_to_audio_handoff = value

    @property
    def last_output(self) -> str:
        return self.results.last_output

    @last_output.setter
    def last_output(self, value: str) -> None:
        self.results.last_output = value


def video_session(state: SessionState | None = None) -> VideoSession:
    session = _get_session_state(state)
    ensure_session_defaults(session)
    return VideoSession(session)
