"""Read and check the unified Story and Summary package format."""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
import zipfile
from copy import deepcopy
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from typing import Mapping

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError
from PIL import Image

from studio.artifact_validation import strict_json_bytes
from studio.prompt_contract import canonical_prompt_path


@lru_cache(maxsize=8)
def schema_registry(raw: bytes) -> dict:
    text = raw.decode("utf-8-sig").replace("\r\n", "\n")
    _, marker, rest = text.partition("\nBEGIN_CANONICAL_SCHEMAS\n")
    block, end, _ = rest.partition("\nEND_CANONICAL_SCHEMAS")
    if not marker or not end:
        raise ValueError("Canonical schema block is missing")
    schemas = strict_json_bytes(block.encode("utf-8"))
    if not isinstance(schemas, dict):
        raise ValueError("Canonical schema block must contain an object")
    for name, schema in schemas.items():
        if not isinstance(schema, dict):
            raise ValueError(f"Canonical schema {name} must be an object")
        try:
            Draft202012Validator.check_schema(schema)
        except SchemaError as exc:
            raise ValueError(f"Invalid canonical schema {name}: {exc.message}") from exc
    return dict(schemas)


def manifest_errors(members: Mapping[str, bytes], manifest: Mapping[str, object]) -> list[str]:
    rows = manifest.get("entries")
    if not isinstance(rows, list):
        return ["manifest.json: entries must be an array"]
    seen = set()
    errors = []
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("path"), str):
            errors.append("manifest.json: invalid entry")
            continue
        name = row["path"]
        raw = members.get(name)
        if name in seen or name == "manifest.json" or raw is None:
            errors.append(f"manifest.json: unexpected or duplicate entry {name}")
        elif type(row.get("size")) is not int or row["size"] != len(raw) or row.get("sha256") != hashlib.sha256(raw).hexdigest():
            errors.append(f"manifest.json: size or digest mismatch for {name}")
        seen.add(name)
    if seen != set(members) - {"manifest.json"}:
        errors.append("manifest.json: payload file set differs from entries")
    return errors


VERSION_FIELDS = ("schema_version", "contract_version", "prompt_version")
HISTORICAL_SUMMARY_VERSIONS = {*(f"1.0.{patch}" for patch in range(10)), "1.1.0", "1.1.1", "1.1.2", "1.1.3"}
# Hash of the historical Summary registry with prompt_version constants cleared.
HISTORICAL_SUMMARY_SCHEMA_SHA256 = "b691fcff34ed642e4b4dbeace117210eefc9f7604026440bcb7b8b0e1a936ff1"


def prompt_schema_registry(raw: bytes, kind: str) -> dict:
    schemas = schema_registry(raw)
    required = {
        "package.json", f"content_{kind}.json", "source_map.json", "series_anchor.json",
        "visual_plan.json", "image_prompts.json", "video_prompts.json", "render_plan.json",
        "validation_report.json", "manifest.json", "media_review.json",
    }
    missing = required - schemas.keys()
    if missing:
        raise ValueError("Missing canonical schemas: " + ", ".join(sorted(missing)))
    properties = schemas["package.json"].get("properties", {})
    for field in VERSION_FIELDS:
        if not isinstance(properties.get(field, {}).get("const"), str):
            raise ValueError(f"package.json schema must declare {field}")
    consumers = {
        "package.json": {*VERSION_FIELDS, "stage", "status", "package_type", "parent_package_sha256"},
        "manifest.json": {"schema_version", "prompt_version", "entries"},
        "render_plan.json": {"assets", "visual_plan_sha256"},
        "image_prompts.json": {"assets"},
        "media_review.json": {"assets"},
        "validation_report.json": {"stage", "status", "checks"},
        "visual_plan.json": {"narration_sha256"},
    }
    for name, fields in consumers.items():
        missing_fields = fields - set(schemas[name].get("required", []))
        if missing_fields:
            raise ValueError(f"{name} schema must require {', '.join(sorted(missing_fields))}")
    if not Draft202012Validator(properties["package_type"]).is_valid(kind):
        raise ValueError(f"package.json schema does not accept {kind}")
    stage_schema = Draft202012Validator(properties["stage"])
    if not all(stage_schema.is_valid(stage) for stage in (1, 2, 3)) or stage_schema.is_valid(4):
        raise ValueError("package.json schema must support Stage 1 through Stage 3")
    return schemas


