from pathlib import Path

import pytest

from studio.prompt_library import load_prompt, load_summary_prompt
from studio.unified_package import inspect_unified, schema_registry
from studio.workflow_package import inspect_members, read_archive

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(
    ("filename", "loader", "payload_version"),
    [
        ("story_prompt_v1.1.1.txt", load_prompt, "1.0.0"),
        ("summary_prompt_v1.1.1.txt", load_summary_prompt, "1.1.1"),
    ],
)
def test_current_prompt_contract(filename, loader, payload_version):
    path = ROOT / "prompts" / filename
    assert loader(path).modules[0].name == "M01"
    schema = schema_registry(path.read_bytes())["package.json"]
    assert schema["properties"]["prompt_version"]["const"] == payload_version


@pytest.mark.parametrize("version", ["5.0.0", "5.2.0", "5.2.2", "5.99.99"])
def test_legacy_manifest_is_rejected(version):
    manifest = ('{"prompt_version":"%s","files":[]}' % version).encode()
    result = inspect_members({"manifest.json": manifest})
    assert result["compatibility"] == "UNSUPPORTED"


@pytest.mark.parametrize(("prefix", "kind"), [("story-01", "STORY"), ("tdk-01", "SUMMARY")])
def test_edited_complete_package_can_be_reopened(tmp_path, prefix, kind):
    from studio.overview_package import load_package_overview
    from studio.package_repack import (
        create_repacked_zip,
        mark_repack_partial,
        prepare_repack,
        unpack_repacked_project,
        verify_repack,
    )

    sample = (ROOT / "samples") / prefix / "stage1.zip"
    source = read_archive(sample)
    package, errors = inspect_unified(source, kind)
    assert errors == []
    assert package["status"] == "COMPLETE"
    source["content.json"] += b"\n"
    members, changes = prepare_repack(source)
    with pytest.raises(ValueError):
        verify_repack(members, changes, kind, None)
    members = mark_repack_partial(members, package)
    assert inspect_unified(members, kind)[1] == []
    payload = create_repacked_zip(members, kind, None, allow_warnings=True)
    reopened = unpack_repacked_project(payload, tmp_path / "project")
    assert (reopened / "content.json").read_bytes() == source["content.json"]
    assert load_package_overview(reopened)["package"]["status"] == "PARTIAL"


@pytest.mark.parametrize(
    ("kind", "version"),
    [("STORY", "1.0.0")] + [("SUMMARY", f"1.0.{patch}") for patch in range(10)]
    + [("SUMMARY", f"1.1.{patch}") for patch in range(5)],
)
def test_package_contract_resolves_registered_payload(kind, version):
    from studio.unified_package import package_schemas

    package = {
        "package_type": kind, "prompt_version": version,
        "schema_version": "1.0.0", "contract_version": "1.0.0",
    }
    schema = package_schemas(package, kind)
    assert schema["manifest.json"]["properties"]["prompt_version"]["const"] == version


@pytest.mark.parametrize(("field", "value"), [
    ("prompt_version", "1.0.99"), ("schema_version", "2.0.0"), ("contract_version", "2.0.0"),
])
def test_unknown_package_contract_returns_metadata_and_error(field, value):
    import json

    metadata = {
        "package_type": "SUMMARY", "prompt_version": "1.0.2",
        "schema_version": "1.0.0", "contract_version": "1.0.0",
    }
    metadata[field] = value
    package, errors = inspect_unified({"package.json": json.dumps(metadata).encode()}, "SUMMARY")
    assert package == metadata
    assert len(errors) == 1 and "unsupported" in errors[0]


