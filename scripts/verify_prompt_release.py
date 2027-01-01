"""Verify the current prompt contracts and an explicitly selected Summary Stage 1 ZIP."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any
from zipfile import BadZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from studio.prompt_contract import (  # noqa: E402
    discover_canonical_prompts,
    load_prompt_contract,
)
from studio.summary_prompt_contract import (  # noqa: E402
    SUPPORTED_SUMMARY_PROMPT_FILENAMES,
    current_summary_prompt_path,
    discover_summary_prompts,
)
from studio.unified_package import (  # noqa: E402
    inspect_unified,
    schema_registry,
    verify_story_capsule,
)
from studio.workflow_package import read_archive  # noqa: E402


def verify(sample: Path | None = None, expected_sha256: str | None = None) -> dict:
    directory = ROOT / "prompts"
    candidates = (discover_canonical_prompts(directory), discover_summary_prompts(directory))
    shipped = {path for path in directory.rglob("*.txt")}
    active = {path for family in candidates for path in family}
    if (len(candidates[0]) != 1 or not candidates[1] or shipped != active
            or tuple(p.name for p in candidates[1]) != SUPPORTED_SUMMARY_PROMPT_FILENAMES):
        return {"status": "FAIL", "errors": ["Expected one Story prompt, one active Summary prompt and pinned Summary archives"]}
    story = load_prompt_contract(candidates[0][0]).path
    summary = current_summary_prompt_path(directory)
    versions = {}
    for path in (story, summary):
        raw = path.read_bytes()
        schemas = schema_registry(raw)
        versions[path.name] = {
            "sha256": hashlib.sha256(raw).hexdigest(),
            "payload_prompt_version": schemas["package.json"]["properties"]["prompt_version"]["const"],
        }

    reference: dict[str, Any] = {
        "status": "NOT_EXECUTED", "reason": "No Summary reference ZIP selected",
    }
    errors = []
    preset_source = (ROOT / "audio/preset_bundle.py").read_text(encoding="utf-8")
    prompt_text = summary.read_text(encoding="utf-8-sig")
    embedded = prompt_text.partition("BEGIN_PRESET_BUNDLE_PYTHON\n")[2].partition(
        "END_PRESET_BUNDLE_PYTHON")[0]
    if embedded.strip() != preset_source.strip():
        errors.append("Summary preset validator differs from Audio Studio")
    if sample is not None:
        reference = {"status": "FAIL", "archive": str(sample)}
        try:
            archive = sample.read_bytes()
            digest = hashlib.sha256(archive).hexdigest()
            reference["sha256"] = digest
            if expected_sha256 is not None and digest != expected_sha256.lower():
                raise ValueError("Summary reference SHA-256 mismatch")
            members = read_archive(archive)
            package, sample_errors = inspect_unified(members, "SUMMARY")
            errors.extend(sample_errors)
            if package.get("stage") != 1:
                errors.append("Expected a Summary Stage 1 reference ZIP")
            reference.update(
                status="FAIL" if errors else "PASS",
                members=len(members),
                prompt_version=package.get("prompt_version"),
                declared_status=package.get("status"),
                strict_gate_status="NOT_VERIFIED",
            )
        except (OSError, ValueError, BadZipFile) as exc:
            errors.append(str(exc))
    return {
        "status": "FAIL" if errors else "PASS",
        "prompts": versions,
        "reference_sample": reference,
        "errors": errors,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--stage1", type=Path, help="Original Story Stage 1 ZIP")
    parser.add_argument("--capsule", type=Path, help="Story asset capsule ZIP")
    parser.add_argument("--summary-reference", type=Path, help="Summary Stage 1 ZIP to inspect")
    parser.add_argument("--summary-reference-sha256", help="Expected SHA-256 of the selected ZIP")
    args = parser.parse_args()
    if args.summary_reference_sha256 and not args.summary_reference:
        parser.error("--summary-reference-sha256 requires --summary-reference")
    if args.capsule and args.summary_reference:
        parser.error("Summary reference verification is separate from Story capsule verification")
    if bool(args.stage1) != bool(args.capsule):
        parser.error("--stage1 and --capsule must be supplied together")
    if args.capsule:
        try:
            asset_id = verify_story_capsule(args.stage1.read_bytes(), args.capsule.read_bytes())
        except (OSError, ValueError, BadZipFile) as exc:
            evidence = {"status": "BLOCKED_PRE_SEND", "errors": [str(exc)]}
        else:
            evidence = {"status": "PASS", "asset_id": asset_id, "evidence_level": "LOCAL_STATIC_PASS_ONLY"}
        evidence["native_input_binding"] = "NOT_VERIFIED"
    else:
        evidence = verify(args.summary_reference, args.summary_reference_sha256)
    rendered = json.dumps(evidence, indent=2) + "\n"
    if args.output:
        args.output.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    sys.exit(evidence["status"] != "PASS")