def package_schemas(package: dict, kind: str, *, active_only: bool = False) -> dict:
    if package.get("package_type") != kind or kind not in {"STORY", "SUMMARY"}:
        raise ValueError(f"package.json: expected {kind}")
    from studio.summary_prompt_contract import current_summary_prompt_path

    path = canonical_prompt_path() if kind == "STORY" else current_summary_prompt_path()
    schemas = prompt_schema_registry(path.read_bytes(), kind)
    properties = schemas["package.json"]["properties"]
    expected = tuple(properties[field]["const"] for field in VERSION_FIELDS)
    actual = tuple(package.get(field) for field in VERSION_FIELDS)
    if actual == expected:
        return schemas

    version = actual[-1]
    if (not active_only and kind == "SUMMARY"
            and version in ("1.1.4", "1.1.5", "1.1.6")):
        archived = path.with_name(f"summary_prompt_v{version}.txt")
        if archived.is_file():
            registry = prompt_schema_registry(archived.read_bytes(), kind)
            archived_properties = registry["package.json"]["properties"]
            if actual == tuple(archived_properties[field]["const"] for field in VERSION_FIELDS):
                return registry
    if (not active_only and kind == "SUMMARY"
            and isinstance(version, str) and version in HISTORICAL_SUMMARY_VERSIONS):
        # Historical payloads must use the pinned pre-1.1.4 schema, never the latest schema.
        legacy = path.with_name("summary_prompt_v1.1.3.txt")
        if not legacy.is_file():
            raise ValueError("Missing historical Summary schema: " + legacy.name)
        historical = deepcopy(prompt_schema_registry(legacy.read_bytes(), kind))
        legacy_properties = historical["package.json"]["properties"]
        if actual[:2] != tuple(legacy_properties[field]["const"] for field in VERSION_FIELDS[:2]):
            raise ValueError(f"package.json: unsupported historical SUMMARY schema/contract {actual[:2]!r}")
        version_fields = [
            field for schema in historical.values()
            if "const" in (field := schema.get("properties", {}).get("prompt_version", {}))
        ]
        for field in version_fields:
            field["const"] = None
        encoded = json.dumps(historical, sort_keys=True, separators=(",", ":")).encode("utf-8")
        if hashlib.sha256(encoded).hexdigest() == HISTORICAL_SUMMARY_SCHEMA_SHA256:
            for field in version_fields:
                field["const"] = version
            return historical
    raise ValueError(f"package.json: unsupported {kind} versions {actual!r}; active contract expects {expected!r}")


def package_metadata(members: Mapping[str, bytes]) -> dict:
    package = strict_json_bytes(members.get("package.json", b"{}"))
    if not isinstance(package, dict):
        raise ValueError("package.json: expected a JSON object")
    return package