def _summary_102_fixture(root: Path) -> Path:
    """Reproduce the legacy sample's two independent lineage errors offline."""
    import hashlib
    import json

    from studio.unified_package import write_unified_archive

    def document(**fields):
        return json.dumps(dict(schema_version="1.0.0", prompt_version="1.0.2", **fields)).encode()

    def digest(raw):
        return hashlib.sha256(raw).hexdigest()

    narration = b"A short example."
    visual = document(package_type="SUMMARY", narration_sha256=digest(narration), scenes=[])
    files = {
        "narration.txt": narration,
        "visual_plan.json": visual,
        "render_plan.json": document(visual_plan_sha256=digest(visual), assets=[],
                                     queue_locked=True, image_source_policy="USER_FIRST"),
        "image_prompts.json": document(assets=[]),
        "video_prompts.json": document(items=[], rendered_media=False),
        "content.json": document(package_type="SUMMARY", title="Example", source_type="FICTION",
                                 output_type="SUMMARY", style="NEUTRAL_CLEAR", target_minutes=1,
                                 sections=[], key_findings=[], uncertainties=[], source_coverage_status="COMPLETE"),
        "source_map.json": document(package_type="SUMMARY", sources=[], claims=[],
                                    coverage=dict(requested=[], processed=[], unavailable=[])),
        "series_anchor.json": document(mode="SINGLE", series_title=None, episode_number=1,
                                       episode_title="Example", canon=[], open_threads=[], next_episode_contract=None),
    }
    parent = None
    for stage in (1, 2, 3):
        files["package.json"] = document(
            contract_version="1.0.0", package_type="SUMMARY", stage=stage, status="COMPLETE",
            profile="LITE", scope="MEDIA", parent_package_sha256=parent, created_at="2025-01-01T00:00:00Z",
            reference_mode="NOT_REQUIRED", limitations=[],
        )
        files["validation_report.json"] = document(stage=stage, status="COMPLETE", checks=[],
                                                   remaining_work=[], limitations=[])
        if stage > 1:
            files["media_review.json"] = document(assets=[])
        files["manifest.json"] = document(entries=[
            dict(path=name, size=len(data), sha256=digest(data))
            for name, data in files.items() if name != "manifest.json"
        ])
        archive = write_unified_archive(files)
        (root / f"stage{stage}.zip").write_bytes(archive)
        parent = digest(archive + b"drift" if stage == 1 else archive)
    # The unpacked project differs from the intact stage 3 archive.
    files["content.json"] += b"\n"
    files["manifest.json"] = document(entries=[
        dict(path=name, size=len(data), sha256=digest(data))
        for name, data in files.items() if name != "manifest.json"
    ])
    for name, raw in files.items():
        (root / name).write_bytes(raw)
    return root / "stage3.zip"



def test_previous_summary_version_retains_stage_and_lineage(tmp_path):
    from studio.overview_package import load_package_overview
    from studio.package_repack import create_repacked_zip
    from studio.unified_package import lineage_errors

    sample = next((ROOT / "samples").glob("[[]SU01-0201] */stage3.zip"), None)
    if sample is None:
        sample = _summary_102_fixture(tmp_path)
    members = read_archive(sample)
    package, errors = inspect_unified(members, "SUMMARY")
    assert errors == []
    assert (package["prompt_version"], package["stage"], package["status"]) == ("1.0.2", 3, "COMPLETE")
    parent = sample.with_name("stage2.zip").read_bytes()
    assert lineage_errors(members, "SUMMARY", parent) == []
    assert read_archive(create_repacked_zip(members, "SUMMARY", parent)) == members
    assert lineage_errors(members, "SUMMARY", parent + b"changed")
    model = load_package_overview(sample.parent)
    assert model["issues"] == [
        "Stage 2 ZIP: Inherited bytes differ: content.json",
        "Stage 1 ZIP: Parent archive SHA-256 does not match package.json",
    ]
    assert lineage_errors(
        read_archive(parent), "SUMMARY", sample.with_name("stage1.zip").read_bytes()
    ) == ["Parent archive SHA-256 does not match package.json"]
    assert model["package"] == package
    members["narration.txt"] += b"changed"
    assert any("size or digest mismatch" in error for error in inspect_unified(members, "SUMMARY")[1])


def test_story_capsule_rejects_prompt_byte_drift():
    import hashlib
    import json

    from studio.unified_package import verify_story_capsule, write_unified_archive

    sample = (ROOT / "samples") / "story-01" / "stage1.zip"
    archive = sample.read_bytes()
    members = read_archive(archive)
    job = json.loads(members["render_plan.json"])["assets"][0]
    asset_id = job["asset_id"]
    prompt = next(
        item for item in json.loads(members["image_prompts.json"])["assets"]
        if item["asset_id"] == asset_id
    )
    files = {name + ".txt": prompt[name].encode() for name in ("prompt", "negative_prompt")}
    lock = {field: job.get(field) for field in ("asset_id", "scene_id", "orientation", "output_path", "method_lock")}
    lock.update(
        stage1_parent_sha256=hashlib.sha256(archive).hexdigest(),
        prompt_sha256=hashlib.sha256(files["prompt.txt"]).hexdigest(),
        render_plan_sha256=hashlib.sha256(members["render_plan.json"]).hexdigest(),
        visual_plan_sha256=hashlib.sha256(members["visual_plan.json"]).hexdigest(),
        canonical_references={},
    )
    for path in job.get("reference_paths", []):
        files[f"references/{Path(path).name}"] = members[path]
        lock["canonical_references"][path] = {"sha256": hashlib.sha256(members[path]).hexdigest()}
    files["job_lock.json"] = json.dumps(lock).encode()
    assert verify_story_capsule(archive, write_unified_archive(files)) == asset_id
    files["prompt.txt"] += b"\n"
    with pytest.raises(ValueError, match="canonical input: prompt.txt"):
        verify_story_capsule(archive, write_unified_archive(files))


