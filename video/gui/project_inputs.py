"""Video project loading and input resolution."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

import streamlit as st

from video.gui.clip_concat_tab import _choose_local_path
from video.gui.image_readiness_panel import (
    _image_readiness_summary,
)
from video.gui.media_preview import _build_test_slideshow_segments
from video.gui.panel_utils import (
    normalize_optional_path,
)
from video.gui.project_paths import (
    _prepare_video_inputs,
    _resolve_cover_path,
    _resolve_scenes_dir,
)
from video.gui.render_validation import (
    _extend_unique,
    validate_inputs,
    validate_runtime_settings,
)
from video.gui.view_models import build_video_run_summary
from video.scene_timeline import (
    discover_scene_inputs,
    has_scene_plan_inputs,
    resolve_slideshow_timeline_mode,
)
from video.story_package_v416 import load_project_directory
from video.validation import (
    autodetect_subtitle_from_audio,
    inspect_video_image_readiness,
    resolve_slideshow_cover,
    resolve_slideshow_outro,
)


def _inspect_video_package(root: Path, aspect: str) -> tuple[Path, dict[str, Any]]:
    from studio.overview_package import load_package_overview

    model = load_package_overview(root, include_documents=True)
    orientation = "portrait" if aspect.lower() in {"portrait", "9x16", "9:16"} else "landscape"
    found, planned = next((found, planned) for name, found, planned in model["scene_counts"] if name == orientation)
    paths = set(model["image_paths"])
    queue = model["documents"].get("render_plan.json", {}).get("assets")
    if not isinstance(queue, list) or not all(
        isinstance(row, dict) and isinstance(row.get("output_path"), str)
        and isinstance(row.get("orientation"), str) for row in queue
    ):
        raise ValueError("render_plan.json cần có danh sách ảnh hợp lệ.")
    if not model["documents"].get("visual_plan.json"):
        raise ValueError("Cần có visual_plan.json hợp lệ để dựng video.")
    planned_paths = {
        row["output_path"] for row in queue if row["orientation"] == orientation
    }
    scenes = root / orientation
    if not scenes.is_dir():
        raise ValueError(f"Thiếu thư mục ảnh {orientation}.")
    actual_paths = {
        f"{orientation}/{path.name}" for path in scenes.iterdir()
        if path.is_file() and path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
    }
    slideshow_assets = {f"{orientation}/cover.png", f"{orientation}/outro.png"}
    differences = []
    for label, filenames in (
        ("Ảnh thiếu", planned_paths - actual_paths),
        ("Ảnh thừa", actual_paths - planned_paths - slideshow_assets),
        ("Ảnh có trên đĩa nhưng gói không nhận diện", (planned_paths & actual_paths) - paths),
    ):
        if filenames:
            differences.append(f"{label}: {', '.join(sorted(filenames))}")
    if differences:
        raise ValueError(f"{orientation}: " + "; ".join(differences))
    if not planned or found != planned:
        raise ValueError(f"{orientation}: {found}/{planned} ảnh cảnh theo kế hoạch")
    return scenes, {**model["package"], "root": str(root), "orientation": orientation,
                    "scene_count": found, "package_warnings": model["issues"]}


def _reset_video_project(root: Path) -> None:
    from studio.project_context import (
        PROJECT_DIRECTORY_KEY,
        apply_project_directory,
        project_path_defaults,
    )
    from video.gui.state import (
        VIDEO_PROJECT_PATH_DEFAULTS_KEY,
        VIDEO_PROJECT_PATH_KEYS,
        capture_project_path_defaults,
    )

    state = st.session_state
    if not root.is_dir():
        raise ValueError(f"Thư mục không tồn tại: {root}")
    if state.get(PROJECT_DIRECTORY_KEY) != str(root):
        apply_project_directory(state, root, remember=PROJECT_DIRECTORY_KEY in state)
    defaults = project_path_defaults(root, aspect=state.get("video_aspect") or "16x9")
    state.pop("video_manual_aspect_paths", None)
    state.get(VIDEO_PROJECT_PATH_DEFAULTS_KEY, {}).pop("manual_by_aspect", None)
    state.update({key: defaults[key] for key in VIDEO_PROJECT_PATH_KEYS if key in defaults})
    for key in ("video_story_json_input_manual", "video_visual_plan_input_manual",
                "video_explicit_blanks", "video_story_package_status", "video_story_package_error"):
        state.pop(key, None)
    capture_project_path_defaults(state)


def _reload_video_project() -> None:
    try:
        _reset_video_project(Path(st.session_state["studio_project_data_dir"]))
    except (OSError, ValueError) as exc:
        st.session_state["video_story_package_error"] = str(exc)


def _load_story_package_directory(settings: dict[str, Any]) -> None:
    """Verify a package before copying its canonical paths into the UI."""
    raw = str(st.session_state.get("video_story_package_input") or "").strip()
    if not raw:
        raise ValueError("Hãy chọn thư mục gói dự án đã giải nén.")
    root = Path(raw).expanduser().resolve()
    if (root / "package.json").is_file():
        scenes, metadata = _inspect_video_package(root, str(settings.get("aspect") or "16x9"))
        _reset_video_project(root)
        st.session_state.update({
            "video_input_root": str(root),
            "video_story_json_input": str(root / "content.json"),
            "video_visual_plan_input": str(root / "visual_plan.json"),
            "video_input_scenes_dir": str(scenes),
            "video_story_package_status": metadata,
        })
        return
    package, inspection = load_project_directory(Path(raw))
    scenes = package.scenes_dir(str(settings.get("aspect") or "16x9"))
    _reset_video_project(package.root)
    st.session_state["video_input_root"] = str(package.root)
    st.session_state["video_story_json_input"] = str(package.story_json)
    st.session_state["video_visual_plan_input"] = str(package.visual_plan_json or "")
    st.session_state["video_input_scenes_dir"] = str(scenes)
    st.session_state["video_input_cover_path"] = str(package.cover(str(settings.get("aspect") or "16x9")))
    st.session_state["video_story_package_status"] = {
        "stage": package.stage,
        "status": inspection.get("status"),
        "schema_version": "4.1.3",
        "prompt_version": inspection.get("manifest", {}).get("prompt_version"),
        "root": str(package.root),
    }


def _on_load_story_package() -> None:
    # Update paths before Streamlit constructs the sidebar widgets again.
    try:
        _load_story_package_directory({"aspect": st.session_state.get("video_aspect")})
        for key in ("video_story_json_input_manual", "video_visual_plan_input_manual"):
            st.session_state.pop(key, None)
    except (OSError, ValueError, TypeError, AttributeError, KeyError) as exc:
        st.session_state["video_story_package_status"] = None
        st.session_state["video_story_package_error"] = str(exc)
    else:
        st.session_state["video_story_package_error"] = None


def _autodetect_story_json(settings: dict[str, Any], audio_path: Optional[Path]) -> Optional[Path]:
    input_root = Path(str(settings.get("input_root") or "output"))
    content, _ = discover_scene_inputs(audio_path, None, None)
    if content is not None:
        return content
    if (input_root / "package.json").is_file():
        content = input_root / "content.json"
        return content if content.is_file() else None
    candidates: list[Path] = []
    if audio_path is not None:
        candidates.extend(
            [
                audio_path.with_suffix(".json"),
                audio_path.parent / "story.json",
                audio_path.parent / "story" / "story.json",
            ]
        )
    candidates.extend([input_root / "story.json", input_root / "story" / "story.json"])
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def _resolve_story_json(settings: dict[str, Any], audio_path: Optional[Path]) -> Optional[Path]:
    path = normalize_optional_path(st.session_state.get("video_story_json_input") or "")
    root = Path(str(settings.get("input_root") or "output"))
    # Existing sessions may still carry the former project default.
    if (
        path is not None
        and ((root / "package.json").is_file() or (audio_path and audio_path.with_name("content.json").is_file()))
        and path.resolve() == (root / "story.json").resolve()
        and not path.is_file()
    ):
        return _autodetect_story_json(settings, audio_path)
    return path if path is not None else _autodetect_story_json(settings, audio_path)


def _resolve_scene_paths(settings: dict[str, Any], audio_path: Optional[Path]) -> tuple[Path | None, Path | None]:
    story = _resolve_story_json(settings, audio_path)
    plan = normalize_optional_path(st.session_state.get("video_visual_plan_input") or "")
    story, plan = discover_scene_inputs(audio_path, story, plan)
    if plan is None and (story is None or story.name.lower() != "content.json"):
        candidate = Path(str(settings.get("input_root") or "output")) / "visual_plan.json"
        if candidate.is_file():
            plan = candidate
    return story, plan


def _mark_aspect_path(key: str) -> None:
    paths = st.session_state.setdefault("video_manual_aspect_paths", {})
    if str(st.session_state.get(key) or "").strip():
        paths[key] = st.session_state[key]
    else:
        paths.pop(key, None)


def _pick_aspect_path(*, state_key: str, directory: bool) -> None:
    before = st.session_state.get(state_key)
    _choose_local_path(state_key=state_key, directory=directory)
    if st.session_state.get(state_key) != before:
        _mark_aspect_path(state_key)


def _mark_manual_path(key: str) -> None:
    filled = bool(str(st.session_state.get(key) or "").strip())
    st.session_state[key + "_manual"] = filled
    blanks = st.session_state.setdefault("video_explicit_blanks", set())
    if filled:
        blanks.discard(key)
    else:
        blanks.add(key)


def _collect_inputs(settings: dict[str, Any]) -> dict[str, Any]:
    _prepare_video_inputs(settings)

    audio_raw = str(st.session_state.get("video_audio_input") or "").strip()
    output_raw = str(st.session_state.get("video_output_input") or "").strip()

    audio_path = Path(audio_raw) if audio_raw else None
    output_path = Path(output_raw) if output_raw else None

    subtitle_path = normalize_optional_path(st.session_state.get("video_subtitle_input") or "")
    if subtitle_path is None and audio_path is not None:
        subtitle_path = autodetect_subtitle_from_audio(audio_path)
    story_json_path, visual_plan_path = _resolve_scene_paths(settings, audio_path)
    cover_path = _resolve_cover_path(settings)
    scenes_dir = _resolve_scenes_dir(settings)
    if str(settings["mode"]) == "slideshow":
        cover_path = resolve_slideshow_cover(
            cover_path,
            scenes_dir,
            cover_first=bool(settings.get("cover_first", True)),
        )
    manual = st.session_state.get("video_manual_aspect_paths", {})
    selected_outro = normalize_optional_path(manual.get("video_input_outro_path", ""))
    outro_path = resolve_slideshow_outro(
        scenes_dir,
        outro_last=settings["mode"] == "slideshow" and settings.get("outro_last", True),
        outro=selected_outro,
    )
    image_readiness = inspect_video_image_readiness(
        outro=selected_outro or outro_path,
        mode=str(settings["mode"]),
        aspect=str(settings["aspect"]),
        cover=cover_path,
        scenes_dir=scenes_dir,
        cover_first=bool(settings.get("cover_first", True)),
        outro_last=bool(settings.get("outro_last", True)),
        visual_plan_json=visual_plan_path if has_scene_plan_inputs(story_json_path, visual_plan_path) else None,
    )

    errors = validate_inputs(
        audio=audio_path,
        output=output_path,
        mode=str(settings["mode"]),
        cover=cover_path,
        scenes_dir=scenes_dir,
        subtitle=subtitle_path,
        story_json=story_json_path,
        zone_aware_slideshow=bool(settings.get("zone_aware_slideshow")),
        slideshow_timeline_mode=str(settings.get("slideshow_timeline_mode", "auto")),
        visual_plan_json=visual_plan_path,
    )

    errors.extend(
        validate_runtime_settings(
            ffmpeg_exe=str(settings["ffmpeg_exe"]),
            ffprobe_exe=str(settings["ffprobe_exe"]),
        )
    )
    _extend_unique(errors, image_readiness.errors)
    timeline_error = None
    if not errors and str(settings["mode"]) == "slideshow" and resolve_slideshow_timeline_mode(
        str(settings.get("slideshow_timeline_mode", "auto")), visual_plan_path
    ) == "scene":
        _, timeline_error = _build_test_slideshow_segments({
            "audio": audio_path, "scenes_dir": scenes_dir, "cover": cover_path, "outro": outro_path, "subtitle": subtitle_path,
            "story_json": story_json_path, "visual_plan_json": visual_plan_path,
        }, settings)
        if timeline_error:
            errors.append(timeline_error)
    package_status = st.session_state.get("video_story_package_status") or {}
    package_root = Path(str(package_status.get("root") or settings.get("input_root") or "output"))
    issues = {}
    for key, path, label in (("cover", cover_path, "Ảnh mở đầu"), ("outro", outro_path, "Ảnh kết thúc")):
        if path and f"video_input_{key}_path" in manual and not path.is_file():
            issues[key] = f"{label} không hợp lệ. Hãy chọn lại tệp."
    if package_status.get("orientation") or (package_root / "package.json").is_file():
        portrait = settings["aspect"] == "9x16"
        orientation, other = ("portrait", "landscape") if portrait else ("landscape", "portrait")
        ratio, alternative = ("9:16", "16:9") if portrait else ("16:9", "9:16")
        expected = package_root / orientation
        try:
            if not expected.is_dir():
                raise ValueError(f"Thiếu thư mục {expected} cho tỷ lệ {ratio}. "
                                 f"Hãy bổ sung ảnh hoặc chuyển sang {alternative}.")
            expected_scenes, _ = _inspect_video_package(package_root, str(settings["aspect"]))
            if scenes_dir is None or scenes_dir.resolve() != expected_scenes.resolve():
                issues["scenes_dir"] = f"Thư mục ảnh cảnh chưa khớp tỷ lệ {ratio}. Cần dùng {expected_scenes}."
        except (OSError, ValueError, TypeError, AttributeError, KeyError) as exc:
            issues["scenes_dir"] = f"Gói dự án: {exc}"
        if cover_path and cover_path.resolve().parent == (package_root / other).resolve():
            issues["cover"] = f"Ảnh mở đầu không khớp tỷ lệ {ratio}. Hãy chọn ảnh trong {expected}."
        if output_path and output_path.name.casefold() == f"video_{other}.mp4":
            issues["output"] = f"Để tránh ghi đè video {alternative}, hãy đổi tên đầu ra thành video_{orientation}.mp4."
        for asset in image_readiness.assets:
            if asset.width and asset.height and (asset.width > asset.height if portrait else asset.width < asset.height):
                key = {cover_path: "cover", outro_path: "outro"}.get(Path(asset.path), "scenes_dir")
                issues.setdefault(key, f"Ảnh {asset.path} không đúng hướng {ratio}.")
    if settings["mode"] == "slideshow" and (package_root / "package.json").is_file():
        for key, path, label in (("story_json", story_json_path, "content.json"),
                                 ("visual_plan_json", visual_plan_path, "visual_plan.json")):
            if not path or not path.is_file():
                issues[key] = f"Thiếu {label} trong đầu vào video."
    package_error = " ".join(issues.values()) or None
    _extend_unique(errors, list(issues.values()))
    summary = build_video_run_summary(
        audio=audio_path,
        output=output_path,
        subtitle=subtitle_path,
        story_json=story_json_path,
        cover=cover_path,
        scenes_dir=scenes_dir,
        settings=settings,
    )
    summary["outro"] = str(outro_path or "")
    summary["cover_source"] = "input"
    summary["scenes_source"] = "input"
    summary["visual_plan_json"] = str(visual_plan_path or "")
    summary["image_readiness"] = _image_readiness_summary(image_readiness)
    return {
        "audio": audio_path,
        "output": output_path,
        "cover": cover_path,
        "outro": selected_outro or outro_path,
        "scenes_dir": scenes_dir,
        "subtitle": subtitle_path,
        "story_json": story_json_path,
        "visual_plan_json": visual_plan_path,
        "image_readiness": image_readiness,
        "package_image_mismatch": "scenes_dir" in issues or "cover" in issues or "outro" in issues,
        "path_issues": issues,
        "package_error": package_error,
        "timeline_error": timeline_error,
        "errors": errors,
        "summary": summary,
    }