def inspect_unified(members: Mapping[str, bytes], kind: str) -> tuple[dict, list[str]]:
    try:
        metadata = package_metadata(members)
    except (ValueError, UnicodeError) as exc:
        return {}, [f"package.json: {exc}"]
    try:
        schemas = package_schemas(metadata, kind)
    except (OSError, ValueError) as exc:
        return metadata, [str(exc)]
    required = set(schemas) - {"content_STORY.json", "content_SUMMARY.json", "media_review.json"}
    required.update(("content.json", "narration.txt"))
    errors = [f"Missing {name}" for name in sorted(required - members.keys())]
    docs = {}
    for name in sorted(set(schemas) | {"content.json"}):
        if name not in members:
            continue
        schema_name = f"content_{kind}.json" if name == "content.json" else name
        try:
            doc = strict_json_bytes(members[name])
        except (ValueError, UnicodeError) as exc:
            errors.append(f"{name}: {exc}")
            continue
        issues = list(Draft202012Validator(schemas[schema_name]).iter_errors(doc))
        errors.extend(f"{name} {issue.json_path}: {issue.message}" for issue in issues)
        if not issues:
            docs[name] = doc
    package = docs.get("package.json", {})
    if package.get("package_type") != kind:
        errors.append(f"package.json: expected {kind}")
    stage = package.get("stage")
    if stage in (2, 3) and "media_review.json" not in docs:
        errors.append("Missing valid media_review.json")
    parent = package.get("parent_package_sha256")
    if (stage == 1 and parent is not None) or (stage in (2, 3) and (
        not isinstance(parent, str) or len(parent) != 64 or any(c not in "0123456789abcdef" for c in parent)
    )):
        errors.append("package.json: invalid parent digest for stage")
    report = docs.get("validation_report.json", {})
    if report and (report["stage"], report["status"]) != (stage, package.get("status")):
        errors.append("validation_report.json: stage or status differs from package.json")
    if kind == "SUMMARY" and package.get("status") == "COMPLETE" and report.get("remaining_work"):
        errors.append("validation_report.json: COMPLETE requires empty remaining_work")
    checks = report.get("checks", [])
    assets = docs.get("render_plan.json", {}).get("assets", [])
    if kind == "SUMMARY" and "content.json" in docs:
        script = docs["content.json"].get("script")
        if isinstance(script, list):
            seen_ids: set[str] = set()
            for row in script:
                uid = unicodedata.normalize("NFC", row["utterance_id"]).casefold()
                if uid in seen_ids:
                    errors.append("SCRIPT: duplicate utterance_id")
                seen_ids.add(uid)
                for key in ("utterance_id", "speaker", "text"):
                    value = row[key]
                    if (not value.strip() or value != value.strip()
                            or unicodedata.normalize("NFC", value) != value
                            or any(c in value for c in "\r\n\u0085\u2028\u2029\x00")):
                        errors.append(f"SCRIPT: invalid {key}")
                if re.search(r"\[(?:RATE|PAUSE|SILENCE|SFX|MUSIC|BGM(?:_DB)?|NARRATOR|MALE|FEMALE|VI|EN)(?:[=\]])", row["text"], re.I):
                    errors.append("SCRIPT: renderer control tag in canonical text")
            if "\n".join(row["text"] for row in script).encode("utf-8") != members.get("narration.txt"):
                errors.append("SCRIPT: narration.txt does not match canonical script")
        coverage = docs["content.json"].get("source_coverage_status")
        if coverage != "COMPLETE" and (
            package.get("status") == "COMPLETE"
            or any(check["id"] == "SOURCE_COVERAGE" and check["status"] == "PASS" for check in checks)
        ):
            errors.append("SOURCE_COVERAGE: content must declare COMPLETE coverage")
        if stage in (2, 3) and any(
            check["id"] in {"RIGHTS_LICENSE", "IMAGE_PROVENANCE"}
            and check.get("method") == "HUMAN_CONFIRMED" for check in checks
        ):
            attribution = members.get("attribution.txt", b"").decode("utf-8", errors="replace")
            if not any(term in attribution.casefold() for term in ("user", "người dùng", "conversation")):
                errors.append("HUMAN_CONFIRMED: missing user declaration in attribution.txt")
            for asset in assets:
                name = asset["output_path"]
                if asset["required"] and asset["orientation"] == ("landscape" if stage == 2 else "portrait"):
                    raw = members.get(name)
                    if raw is not None and (name not in attribution or hashlib.sha256(raw).hexdigest() not in attribution):
                        errors.append(f"HUMAN_CONFIRMED: missing SHA-bound attestation for {name}")
    errors.extend(manifest_errors(members, docs.get("manifest.json", {})))
    try:
        if not members.get("narration.txt", b"").decode("utf-8").strip():
            errors.append("narration.txt is empty")
    except UnicodeError:
        errors.append("narration.txt is not UTF-8")
    for source, target, field in (
        ("narration.txt", "visual_plan.json", "narration_sha256"),
        ("visual_plan.json", "render_plan.json", "visual_plan_sha256"),
    ):
        if source in members and target in docs and docs[target][field] != hashlib.sha256(members[source]).hexdigest():
            errors.append(f"{target}: {field} does not bind {source}")
    allowed = required | {"media_review.json", "attribution.txt"}
    queue = {}
    orientations = {}
    for asset in assets:
        orientation = asset["orientation"]
        name = asset["output_path"]
        if asset["asset_id"] in queue or name in orientations:
            errors.append(f"render_plan.json: duplicate asset ID or path for {name}")
        queue[asset["asset_id"]] = name
        orientations[name] = orientation
        if name != f"{orientation}/{asset['scene_id']}.png":
            errors.append(f"render_plan.json: invalid output path {name}")
        if stage == 3 or (stage == 2 and orientation == "landscape"):
            allowed.add(name)
            if package.get("status") == "COMPLETE" and asset["required"] and name not in members:
                errors.append(f"Missing required image {name}")
    prompts = docs.get("image_prompts.json", {}).get("assets", [])
    prompt_index = {item["asset_id"]: item for item in prompts}
    if len(prompt_index) != len(prompts):
        errors.append("image_prompts.json: duplicate asset ID")
    for asset in assets:
        item = prompt_index.get(asset["asset_id"])
        if asset["required"] and (
            item is None or not item.get("prompt")
            or any(item[field] != asset[field] for field in ("scene_id", "orientation"))
        ):
            errors.append(f"image_prompts.json: missing or mismatched prompt for {asset['asset_id']}")
        for reference in asset.get("reference_paths", []):
            if reference not in members:
                errors.append(f"Missing canonical reference {reference}")
    reviewed = set()
    for review in docs.get("media_review.json", {}).get("assets", []):
        asset_id = review["asset_id"]
        name = review["output_path"]
        raw = members.get(name)
        if (asset_id in reviewed or queue.get(asset_id) != name or raw is None
                or hashlib.sha256(raw).hexdigest() != review["output_sha256"]):
            errors.append(f"media_review.json: invalid asset binding for {asset_id}")
        reviewed.add(asset_id)
    if kind == "SUMMARY" and stage in (2, 3) and package.get("status") == "COMPLETE":
        for asset in assets:
            if asset["required"] and asset["output_path"] in allowed and asset["asset_id"] not in reviewed:
                errors.append(f"media_review.json: missing required review for {asset['asset_id']}")
    for name, raw in members.items():
        is_character = (
            package.get("reference_mode") == "IMAGE_REFERENCE"
            and name.startswith("characters/") and name.count("/") == 1
            and name.endswith(".png")
        )
        if name not in allowed and not is_character:
            errors.append(f"Unexpected member {name}")
        if name.endswith(".png"):
            try:
                with Image.open(BytesIO(raw)) as image:
                    if image.format != "PNG":
                        raise ValueError("not PNG")
                    image.load()
                    width, height = image.size
                    if (orientations.get(name) == "landscape" and width <= height
                            or orientations.get(name) == "portrait" and height <= width):
                        errors.append(f"Wrong image orientation {name}")
            except (OSError, ValueError, Image.DecompressionBombError):
                errors.append(f"Invalid PNG {name}")
    return dict(package), errors


