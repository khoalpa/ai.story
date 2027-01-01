from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

import streamlit as st

from video.gui.panel_utils import (
    normalize_optional_path,
)
from video.gui.state import ensure_session_defaults, video_session
from video.gui.workspace_handoff import workspace_handoff_state
from video.validation import (
    resolve_slideshow_outro,
)


def _guess_mp4_output_from_audio(audio_path: str, output_dir: str) -> str:
    raw = (audio_path or "").strip()
    if raw:
        audio_file = Path(raw)
        return str(Path(output_dir) / f"{audio_file.stem}.mp4")
    return str(Path(output_dir) / "video.mp4")


def default_scenes_directory(input_root: str, aspect: str) -> str:
    directory = "landscape" if aspect == "16x9" else "portrait"
    return str(Path(input_root or "output") / directory)


def default_cover_path(input_root: str, aspect: str) -> str:
    from studio.project_context import project_cover

    return str(project_cover(Path(default_scenes_directory(input_root, aspect))))


def default_video_output(output_dir: str, aspect: str) -> str:
    filename = "video_landscape.mp4" if aspect == "16x9" else "video_portrait.mp4"
    return str(Path(output_dir or "output") / filename)


def should_update_scenes_directory(
    *, mode: str, current: str, suggested: str, previous_suggestion: str
) -> bool:
    replaceable_defaults = {
        "",
        previous_suggestion,
        "input/scene_images",
        "output/landscape",
        "output/portrait",
    }
    return mode in {"static", "slideshow"} and current in replaceable_defaults and current != suggested


def should_update_cover_path(
    *, mode: str, current: str, suggested: str, previous_suggestion: str
) -> bool:
    replaceable_defaults = {
        "",
        previous_suggestion,
        "input/cover.png",
        "output/cover.png",
        "output/landscape/cover.png",
        "output/portrait/cover.png",
    }
    return mode in {"static", "slideshow"} and current in replaceable_defaults and current != suggested


def should_update_video_output(
    *, mode: str, current: str, suggested: str, previous_suggestion: str
) -> bool:
    replaceable_defaults = {
        "",
        previous_suggestion,
        "output/video.mp4",
        "output/video_landscape.mp4",
        "output/video_portrait.mp4",
    }
    return mode in {"static", "slideshow"} and current in replaceable_defaults and current != suggested


def _apply_audio_handoff_prefill(settings: dict[str, Any]) -> None:
    handoff = workspace_handoff_state(st.session_state)
    incoming_audio = handoff.audio_output_path
    incoming_srt = handoff.audio_srt_path

    session = video_session()
    prev_audio = session.auto_audio_input
    prev_srt = session.auto_subtitle_input
    prev_output = session.auto_output_input
    lock_to_handoff = session.lock_to_audio_handoff

    if incoming_audio and incoming_audio != prev_audio:
        current_audio = st.session_state.get("video_audio_input", "") or ""
        if lock_to_handoff or not current_audio or current_audio == prev_audio:
            session.audio_input = incoming_audio
        suggested_output = _guess_mp4_output_from_audio(incoming_audio, settings["output_dir"])
        current_output = st.session_state.get("video_output_input", "") or ""
        if lock_to_handoff or not current_output or current_output == prev_output:
            session.output_input = suggested_output
            session.auto_output_input = suggested_output
        session.auto_audio_input = incoming_audio

    if incoming_srt and incoming_srt != prev_srt:
        current_srt = st.session_state.get("video_subtitle_input", "") or ""
        if lock_to_handoff or not current_srt or current_srt == prev_srt:
            session.subtitle_input = incoming_srt
        session.auto_subtitle_input = incoming_srt


def _ensure_video_input_defaults(settings: dict[str, Any]) -> None:
    ensure_session_defaults()
    st.session_state.setdefault("video_cover_input", "")
    st.session_state.setdefault("video_scenes_input", "")
    st.session_state.setdefault("video_story_json_input", "")
    st.session_state.setdefault("video_audio_handoff_manifest", "")
    input_root = str(settings.get("input_root") or "output")
    aspect = str(settings.get("aspect") or "16x9")

    # Project paths follow orientation in both static and slideshow mode.
    mode = str(settings.get("mode") or "")
    if "video_input_outro_path" not in st.session_state.get("video_manual_aspect_paths", {}):
        folder = Path(st.session_state.get("video_manual_aspect_paths", {}).get("video_input_scenes_dir")
                      or default_scenes_directory(input_root, aspect))
        suggested = resolve_slideshow_outro(folder, outro_last=True) or folder / "outro.png"
        if st.session_state.get("video_input_outro_path") != str(suggested):
            st.session_state["video_input_outro_path"] = str(suggested)
        st.session_state["video_auto_outro_path"] = str(suggested)
    suggested_cover = default_cover_path(input_root, aspect)
    previous_cover_suggestion = str(st.session_state.get("video_auto_cover_path") or "")
    current_cover = str(st.session_state.get("video_input_cover_path") or "").strip()
    if "video_input_cover_path" not in st.session_state.get("video_manual_aspect_paths", {}) and should_update_cover_path(
        mode=mode,
        current=current_cover,
        suggested=suggested_cover,
        previous_suggestion=previous_cover_suggestion,
    ):
        st.session_state["video_input_cover_path"] = suggested_cover
        st.session_state["video_auto_cover_path"] = suggested_cover
    else:
        st.session_state.setdefault("video_input_cover_path", suggested_cover)

    suggested_scenes = default_scenes_directory(input_root, aspect)
    previous_suggestion = str(st.session_state.get("video_auto_scenes_dir") or "")
    current_scenes = str(st.session_state.get("video_input_scenes_dir") or "").strip()
    if "video_input_scenes_dir" not in st.session_state.get("video_manual_aspect_paths", {}) and should_update_scenes_directory(
        mode=mode,
        current=current_scenes,
        suggested=suggested_scenes,
        previous_suggestion=previous_suggestion,
    ):
        st.session_state["video_input_scenes_dir"] = suggested_scenes
        st.session_state["video_auto_scenes_dir"] = suggested_scenes
    else:
        st.session_state.setdefault("video_input_scenes_dir", suggested_scenes)

    suggested_output = default_video_output(str(settings.get("output_dir") or "output"), aspect)
    previous_output_suggestion = str(st.session_state.get("video_auto_output_path") or "")
    current_output = str(st.session_state.get("video_output_input") or "").strip()
    if "video_output_input" not in st.session_state.get("video_manual_aspect_paths", {}) and should_update_video_output(
        mode=mode,
        current=current_output,
        suggested=suggested_output,
        previous_suggestion=previous_output_suggestion,
    ):
        st.session_state["video_output_input"] = suggested_output
        st.session_state["video_auto_output_path"] = suggested_output
    else:
        st.session_state.setdefault("video_output_input", suggested_output)

def _resolve_cover_path(settings: dict[str, Any]) -> Optional[Path]:
    del settings
    return normalize_optional_path(str(st.session_state.get("video_input_cover_path") or ""))


def _resolve_scenes_dir(settings: dict[str, Any]) -> Optional[Path]:
    del settings
    return normalize_optional_path(str(st.session_state.get("video_input_scenes_dir") or ""))


def _prepare_video_inputs(settings: dict[str, Any]) -> None:
    _apply_audio_handoff_prefill(settings)
    _ensure_video_input_defaults(settings)
