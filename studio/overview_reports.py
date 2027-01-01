"""Extract dashboard values from saved project reports."""

from pathlib import Path
from typing import Any, Mapping

from studio.package_quality_report import _items, _object


def _video_aspect_name(value: Any) -> str:
    normalized = str(value or "").strip().casefold().replace("×", "x")
    return "portrait" if normalized in {"portrait", "9x16", "9:16"} else "landscape"


def _existing_path(value: Any, *, root: Path) -> Path | None:
    text = str(value or "").strip()
    if not text:
        return None
    path = Path(text).expanduser()
    if not path.is_absolute():
        path = root / path
    return path.resolve() if path.exists() else None


def _persisted_audio_summary(reports: Mapping[str, Any]) -> dict[str, Any]:
    quality = _object(reports.get("audio_quality"))
    if not quality:
        return {}
    target = _object(quality.get("target"))
    pacing = _object(quality.get("pacing"))
    mix = _object(quality.get("mix"))
    segments = _object(quality.get("segments"))
    audio_file = str(quality.get("audio_file") or "")
    loudness = " · ".join(
        part
        for part in (
            f"{target['integrated_lufs']:g} LUFS"
            if type(target.get("integrated_lufs")) in {int, float}
            else "",
            f"{target['true_peak_dbtp']:g} dBTP"
            if type(target.get("true_peak_dbtp")) in {int, float}
            else "",
        )
        if part
    )
    values = {
        "audio_format": Path(audio_file).suffix.lstrip(".") or None,
        "pacing_preset": pacing.get("preset"),
        "loudness_profile": loudness or quality.get("profile"),
        "bgm": "Bật"
        if mix.get("bgm_ducking_enabled") is True
        else "Tắt"
        if mix.get("bgm_ducking_enabled") is False
        else None,
        "segment_count": segments.get("measured_count"),
    }
    return {key: value for key, value in values.items() if value is not None}


def _persisted_video_summary(variants: Any, preferred_aspect: Any) -> dict[str, Any]:
    if not isinstance(variants, Mapping) or not variants:
        return {}
    preferred = _video_aspect_name(preferred_aspect)
    name, reports = next(
        (
            (name, value)
            for name, value in variants.items()
            if preferred in str(name).casefold()
        ),
        next(iter(variants.items())),
    )
    quality = _object(_object(reports).get("quality"))
    stream = _object(quality.get("video_stream"))
    subtitle = _object(quality.get("subtitle"))
    if not quality:
        return {}
    aspect = stream.get("display_aspect_ratio")
    fps = stream.get("avg_frame_rate") or stream.get("r_frame_rate")
    if isinstance(fps, str) and fps.endswith("/1") and fps[:-2].isdigit():
        fps = int(fps[:-2])
    codec = str(stream.get("codec_name") or "").upper()
    profile = str(stream.get("profile") or "")
    pixel_format = str(stream.get("pix_fmt") or "")
    encoding = " · ".join(part for part in (codec, profile, pixel_format) if part)
    values = {
        "aspect": aspect or ("9:16" if "portrait" in str(name).casefold() else "16:9"),
        "encoding_profile": encoding or None,
        "video_fps": fps,
        "show_subtitles": subtitle.get("present") if "present" in subtitle else None,
    }
    return {key: value for key, value in values.items() if value is not None}


def _validation_counts(validation: Mapping[str, Any]) -> tuple[int, int, int]:
    checks = _items(validation.get("checks"))
    passed = sum(row.get("status") in {"PASS", "NOT_APPLICABLE"} for row in checks)
    failed = sum(row.get("status") == "FAIL" for row in checks)
    return passed, failed, len(checks)


def _story_word_count(story: Mapping[str, Any]) -> int:
    return sum(
        len(str(row.get("text") or "").split()) for row in _items(story.get("script"))
    )


def _package_versions(reports: Mapping[str, Any]) -> list[tuple[str, str]]:
    """Return version metadata declared by the selected story package."""
    manifest = _object(reports.get("workflow"))
    validation = _object(reports.get("validation"))
    story = _object(reports.get("story"))
    image_prompts = _object(reports.get("image_prompts"))
    return [
        (
            "prompt_version",
            str(
                manifest.get("prompt_version")
                or validation.get("prompt_version")
                or "—"
            ),
        ),
        (
            "schema_version",
            str(manifest.get("schema_version") or story.get("schema_version") or "—"),
        ),
        ("image_prompt_version", str(image_prompts.get("image_prompt_version") or "—")),
    ]


