"""Optional story-specific audio settings next to a profile manifest."""
import json
import re
from dataclasses import replace
from pathlib import Path

from audio.preset_bundle import normalize_render_defaults


def rule_settings(defaults):
    return {} if defaults and defaults.get("bgm_strategy") == "zones" else defaults


def read_map(folder, name):
    if not folder:
        return {}
    try:
        data = json.loads((Path(folder) / (name + ".json")).read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict):
            return {}
        if name == "render_defaults":
            return normalize_render_defaults(data)
        return data
    except (OSError, ValueError):
        return {}


def resolve_voice(name, names, aliases):
    target = aliases.get(name, name)
    pair = names.get(target) if isinstance(target, str) else None
    if (isinstance(pair, list) and len(pair) == 2 and pair[0] in ("male", "female", "narrator")
            and type(pair[1]) is int and -99 <= pair[1] <= 100):
        return pair
    return None


def summary_lines(content, narration, folder):
    rows = content.get("script")
    if not isinstance(rows, list) or not rows or not all(
        isinstance(r, dict) and isinstance(r.get("text"), str)
        and isinstance(r.get("speaker"), str) for r in rows
    ):
        return "", ["Thiếu dữ liệu người nói. Giữ bản đọc gốc."]
    if " ".join(r["text"] for r in rows).split() != narration.split():
        return "", ["Lời thoại khác narration.txt. Giữ bản đọc gốc."]
    names = read_map(folder, "character_voices")
    aliases = read_map(folder, "character_aliases")
    lines, warnings = [], []
    for row in rows:
        name = row["speaker"].strip()
        body = row["text"].strip()
        voice = resolve_voice(name, names, aliases) if name != "narrator" else None
        if not voice and name != "narrator":
            warnings.append(f"Chưa có giọng cho {name}. Dùng người kể.")
        role, delta = voice or ("narrator", 0)
        prefix, sep, rest = body.partition(":")
        if voice and sep and rest.strip() and aliases.get(prefix.strip(), prefix.strip()) == aliases.get(name, name):
            body = rest.strip()
        for line in body.splitlines():
            if line.strip():
                lines.append(f"[{role.upper()}][RATE={delta:+d}%][VI] {line.strip()}")
    return "\n".join(lines), list(dict.fromkeys(warnings))


def spoken_segments(segments, folder, abbreviations):
    if not rule_settings(read_map(folder, "render_defaults")):
        return segments
    from audio.adapters.edge_tts import apply_abbreviation_mapping

    names = read_map(folder, "character_voices")
    aliases = read_map(folder, "character_aliases")
    words = {**read_map(folder, "abbreviation_map"), **read_map(folder, "pronunciation_map"), **abbreviations}
    result = []
    for original in segments:
        seg = replace(original)
        result.append(seg)
        if seg.lang != "vi" or not seg.text:
            continue
        name, sep, line = seg.text.partition(":")
        pair = resolve_voice(name.strip(), names, aliases)
        if not getattr(seg, "speaker_resolved", False) and sep and pair and line.strip():
            role, delta = pair
            seg.voice = role
            seg.text = line.strip()
            if re.fullmatch(r"[+-]?\d+%", seg.rate):
                seg.rate = f"{max(-99, min(100, int(seg.rate[:-1]) + delta)):+d}%"
        seg.text = apply_abbreviation_mapping(seg.text, words)
        seg.text = re.sub(r"(?i)\b(kiếp nạn thứ) (\d{1,2})\b",
                          lambda m: m[1] + " " + ordinal(int(m[2])), seg.text)
    return result


def ordinal(number):
    digits = "không một hai ba tư năm sáu bảy tám chín".split()
    tens, unit = divmod(number, 10)
    if not tens:
        return "nhất" if unit == 1 else digits[unit]
    head = "mười" if tens == 1 else ("bốn" if tens == 4 else digits[tens]) + " mươi"
    if not unit:
        return head
    return head + " " + {1: "một" if tens == 1 else "mốt", 5: "lăm"}.get(unit, digits[unit])


class Soundtrack:
    def __init__(self, settings, folder):
        self.settings = rule_settings(settings)
        self.folder = folder
        self.current = None
        self.elapsed = 0.0

    def apply(self, seg, seconds):
        cfg = self.settings
        if not cfg:
            return
        manual = seg.bgm and not seg.automatic_bgm
        bookend = seg.zone in ("greeting", "farewell") and seg.zone_track
        if seg.bgm_disabled or manual or (bookend and (self.folder / bookend).is_file()):
            self.current = None
            return
        if self.current is None or self.elapsed >= cfg["min_seconds"]:
            text = seg.text.casefold()
            mood = next((key for key, terms in cfg["rules"].items()
                         if any(term in text for term in terms.split("|"))), "")
            if mood != self.current:
                self.current = mood
                self.elapsed = 0.0
        self.elapsed += seconds
        fallback_gain = cfg.get("fallback_gain", cfg["gain"])
        candidates = [
            (self.current + ".mp3" if self.current else None, cfg["gain"]),
            (seg.zone_track, seg.bgm_gain_db),
            (seg.fallback_bgm, fallback_gain),
            (cfg.get("fallback", "narration.mp3"), fallback_gain),
        ]
        seg.bgm = None
        for filename, gain in candidates:
            if filename and (self.folder / filename).is_file():
                seg.bgm = filename
                if not seg.explicit_bgm_gain and (seg.automatic_bgm or seg.bgm_gain_db is None):
                    seg.bgm_gain_db = gain
                break
        ambient = cfg["ambient"].get(self.current)
        if ambient and not seg.ambience and (self.folder / (ambient + ".mp3")).is_file():
            seg.ambience = ambient + ".mp3"
            seg.ambience_gain_db = cfg["ambient_gain"]
