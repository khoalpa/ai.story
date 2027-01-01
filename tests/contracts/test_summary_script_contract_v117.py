"""Targeted tests for canonical SUMMARY speech projection (no TTS backend needed)."""

import json
import tempfile
import unittest
from pathlib import Path

from audio.summary_script import (
    canonical_summary_rows,
    read_character_voices,
    render_summary_rows,
)
from audio.validate_plain_script import validate_script


def content():
    return {
        "package_type": "SUMMARY",
        "schema_version": "1.1.0",
        "script": [
            {
                "utterance_id": "u001",
                "speaker": "narrator",
                "text": "Nhà sư cúi đầu.",
                "zone": "OPENING",
            },
            {
                "utterance_id": "u002",
                "speaker": "Đường Tam Tạng",
                "text": "Đa tạ lão trượng.",
                "zone": "FALLING",
            },
        ],
    }


NARRATION = "Nhà sư cúi đầu.\nĐa tạ lão trượng."


class TestSummaryScript(unittest.TestCase):
    def test_voice_tags_and_zone(self):
        rows = canonical_summary_rows(content(), NARRATION)
        assert rows is not None
        plain, warnings = render_summary_rows(
            rows, "Tây Du Ký", {"Đường Tam Tạng": ["male", -5]}
        )
        self.assertIn("[MALE][RATE=-5%][VI] Đa tạ lão trượng.", plain)
        self.assertIn("// HẠ MÀN", plain)
        self.assertFalse(warnings)
        self.assertTrue(validate_script(plain.splitlines()).ok)

    def test_legacy_fallback_and_new_missing(self):
        self.assertIsNone(
            canonical_summary_rows(
                {"package_type": "SUMMARY", "schema_version": "1.0.0"}, "old"
            )
        )
        with self.assertRaises(ValueError):
            canonical_summary_rows(
                {"package_type": "SUMMARY", "schema_version": "1.1.0"}, "old"
            )

    def test_invalid_rows(self):
        for field, value in [
            ("utterance_id", "U001"),
            ("speaker", " "),
            ("zone", "BAD"),
            ("text", "[RATE=+10%] bad"),
            ("text", "multi\nline"),
        ]:
            with self.subTest(field=field, value=value):
                c = content()
                c["script"][1][field] = value
                with self.assertRaises(ValueError):
                    canonical_summary_rows(c, NARRATION)

    def test_mismatch(self):
        with self.assertRaises(ValueError):
            canonical_summary_rows(content(), "tampered")

    def test_unknown_voice_and_mapping(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory) / "test"
            folder.mkdir()
            (folder / "character_voices.json").write_text(
                json.dumps({"Đường Tam Tạng": ["male", -5]}, ensure_ascii=False),
                encoding="utf-8",
            )
            self.assertEqual(
                read_character_voices(directory, "test")["Đường Tam Tạng"], ["male", -5]
            )
        rows = canonical_summary_rows(content(), NARRATION)
        assert rows is not None
        plain, warnings = render_summary_rows(rows, "Tây Du Ký", {})
        self.assertIn("[NARRATOR][VI] Đa tạ lão trượng.", plain)
        self.assertTrue(warnings)


if __name__ == "__main__":
    unittest.main()