def lineage_errors(
    members: Mapping[str, bytes], kind: str, parent_zip: bytes,
) -> list[str]:
    """Verify the immediate parent using its original archive bytes."""
    from studio.workflow_package import read_archive

    try:
        previous = read_archive(parent_zip)
        parent, errors = inspect_unified(previous, kind)
        child = package_metadata(members)
    except (ValueError, KeyError, zipfile.BadZipFile) as exc:
        return [f"Parent archive: {exc}"]
    if errors:
        return [f"Parent archive: {error}" for error in errors]
    if any(parent.get(field) != child.get(field) for field in VERSION_FIELDS):
        return ["Parent and child must use the same payload contract"]
    if parent["stage"] != child["stage"] - 1:
        return [f"Expected Stage {child['stage'] - 1} parent, found Stage {parent['stage']}"]
    errors = []
    if parent["status"] != "COMPLETE":
        errors.append(f"Stage {parent['stage']} is {parent['status']}; parent must be COMPLETE")
    if child["parent_package_sha256"] != hashlib.sha256(parent_zip).hexdigest():
        errors.append("Parent archive SHA-256 does not match package.json")
        return errors
    mutable = {"package.json", "manifest.json", "validation_report.json", "media_review.json"}
    # Summary Stage 3 appends portrait credits after the inherited landscape records.
    if kind == "SUMMARY" and child["stage"] == 3 and "attribution.txt" in previous:
        original = previous["attribution.txt"]
        credits = members.get("attribution.txt", b"")
        if credits.startswith(original) and (
            original.endswith(b"\n") or credits[len(original):].startswith((b"\n", b"\r\n"))
        ):
            mutable.add("attribution.txt")
    return errors + [
        f"Inherited bytes differ: {name}"
        for name in sorted(previous.keys() - mutable)
        if members.get(name) != previous[name]
    ]


