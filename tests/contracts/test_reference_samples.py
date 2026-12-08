from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from studio.reference_samples import (
    REFERENCE_CHECKSUM_FILE,
    ReferenceDataset,
    load_dataset_package,
    reference_checksums,
)


def test_missing_sample_is_an_actionable_failure(unified_reference: ReferenceDataset) -> None:
    (unified_reference.directory / "stage1.zip").unlink()
    with pytest.raises(ValueError, match="stage1.zip"):
        load_dataset_package(unified_reference, "STAGE1")


def test_changed_archive_bytes_are_rejected_before_schema_validation(unified_reference: ReferenceDataset) -> None:
    archive = unified_reference.directory / "stage1.zip"
    archive.write_bytes(archive.read_bytes() + b"changed")
    with pytest.raises(ValueError, match="Checksum"):
        load_dataset_package(unified_reference, "STAGE1")


def test_matching_checksum_does_not_bypass_stage_validation(unified_reference: ReferenceDataset) -> None:
    dataset = ReferenceDataset("test", "Test", unified_reference.directory, "1.0.0", {"STAGE2": "stage1.zip"})
    with pytest.raises(ValueError, match="STAGE2"):
        load_dataset_package(dataset, "STAGE2")


def test_checksum_file_must_not_contain_duplicate_entries(unified_reference: ReferenceDataset) -> None:
    checksums = unified_reference.directory / REFERENCE_CHECKSUM_FILE
    contents = checksums.read_bytes()
    checksums.write_bytes(contents * 2)
    with pytest.raises(ValueError):
        reference_checksums(unified_reference.directory)


@pytest.fixture
def unified_reference(tmp_path: Path) -> ReferenceDataset:
    samples = Path(__file__).resolve().parents[2] / "samples"
    archive = next(samples.glob("[[]ST01-0102] */stage1.zip"), None)
    if archive is None:
        pytest.skip("Unified Story Stage 1 reference ZIP is absent")
    root = tmp_path / "reference"
    root.mkdir()
    raw = archive.read_bytes()
    (root / archive.name).write_bytes(raw)
    (root / REFERENCE_CHECKSUM_FILE).write_text(
        f"{hashlib.sha256(raw).hexdigest()}  {archive.name}\n", encoding="utf-8",
    )
    return ReferenceDataset("test", "Test", root, "1.0.0", {"STAGE1": archive.name})


def test_reference_loads_are_isolated_and_leave_archive_bytes_untouched(
    unified_reference: ReferenceDataset,
) -> None:
    archive = unified_reference.directory / "stage1.zip"
    original = archive.read_bytes()
    first, inspection = load_dataset_package(unified_reference, "STAGE1")
    assert inspection["integrity_status"] == "PASS"
    assert inspection["status"] == "NOT_VERIFIED"
    content = first["content.json"]
    first["content.json"] = b"edited"
    second, _ = load_dataset_package(unified_reference, "STAGE1")
    assert second["content.json"] == content
    assert archive.read_bytes() == original


def test_reference_story_tab_works_without_output_directory(
    monkeypatch, tmp_path: Path, unified_reference: ReferenceDataset,
) -> None:
    from streamlit.testing.v1 import AppTest

    monkeypatch.chdir(tmp_path)
    app = AppTest.from_string(
        "from pathlib import Path\n"
        "from studio.prompt_library import _render_reference_story\n"
        "from studio.reference_samples import ReferenceDataset\n"
        f"dataset = ReferenceDataset('test', 'Test', Path({str(unified_reference.directory)!r}), '1.0.0', "
        "{'STAGE1': 'stage1.zip'})\n_render_reference_story(dataset=dataset)",
        default_timeout=30,
    )
    app.run()
    assert not app.exception
    assert not app.error
    assert app.warning
    assert any(metric.value for metric in app.metric)
    assert not (tmp_path / "output").exists()


def test_reference_story_without_selected_dataset_requests_selection(monkeypatch) -> None:
    from streamlit.testing.v1 import AppTest

    def no_selection():
        raise ValueError("Chưa chọn bộ tham chiếu và registry không cấu hình default_set.")

    monkeypatch.setattr("studio.prompt_library.get_reference_dataset", no_selection)
    app = AppTest.from_string("from studio.prompt_library import _render_reference_story\n_render_reference_story()")
    app.run()
    assert not app.exception
    assert not app.error
    assert app.info
