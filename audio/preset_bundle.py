"""Validate a story preset and optionally export a reproducible, independent ZIP."""

import argparse
import hashlib
import io
import json
import re
import unicodedata
from pathlib import Path
from zipfile import ZipFile, ZipInfo

REQUIRED = "manifest character_voices abbreviation_map pronunciation_map bgm_config render_defaults".split()
OPTIONAL = "series_profile character_aliases visual_profile".split()


def normalize_render_defaults(data):
    cfg = {
        "version": 1,
        "bgm_strategy": "rules",
        "local_model_target": "auto",
        "crossfade": 0,
        **data,
    }
    if type(cfg["version"]) is not int or cfg["version"] != 1:
        raise ValueError("Invalid render_defaults version")
    if cfg["bgm_strategy"] not in ("zones", "rules"):
        raise ValueError("Invalid bgm_strategy")
    if "mode" in cfg and cfg["mode"] not in ("standard", "turbo", "v3turbo", "v4"):
        raise ValueError("Invalid mode")
    target = cfg["local_model_target"]
    if (
        not isinstance(target, str)
        or not re.fullmatch(r"[\w-][\w. -]*", target)
        or target != target.strip()
    ):
        raise ValueError("Invalid local_model_target")
    cfg.setdefault(
        "fallback", "" if cfg["bgm_strategy"] == "zones" else "narration.mp3"
    )
    cfg.setdefault("fallback_gain", cfg.get("gain"))
    if not isinstance(cfg["fallback"], str) or not re.fullmatch(
        r"(?:[\w-]+\.mp3)?", cfg["fallback"]
    ):
        raise ValueError("Invalid fallback")
    for key, low, high in (
        ("speed", -99, 100),
        ("min_seconds", 0, 3600),
        ("gain", -100, 0),
        ("ambient_gain", -100, 0),
        ("fallback_gain", -100, 0),
        ("crossfade", 0, 60),
    ):
        value = cfg.get(key)
        if type(value) not in (float, int) or not low <= value <= high:
            raise ValueError("Invalid " + key)
    for key in ("rules", "ambient"):
        if not isinstance(cfg.get(key), dict) or not all(
            isinstance(v, str) for v in cfg[key].values()
        ):
            raise ValueError("Invalid " + key)
    return cfg


def check(condition, message):
    if not condition:
        raise ValueError(message)


def unique(pairs):
    obj = dict(pairs)
    check(len(obj) == len(pairs), "Duplicate JSON key")
    return obj


def read_object(raw):
    obj = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique)
    check(isinstance(obj, dict), "Expected JSON object")
    return obj


def strings(obj):
    return isinstance(obj, dict) and all(
        k.strip() and isinstance(v, str) and v.strip() for k, v in obj.items()
    )


