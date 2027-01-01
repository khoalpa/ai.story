import hashlib
import json

import pytest

from studio.package_repack import create_repacked_zip, synchronize_text


@pytest.mark.parametrize(("kind", "key"), [("SUMMARY", "sections"), ("STORY", "script")])
@pytest.mark.parametrize("edit", ["content", "narration", "both"])
def test_sync_wording(kind, key, edit):
    def content(text):
        return json.dumps({key: [{"text": text}, {"text": "B"}]}).encode()

    base = {
        "content.json": content("A"),
        "narration.txt": b"A\nB",
        "visual_plan.json": b'{"scenes":[{"narration_start":0,"narration_end":2},'
                            b'{"narration_start":2,"narration_end":3}]}',
        "render_plan.json": b'{"assets":[]}',
    }
    source = dict(base)
    if edit != "content":
        source["narration.txt"] = "Đổi\nB".encode()
    if edit != "narration":
        source["content.json"] = content("Đổi")
    result = synchronize_text(base, source, kind)
    visual = json.loads(result["visual_plan.json"])
    assert result["narration.txt"] == "Đổi\nB".encode()
    assert json.loads(result["content.json"])[key][0]["text"] == "Đổi"
    assert visual["scenes"][1] == {"narration_start": 4, "narration_end": 5}
    assert visual["narration_sha256"] == hashlib.sha256(result["narration.txt"]).hexdigest()
    assert json.loads(result["render_plan.json"])["visual_plan_sha256"] == hashlib.sha256(
        result["visual_plan.json"]
    ).hexdigest()
    source.update({"content.json": content("X"), "narration.txt": b"Y\nB"})
    with pytest.raises(ValueError, match="mâu thuẫn"):
        synchronize_text(base, source, kind)


def test_draft_cannot_claim_complete():
    with pytest.raises(ValueError, match="PARTIAL"):
        create_repacked_zip({"package.json": b'{"status":"COMPLETE"}'}, "SUMMARY", None,
                            allow_warnings=True)