def test_summary_complete_requires_complete_source_coverage():
    import hashlib
    import json

    sample = (ROOT / "samples") / "tdk-02" / "stage1.zip"
    members = read_archive(sample)
    assert inspect_unified(members, "SUMMARY")[1] == []
    content = json.loads(members["content.json"])
    content["source_coverage_status"] = "PARTIAL"
    raw = json.dumps(content).encode()
    members["content.json"] = raw
    manifest = json.loads(members["manifest.json"])
    entry = next(entry for entry in manifest["entries"] if entry["path"] == "content.json")
    entry.update(size=len(raw), sha256=hashlib.sha256(raw).hexdigest())
    members["manifest.json"] = json.dumps(manifest).encode()
    assert inspect_unified(members, "SUMMARY")[1] == [
        "SOURCE_COVERAGE: content must declare COMPLETE coverage"
    ]

def test_summary_portrait_credits_only_append_records(monkeypatch):
    import hashlib
    import json
    from io import BytesIO
    from zipfile import ZipFile

    from studio import unified_package

    archive = BytesIO()
    with ZipFile(archive, "w") as output:
        output.writestr("attribution.txt", b"landscape")
    parent = archive.getvalue()
    monkeypatch.setattr(unified_package, "inspect_unified",
                        lambda members, kind: ({"stage": 2, "status": "COMPLETE"}, []))
    child = {"package.json": json.dumps({
        "stage": 3, "parent_package_sha256": hashlib.sha256(parent).hexdigest(),
    }).encode()}
    error = ["Inherited bytes differ: attribution.txt"]
    assert unified_package.lineage_errors(child, "SUMMARY", parent) == error
    child["attribution.txt"] = b"landscape\r\nportrait"
    assert unified_package.lineage_errors(child, "SUMMARY", parent) == []
    assert unified_package.lineage_errors(child, "STORY", parent) == error
    for invalid in (b"portrait", b"landscape edited\nportrait", b"changed\nportrait"):
        child["attribution.txt"] = invalid
        assert unified_package.lineage_errors(child, "SUMMARY", parent) == error


def test_parent_lineage_uses_exact_archive_bytes(monkeypatch):
    import hashlib
    import json
    from io import BytesIO
    from zipfile import ZipFile

    from studio import unified_package

    parent = {"stage": 1, "status": "COMPLETE"}
    archive = BytesIO()
    with ZipFile(archive, "w") as output:
        output.writestr("content.json", b"original")
    original = archive.getvalue()
    monkeypatch.setattr(unified_package, "inspect_unified", lambda members, kind: (parent, []))
    child = {
        "package.json": json.dumps({
            "stage": 2, "parent_package_sha256": hashlib.sha256(original).hexdigest(),
        }).encode(),
        "content.json": b"original",
    }
    assert unified_package.lineage_errors(child, "SUMMARY", original) == []
    assert "SHA-256" in unified_package.lineage_errors(child, "SUMMARY", original + b"extra")[0]
    child["content.json"] = b"changed"
    assert unified_package.lineage_errors(child, "SUMMARY", original) == [
        "Inherited bytes differ: content.json"
    ]



def test_story_media_checkpoint_requires_bound_parent_receipt():
    import hashlib
    import json

    from studio.workflow_builder import build_workflow_package

    path = (ROOT / "samples") / "story-01" / "stage1.zip"
    parent = path.read_bytes()
    digest = hashlib.sha256(parent).hexdigest()
    files = read_archive(parent)
    files.pop("manifest.json")
    package = json.loads(files["package.json"])
    package.update(stage=2, status="PARTIAL", parent_package_sha256=digest)
    report = json.loads(files["validation_report.json"])
    report.update(stage=2, status="PARTIAL", checks=[], remaining_work=["Review required media"])
    media = {key: package[key] for key in ("schema_version", "prompt_version")}
    media["assets"] = []
    for name, document in (
        ("package.json", package), ("validation_report.json", report), ("media_review.json", media),
    ):
        files[name] = json.dumps(document).encode("utf-8")
    receipt = {"zip_sha256": digest, "stage": 1, "prompt_version": package["prompt_version"],
               "postzip_status": "PASS", "package_type": "STORY"}

    with pytest.raises(ValueError, match="receipt is required"):
        build_workflow_package(2, "CREATE", files, parent=parent)
    with pytest.raises(ValueError, match="receipt mismatch: zip_sha256"):
        build_workflow_package(2, "CREATE", files, parent=parent, parent_receipt=dict(receipt, zip_sha256="0" * 64))
    payload, result = build_workflow_package(2, "CREATE", files, parent=parent, parent_receipt=receipt)
    assert result["integrity_status"] == "PASS"
    assert result["package_completion_status"] == "PARTIAL"
    assert read_archive(payload)["render_plan.json"] == files["render_plan.json"]