def validate(folder, content=None):
    folder = Path(folder)
    check(re.fullmatch("[a-z0-9][a-z0-9_-]*", folder.name), "Invalid profile_id")
    files = {}
    data = {}
    allowed = {key + ".json" for key in REQUIRED + OPTIONAL} | {"bgm"}
    check(all(p.name in allowed for p in folder.iterdir()), "Unsupported preset file")
    for key in REQUIRED + OPTIONAL:
        path = folder / (key + ".json")
        if key in OPTIONAL and not path.exists():
            continue
        check(path.is_file() and not path.is_symlink(), path.name)
        files[path.name] = path.read_bytes()
        data[key] = read_object(files[path.name])
    manifest = data["manifest"]
    check(
        manifest.get("profile_id") == folder.name
        and isinstance(manifest.get("name"), str)
        and manifest["name"].strip(),
        "Invalid manifest",
    )
    check(
        manifest.get("bgm_dir") == "bgm"
        and manifest.get("bgm_config") == "bgm_config.json"
        and strings(manifest.get("voices", {})),
        "Invalid manifest paths/voices",
    )
    voices = data["character_voices"]
    for name, pair in voices.items():
        check(
            name.strip()
            and isinstance(pair, list)
            and len(pair) == 2
            and pair[0] in ("male", "female", "narrator")
            and type(pair[1]) is int
            and -99 <= pair[1] <= 100,
            "Invalid voice: " + name,
        )
    aliases = data.get("character_aliases", {})
    check(
        strings(aliases) and all(v in voices for v in aliases.values()),
        "Invalid alias target",
    )
    names = [s.strip().casefold() for s in [*voices, *aliases, "narrator"]]
    check(len(names) == len(set(names)), "Conflicting names/aliases")
    a, p = data["abbreviation_map"], data["pronunciation_map"]
    check(
        strings(a) and strings(p) and all(a[k] == p[k] for k in a.keys() & p.keys()),
        "Invalid or conflicting pronunciation",
    )
    cfg = normalize_render_defaults(data["render_defaults"])
    check(
        strings(cfg.get("rules")) and strings(cfg.get("ambient")), "Invalid sound rules"
    )
    tracks = {"intro", "outro", "narration", *cfg["rules"], *cfg["ambient"].values()}
    check(all(re.fullmatch("[a-zA-Z0-9_-]+", t) for t in tracks), "Invalid track")
    if cfg.get("bgm_strategy") == "zones":
        config = data["bgm_config"]
        clips = [config.get(key) for key in ("intro_clip", "outro_clip")]
        clips.extend(config.get("env_ambience_map", {}).values())
        tracks = set()
        for clip in clips:
            if clip is not None:
                check(
                    isinstance(clip, dict)
                    and isinstance(clip.get("file"), str)
                    and re.fullmatch(r"[\w-]+\.mp3", clip["file"]),
                    "Invalid zone clip",
                )
                tracks.add(clip["file"][:-4])
    if cfg["fallback"]:
        tracks.add(cfg["fallback"][:-4])
    bgm = folder / "bgm"
    check(
        not bgm.is_symlink() and bgm.resolve().parent == folder.resolve(),
        "Invalid bgm directory",
    )
    if bgm.exists():
        check(
            bgm.is_dir() and all(p.suffix == ".mp3" for p in bgm.iterdir()),
            "Unsupported BGM file",
        )
    for path in sorted(bgm.glob("*.mp3")):
        check(
            not path.is_symlink()
            and path.is_file()
            and path.stat().st_size
            and re.fullmatch(r"[\w-]+\.mp3", path.name),
            "Invalid audio file",
        )
        files["bgm/" + path.name] = path.read_bytes()
    zones = data["bgm_config"].get("zone_bgm")
    check(isinstance(zones, dict), "Invalid zone_bgm")
    for zone in zones.values():
        check(
            isinstance(zone, dict)
            and isinstance(zone.get("file"), str)
            and "bgm/" + zone["file"] in files,
            "Missing zone BGM",
        )
        gain = zone.get("gain_db", -18)
        check(
            type(gain) in (float, int)
            and -100 <= gain <= 0
            and type(zone.get("loop", True)) is bool,
            "Invalid zone audio",
        )
    series = data.get("series_profile", {})
    version = series.get("version", "1.0.0")
    check(
        isinstance(version, str) and re.fullmatch(r"\d+\.\d+\.\d+", version),
        "Invalid version",
    )
    if series:
        check(
            series.get("profile_id") == folder.name and "version" in series,
            "Invalid series_profile",
        )
    missing = sorted(t for t in tracks if "bgm/" + t + ".mp3" not in files)
    speakers = set()
    if content is not None:
        rows = content.get("script")
        check(
            isinstance(rows, list) and bool(rows),
            "Canonical content requires nonempty script",
        )
        ids = set()
        for row in rows:
            check(
                isinstance(row, dict)
                and set(row) == {"utterance_id", "speaker", "text", "zone"},
                "Invalid script row",
            )
            for key in ("utterance_id", "speaker", "text"):
                v = row[key]
                check(
                    isinstance(v, str)
                    and bool(v)
                    and v == v.strip()
                    and unicodedata.normalize("NFC", v) == v
                    and not any(c in v for c in "\r\n\u0085\u2028\u2029\x00"),
                    "Invalid script " + key,
                )
            check(
                not re.search(
                    r"\[(?:RATE|PAUSE|SILENCE|SFX|MUSIC|BGM(?:_DB)?|NARRATOR|MALE|FEMALE|VI|EN)(?:[=\]])",
                    row["text"],
                    re.I,
                ),
                "Script contains renderer control tags",
            )
            uid = row["utterance_id"].casefold()
            check(uid not in ids, "Duplicate utterance_id")
            ids.add(uid)
            check(
                row["zone"]
                in (
                    "GREETING",
                    "OPENING",
                    "INTRODUCTION",
                    "DEVELOPMENT",
                    "CLIMAX",
                    "FALLING",
                    "ENDING",
                    "FAREWELL",
                ),
                "Invalid script zone",
            )
        speakers = {row["speaker"] for row in rows} - {"narrator", *voices, *aliases}
    report = dict(
        profile_id=folder.name,
        version=version,
        missing_tracks=missing,
        unmapped_speakers=sorted(speakers),
        status="WARN" if missing or speakers else "PASS",
    )
    return files, report


def bundle(folder, content=None, expected_sha256=None):
    files, report = validate(folder, content)
    stream = io.BytesIO()
    with ZipFile(stream, "w") as archive:
        archive.writestr(ZipInfo(report["profile_id"] + "/bgm/"), b"")
        for name, raw in sorted(files.items()):
            archive.writestr(ZipInfo(report["profile_id"] + "/" + name), raw)
    raw = stream.getvalue()
    with ZipFile(io.BytesIO(raw)) as archive:
        check(archive.testzip() is None, "Preset CRC error")
    report["sha256"] = hashlib.sha256(raw).hexdigest()
    if expected_sha256 is not None:
        check(report["sha256"] == expected_sha256, "Preset SHA-256 mismatch")
    return raw, report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--content", type=Path)
    parser.add_argument("--expected-sha256")
    parser.add_argument("--export", type=Path)
    args = parser.parse_args()
    content = read_object(args.content.read_bytes()) if args.content else None
    raw, report = bundle(args.folder, content, args.expected_sha256)
    if args.export:
        args.export.mkdir(parents=True, exist_ok=True)
        target = args.export / ("profile_" + args.folder.name + ".zip")
        receipt = args.export / "profile_validation.json"
        check(not receipt.exists(), "Report already exists")
        with target.open("xb") as out:
            out.write(raw)
        with receipt.open("x", encoding="utf-8") as out:
            json.dump(report, out, ensure_ascii=False, indent=2)
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
