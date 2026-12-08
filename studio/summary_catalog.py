"""Read-only catalog scanning for canonical Summary packages."""

from __future__ import annotations

import hashlib
import json
import unicodedata
import zipfile
from pathlib import Path
from typing import Any, Iterable, Mapping

from studio.summary_schema import validate_summary_document

EXCLUDED_PARTS = {".ai_summary_backups", "__pycache__", "build", "dist", "tmp", "temp", "cache"}


def _normalized(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value).casefold()
    plain = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join("".join(ch if ch.isalnum() else " " for ch in plain).split())


def _excluded(path: Path, root: Path) -> bool:
    parts = path.resolve().relative_to(root.resolve()).parts
    return any(part.startswith(".") or part.casefold() in EXCLUDED_PARTS for part in parts)


def _candidates(root: Path, recursive: bool) -> Iterable[Path]:
    iterator = root.rglob("*") if recursive else root.glob("*")
    for path in iterator:
        if _excluded(path, root):
            continue
        if path.is_dir() and (path / "summary.json").is_file():
            yield path
        elif path.is_file() and path.suffix.casefold() == ".zip" and "summary" in path.name.casefold():
            yield path


def _read(path: Path) -> tuple[bytes, dict[str, Any] | None, dict[str, Any] | None]:
    if path.is_dir():
        raw = (path / "summary.json").read_bytes()
        manifest_path = path / "summary_manifest.json"
        stage_path = path / "summary_stage.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else None
        stage = json.loads(stage_path.read_text(encoding="utf-8")) if stage_path.is_file() else None
        return raw, manifest, stage
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        if "summary.json" not in names:
            raise ValueError("ZIP thiếu summary.json ở thư mục gốc")
        manifest = json.loads(archive.read("summary_manifest.json")) if "summary_manifest.json" in names else None
        stage = json.loads(archive.read("summary_stage.json")) if "summary_stage.json" in names else None
        return archive.read("summary.json"), manifest, stage


def scan_summary_catalog(root: Path, *, recursive: bool = False) -> dict[str, Any]:
    """Group exact canonical summaries and report duplicate source/title signals."""
    root = root.expanduser().resolve()
    if not root.is_dir():
        raise ValueError(f"Thư mục không tồn tại: {root}")
    grouped: dict[str, dict[str, Any]] = {}
    invalid: list[dict[str, str]] = []
    for path in sorted(set(_candidates(root, recursive)), key=lambda item: str(item).casefold()):
        relative = path.resolve().relative_to(root).as_posix()
        try:
            raw, manifest, stage = _read(path)
            document = json.loads(raw.decode("utf-8"))
            errors = validate_summary_document(document)
            if errors:
                raise ValueError("; ".join(errors))
            digest = hashlib.sha256(raw).hexdigest()
            meta = document.get("meta") if isinstance(document.get("meta"), Mapping) else {}
            sources = document.get("sources") if isinstance(document.get("sources"), list) else []
            source_hashes = sorted({
                str(row.get("sha256")) for row in sources
                if isinstance(row, Mapping) and isinstance(row.get("sha256"), str) and row.get("sha256")
            })
            entry = grouped.setdefault(digest, {
                "catalog_id": f"summary-{digest[:16]}",
                "summary_sha256": digest,
                "title": str(meta.get("title") or ""),
                "normalized_title": _normalized(str(meta.get("title") or "")),
                "output_type": meta.get("output_type"),
                "language": meta.get("language"),
                "source_sha256": source_hashes,
                "variants": [],
            })
            entry["variants"].append({
                "path": relative,
                "kind": "directory" if path.is_dir() else "zip",
                "stage": stage.get("stage") if isinstance(stage, Mapping) else None,
                "status": manifest.get("status") if isinstance(manifest, Mapping) else None,
                "prompt_version": manifest.get("prompt_version") if isinstance(manifest, Mapping) else document.get("prompt_version"),
            })
        except (OSError, UnicodeError, ValueError, json.JSONDecodeError, zipfile.BadZipFile) as exc:
            invalid.append({"path": relative, "reason": str(exc)})
    entries = sorted(grouped.values(), key=lambda row: row["title"].casefold())
    duplicates: list[dict[str, Any]] = []
    for kind, key_name in (("SAME_NORMALIZED_TITLE", "normalized_title"), ("SAME_SOURCE", "source_sha256")):
        groups: dict[str, list[str]] = {}
        for entry in entries:
            values = entry[key_name] if isinstance(entry[key_name], list) else [entry[key_name]]
            for value in values:
                if value:
                    groups.setdefault(str(value), []).append(entry["catalog_id"])
        duplicates.extend(
            {"kind": kind, "key": key, "summary_ids": ids}
            for key, ids in groups.items() if len(set(ids)) > 1
        )
    return {
        "summary_catalog_version": "1.0",
        "source": {"root_label": root.name, "recursive": recursive},
        "summary": {
            "summary_count": len(entries),
            "package_variant_count": sum(len(row["variants"]) for row in entries),
            "invalid_source_count": len(invalid),
            "duplicate_group_count": len(duplicates),
        },
        "summaries": entries,
        "invalid_sources": invalid,
        "duplicate_groups": duplicates,
    }


def summary_catalog_bytes(catalog: Mapping[str, Any]) -> bytes:
    return (json.dumps(catalog, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")


__all__ = ["scan_summary_catalog", "summary_catalog_bytes"]
