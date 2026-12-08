from __future__ import annotations

from io import BytesIO

import pytest
from PIL import Image

from studio.character_pack import (
    build_character_pack,
    inspect_character_pack,
    read_character_pack,
)


def _png(color: str) -> bytes:
    stream = BytesIO()
    Image.new("RGB", (32, 48), color).save(stream, format="PNG")
    return stream.getvalue()


def _documents(*, complete: bool = True):
    images = {}
    views = {}
    for view in ("FRONT", "SIDE", "BACK", "EXPRESSIONS"):
        path = f"characters/c001/{view.casefold()}.png"
        ready = complete or view != "EXPRESSIONS"
        views[view] = {"planned_path": path, "path": path if ready else None, "status": "READY" if ready else "FAILED"}
        if ready:
            images[path] = _png({"FRONT": "red", "SIDE": "green", "BACK": "blue", "EXPRESSIONS": "yellow"}[view])
    pack = {
        "character_pack_version": "1.0", "prompt_version": "4.2.0",
        "source": {"kind": "USER_BRIEF", "identifier": "brief.txt", "sha256": None},
        "style_lock": "Minh họa thiếu nhi, nền trong suốt.",
        "characters": [{"source_character_id": "c001", "safe_id": "c001", "name": "An",
                        "character_lock": "Tóc đen, áo đỏ.", "images": views}],
    }
    status = "COMPLETE" if complete else "PARTIAL"
    report = {
        "character_pack_version": "1.0", "prompt_version": "4.2.0", "scope": "CHARACTER_IMAGE_PACK",
        "status": status, "input_sources": ["brief.txt"], "checks": [], "limitations": [],
        "remaining_work": [] if complete else ["Tạo lại EXPRESSIONS."],
        "archive_validation": {"status": "NOT_CHECKED", "details": "Kiểm sau khi đóng gói"},
    }
    return pack, images, report


def test_complete_character_pack_round_trips() -> None:
    pack, images, report = _documents()
    payload, result = build_character_pack(pack, "Phong cách nhất quán.", images, report)
    assert result["status"] == "PASS"
    reopened = read_character_pack(payload)
    assert inspect_character_pack(reopened, archive=True)["status"] == "PASS"
    assert len([name for name in reopened if name.endswith(".png")]) == 4


def test_partial_pack_does_not_create_placeholder() -> None:
    pack, images, report = _documents(complete=False)
    payload, result = build_character_pack(pack, "Phong cách nhất quán.", images, report)
    assert result["status"] == "PASS"
    assert "characters/c001/expressions.png" not in read_character_pack(payload)


def test_character_pack_metadata_accepts_v500_prompt() -> None:
    pack, images, report = _documents()
    pack["prompt_version"] = "5.0.0"
    report["prompt_version"] = "5.0.0"
    payload, result = build_character_pack(pack, "Phong cách nhất quán.", images, report)
    assert result["status"] == "PASS"
    assert result["manifest"]["prompt_version"] == "5.0.0"
    assert read_character_pack(payload)["character_pack.json"]


def test_complete_pack_rejects_missing_view() -> None:
    pack, images, report = _documents()
    images.pop("characters/c001/back.png")
    with pytest.raises(ValueError, match="Character Image Pack không hợp lệ"):
        build_character_pack(pack, "Phong cách nhất quán.", images, report)
