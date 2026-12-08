"""Technical media inspection and duration parity for Summary deliveries."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from video.config import get_ffprobe_exe
from video.media_quality import probe_media

from .summary_status import summary_delivery_inventory

Probe = Callable[[Path, str], dict[str, Any]]
_TIMESTAMP = re.compile(r"(?P<h>\d{2,}):(?P<m>\d{2}):(?P<s>\d{2})[,.](?P<ms>\d{3})")


def _number(value: object) -> float | None:
    try:
        result = float(str(value))
    except (TypeError, ValueError):
        return None
    return result if result >= 0 else None


def _rate(value: object) -> float | None:
    raw = str(value or "")
    try:
        if "/" in raw:
            numerator, denominator = raw.split("/", 1)
            denominator_value = float(denominator)
            return float(numerator) / denominator_value if denominator_value else None
        return float(raw)
    except ValueError:
        return None


def _subtitle_duration(path: Path) -> float | None:
    text = path.read_text(encoding="utf-8-sig")
    ends: list[float] = []
    for line in text.splitlines():
        if "-->" not in line:
            continue
        match = _TIMESTAMP.search(line.split("-->", 1)[1])
        if match:
            ends.append(
                int(match["h"]) * 3600
                + int(match["m"]) * 60
                + int(match["s"])
                + int(match["ms"]) / 1000
            )
    return max(ends) if ends else None


def _technical_details(result: Mapping[str, Any]) -> dict[str, Any]:
    streams = [row for row in result.get("streams", []) if isinstance(row, Mapping)]
    video = next((row for row in streams if row.get("codec_type") == "video"), {})
    audio = next((row for row in streams if row.get("codec_type") == "audio"), {})
    format_row = result.get("format")
    duration = _number(format_row.get("duration")) if isinstance(format_row, Mapping) else None
    if duration is None:
        duration = next(
            (_number(row.get("duration")) for row in streams if _number(row.get("duration")) is not None),
            None,
        )
    width = video.get("width")
    height = video.get("height")
    return {
        "duration_seconds": duration,
        "video_codec": video.get("codec_name"),
        "audio_codec": audio.get("codec_name"),
        "width": width,
        "height": height,
        "resolution": f"{width}×{height}" if width and height else None,
        "frame_rate": _rate(video.get("avg_frame_rate") or video.get("r_frame_rate")),
        "channels": audio.get("channels"),
        "channel_layout": audio.get("channel_layout"),
        "sample_rate": int(audio["sample_rate"]) if str(audio.get("sample_rate", "")).isdigit() else None,
    }


def _parity(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
    left_duration = left.get("duration_seconds")
    right_duration = right.get("duration_seconds")
    if left_duration is None or right_duration is None:
        return {
            "left": left["path"], "right": right["path"], "status": "NOT_VERIFIED",
            "delta_seconds": None, "tolerance_seconds": None,
        }
    delta = abs(float(left_duration) - float(right_duration))
    tolerance = max(1.0, max(float(left_duration), float(right_duration)) * 0.02)
    return {
        "left": left["path"], "right": right["path"],
        "status": "PASS" if delta <= tolerance else "FAIL",
        "delta_seconds": delta, "tolerance_seconds": tolerance,
    }


def summary_media_review(
    root: Path,
    *,
    ffprobe_exe: str | None = None,
    probe: Probe = probe_media,
) -> dict[str, Any]:
    """Inspect delivery media and compare narration, subtitle and video durations."""
    assets: list[dict[str, Any]] = []
    for inventory_row in summary_delivery_inventory(root):
        row = dict(inventory_row)
        row.update({
            "technical_status": "NOT_VERIFIED",
            "video_codec": None, "audio_codec": None, "width": None, "height": None,
            "resolution": None, "frame_rate": None, "channels": None,
            "channel_layout": None, "sample_rate": None, "probe_error": None,
        })
        path = root / row["path"]
        if row["kind"] == "SUBTITLE":
            try:
                row["duration_seconds"] = _subtitle_duration(path)
                row["technical_status"] = "PASS" if row["duration_seconds"] is not None else "FAIL"
            except (OSError, UnicodeError) as exc:
                row["technical_status"] = "FAIL"
                row["probe_error"] = str(exc)
        else:
            try:
                details = _technical_details(probe(path, ffprobe_exe or get_ffprobe_exe()))
            except (OSError, RuntimeError, ValueError) as exc:
                row["technical_status"] = "FAIL"
                row["probe_error"] = str(exc)
            else:
                row.update(details)
                row["technical_status"] = "PASS"
        assets.append(row)

    narration = [row for row in assets if row["kind"] == "AUDIO"]
    subtitles = [row for row in assets if row["kind"] == "SUBTITLE"]
    videos = [row for row in assets if row["kind"] == "VIDEO"]
    parity: list[dict[str, Any]] = []
    for audio in narration:
        parity.extend(_parity(audio, subtitle) for subtitle in subtitles)
        parity.extend(_parity(audio, video) for video in videos)
    for subtitle in subtitles:
        parity.extend(_parity(subtitle, video) for video in videos)
    statuses = [row["technical_status"] for row in assets] + [row["status"] for row in parity]
    status = "FAIL" if "FAIL" in statuses else "PASS" if statuses and all(value == "PASS" for value in statuses) else "NOT_VERIFIED"
    return {"status": status, "assets": assets, "parity": parity}


__all__ = ["summary_media_review"]
