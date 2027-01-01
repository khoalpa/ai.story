"""Project canonical SUMMARY script into renderer plain text without editing the package."""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path
from typing import Any, Mapping

from audio.raw_to_plain_script import build_min_header

ZONE_LABELS = dict(zip(
    ("GREETING", "OPENING", "INTRODUCTION", "DEVELOPMENT", "CLIMAX", "FALLING", "ENDING", "FAREWELL"),
    ("LỜI CHÀO", "MỞ TRUYỆN", "GIỚI THIỆU", "TRIỂN KHAI", "CAO TRÀO", "HẠ MÀN", "KẾT TRUYỆN", "TẠM BIỆT"),
))
_CONTROL = re.compile(r"\[(?:RATE|PAUSE|SILENCE|SFX|MUSIC|BGM(?:_DB)?|NARRATOR|MALE|FEMALE|VI|EN)(?:[=\]])", re.I)


def canonical_summary_rows(content: Mapping[str, Any], narration: str) -> list[dict[str, Any]] | None:
    """Return rows or legacy fallback; never silently downgrade a new malformed package."""
    if content.get("package_type") != "SUMMARY":
        return None
    if "script" not in content:
        if content.get("schema_version") == "1.0.0":
            return None
        raise ValueError("SUMMARY content.json thiếu script canonical")
    rows = content["script"]
    if not isinstance(rows, list) or not rows:
        raise ValueError("SUMMARY script phải là array không rỗng")
    seen: set[str] = set()
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"utterance_id", "speaker", "text", "zone"}:
            raise ValueError("SUMMARY script: fields không hợp lệ")
        for key in ("utterance_id", "speaker", "text"):
            text = row[key]
            if (not isinstance(text, str) or not text or text != text.strip()
                    or text != unicodedata.normalize("NFC", text)
                    or any(c in text for c in "\r\n\u0085\u2028\u2029\x00")):
                raise ValueError(f"SUMMARY script: {key} không hợp lệ")
        uid = row["utterance_id"].casefold()
        if uid in seen or not isinstance(row["zone"], str) or row["zone"] not in ZONE_LABELS or _CONTROL.search(row["text"]):
            raise ValueError("SUMMARY script: ID, zone hoặc thẻ TTS không hợp lệ")
        seen.add(uid)
    if "\n".join(row["text"] for row in rows) != narration:
        raise ValueError("SUMMARY script không khớp exact narration.txt")
    return rows


def read_character_voices(profile_root: str, selected: str) -> dict[str, Any]:
    if not profile_root or not selected:
        return {}
    if not re.fullmatch(r"[A-Za-z0-9_-]+", selected):
        raise ValueError("Profile ID không hợp lệ")
    base = Path(profile_root).expanduser().resolve()
    folder = (base / selected).resolve()
    if folder.parent != base:
        raise ValueError("Profile path không hợp lệ")
    path = folder / "character_voices.json"
    if not path.is_file():
        return {}
    voices = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(voices, dict):
        raise ValueError("character_voices.json phải là object")
    for name, mapping in voices.items():
        if (not name.strip() or not isinstance(mapping, list) or len(mapping) != 2
                or mapping[0] not in ("male", "female", "narrator")
                or type(mapping[1]) is not int or not -99 <= mapping[1] <= 100):
            raise ValueError(f"Character voice không hợp lệ: {name}")
    return voices


def render_summary_rows(rows: list[dict[str, Any]], title: str, voices: Mapping[str, Any]) -> tuple[str, list[str]]:
    lines = [build_min_header(title)]
    previous = None
    missing = set()
    for row in rows:
        zone = row["zone"]
        if zone != previous:
            lines.append(f"// {ZONE_LABELS[zone]}")
            previous = zone
        speaker = row["speaker"]
        if speaker != "narrator" and speaker not in voices:
            missing.add(speaker)
        voice, delta = voices.get(speaker, ["narrator", 0]) if speaker != "narrator" else ("narrator", 0)
        # Apply character delta once; master/role speed remain mixer settings.
        rate = f"[RATE={delta:+d}%]" if delta else ""
        lines.append(f"[{voice.upper()}]{rate}[VI] {row['text']}")
    warnings = [f"Profile thiếu vai {speaker}; dùng narrator." for speaker in sorted(missing)]
    return "\n".join(lines) + "\n", warnings