def verify_story_capsule(stage1_zip: bytes, capsule_zip: bytes) -> str:
    """Return the locally verified asset ID before dispatching a Story job."""
    from studio.workflow_package import read_archive

    original = read_archive(stage1_zip)
    package, errors = inspect_unified(original, "STORY")
    if errors or package["stage"] != 1:
        raise ValueError("Invalid Story Stage 1: " + "; ".join(errors))
    files = read_archive(capsule_zip)
    lock = strict_json_bytes(files.get("job_lock.json", b"{}"))
    if not isinstance(lock, dict) or not isinstance(lock.get("asset_id"), str):
        raise ValueError("Capsule requires a valid job_lock.json and asset ID")
    asset_id = lock["asset_id"]
    plan = strict_json_bytes(original["render_plan.json"])
    prompts = strict_json_bytes(original["image_prompts.json"])
    job = next((item for item in plan["assets"] if item["asset_id"] == asset_id), None)
    prompt = next((item for item in prompts["assets"] if item["asset_id"] == asset_id), None)
    if job is None or prompt is None:
        raise ValueError(f"Capsule references unknown asset {asset_id}")
    expected = {
        "prompt.txt": prompt["prompt"].encode("utf-8"),
        "negative_prompt.txt": prompt["negative_prompt"].encode("utf-8"),
    }
    reference_locks = {}
    for path in job.get("reference_paths", []):
        name = f"references/{Path(path).name}"
        if name in expected:
            raise ValueError(f"Ambiguous capsule reference path {name}")
        expected[name] = original[path]
        reference_locks[path] = hashlib.sha256(original[path]).hexdigest()
    for name, raw in expected.items():
        if files.get(name) != raw:
            raise ValueError(f"Capsule bytes differ from canonical input: {name}")
    if files.keys() != expected.keys() | {"job_lock.json"}:
        raise ValueError("Unexpected capsule files")
    expected_lock = {
        field: job.get(field) for field in ("scene_id", "orientation", "output_path", "method_lock")
    }
    expected_lock.update({
        "stage1_parent_sha256": hashlib.sha256(stage1_zip).hexdigest(),
        "prompt_sha256": hashlib.sha256(expected["prompt.txt"]).hexdigest(),
        "render_plan_sha256": hashlib.sha256(original["render_plan.json"]).hexdigest(),
        "visual_plan_sha256": hashlib.sha256(original["visual_plan.json"]).hexdigest(),
    })
    for field, value in expected_lock.items():
        if lock.get(field) != value:
            raise ValueError(f"Capsule lock mismatch: {field}")
    references = lock.get("canonical_references", {})
    if not isinstance(references, dict) or references.keys() != reference_locks.keys():
        raise ValueError("Capsule reference lock set differs from render plan")
    for path, digest in reference_locks.items():
        if not isinstance(references[path], dict) or references[path].get("sha256") != digest:
            raise ValueError(f"Capsule reference lock mismatch: {path}")
    return asset_id


def verify_parent_receipt(
    parent_zip: bytes, package: Mapping[str, object], receipt: Mapping[str, object] | None,
) -> None:
    """Check the external POSTZIP receipt against the original parent archive."""
    if not isinstance(receipt, Mapping):
        raise ValueError("External parent POSTZIP receipt is required")
    expected = {
        "zip_sha256": hashlib.sha256(parent_zip).hexdigest(),
        "stage": package["stage"],
        "prompt_version": package["prompt_version"],
        "postzip_status": "PASS",
    }
    for field, value in expected.items():
        if type(receipt.get(field)) is not type(value) or receipt.get(field) != value:
            raise ValueError(f"Parent POSTZIP receipt mismatch: {field}")
    if "package_type" in receipt and receipt["package_type"] != package["package_type"]:
        raise ValueError("Parent POSTZIP receipt mismatch: package_type")


def build_unified(
    files: Mapping[str, bytes], kind: str, *, parent_zip: bytes | None = None,
    parent_receipt: Mapping[str, object] | None = None,
) -> bytes:
    """Build and reopen a checkpoint ZIP before returning its bytes."""
    from studio.workflow_package import read_archive, safe_name

    if "manifest.json" in files or any(not safe_name(name) for name in files):
        raise ValueError("Input contains a manifest or an unsafe path")
    schema = package_schemas(package_metadata(files), kind, active_only=True)["manifest.json"]["properties"]
    manifest = {
        "schema_version": schema["schema_version"]["const"],
        "prompt_version": schema["prompt_version"]["const"],
        "entries": [
            {"path": name, "size": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
            for name, raw in sorted(files.items())
        ],
    }
    payload = write_unified_archive({**files, "manifest.json": json.dumps(manifest).encode()})
    members = read_archive(payload)
    package, errors = inspect_unified(members, kind)
    if not errors:
        if package["stage"] > 1:
            errors = lineage_errors(members, kind, parent_zip) if parent_zip else ["Original parent ZIP is required"]
            if not errors and parent_zip is not None:
                verify_parent_receipt(parent_zip, package_metadata(read_archive(parent_zip)), parent_receipt)
        elif parent_zip is not None:
            errors = ["Stage 1 cannot have a parent ZIP"]
    if package.get("status") == "COMPLETE":
        errors.append("COMPLETE requires independently verified production gates")
    if errors:
        raise ValueError("; ".join(errors))
    return payload


def write_unified_archive(members: Mapping[str, bytes]) -> bytes:
    output = BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, raw in sorted(members.items()):
            archive.writestr(zipfile.ZipInfo(name), raw, compress_type=zipfile.ZIP_DEFLATED)
    return output.getvalue()
