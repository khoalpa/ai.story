import json
from pathlib import Path

import pytest

from studio.package_migration import migrate_extracted_package, migration_eligibility


@pytest.mark.parametrize(("version", "stage"), [
    ("4.1.6", 4), ("v4.1.6", 4), ("5.1.0", 1), ("5.2.0", 2), ("5.2.2", 3),
])
def test_legacy_migration_rejection_matches_eligibility(tmp_path: Path, version, stage) -> None:
    manifest = {"prompt_version": version, "stage": stage, "files": []}
    result = migration_eligibility(manifest)
    assert result["supported"] is False
    assert result["source_version"] == version.removeprefix("v")
    assert [row["code"] for row in result["diagnostics"]] == ["MIG-001"]
    raw = json.dumps(manifest).encode()
    source = tmp_path / "manifest.json"
    source.write_bytes(raw)
    with pytest.raises(ValueError, match="UNSUPPORTED_SOURCE"):
        migrate_extracted_package(tmp_path)
    assert source.read_bytes() == raw
