import json
from pathlib import Path

import pytest

from audio.preset_bundle import bundle, main
from audio.profile_story import spoken_segments, summary_lines
from audio.raw_to_plain_script import build_min_header
from audio.services.render_script import parse_script_to_segments
from audio.validate_plain_script import validate_script
from studio.summary_prompt_contract import current_summary_prompt_path

ROOT = Path(__file__).resolve().parents[2]
TDK = ROOT / "audio/assets/profiles/tay_du_ky"


@pytest.fixture
def preset(tmp_path):
    folder = tmp_path / "demo"
    folder.mkdir()
    for path in TDK.glob("*.json"):
        (folder / path.name).write_bytes(path.read_bytes())
    series_path = folder / "series_profile.json"
    series = json.loads(series_path.read_text(encoding="utf8"))
    series["profile_id"] = folder.name
    series_path.write_text(json.dumps(series), encoding="utf8")
    (folder / "manifest.json").write_text(json.dumps(dict(
        profile_id="demo", name="Demo", bgm_dir="bgm", bgm_config="bgm_config.json", voices={})))
    (folder / "bgm_config.json").write_text('{"zone_bgm":{}}')
    (folder / "character_aliases.json").write_text(json.dumps({"Đường Tăng": "Đường Tam Tạng"}))
    return folder


def test_prompt_bundle():
    path = current_summary_prompt_path()
    assert path.name == "summary_prompt_v1.1.7.txt"
    text = path.read_text(encoding="utf8")
    for marker in ("PRESET_BUNDLE", "STATIC_VALIDATOR", "EXTERNAL_RELEASE_VERIFIER"):
        code = text.split(f"BEGIN_{marker}_PYTHON\n")[1].split(f"END_{marker}_PYTHON")[0]
        compile(code, marker, "exec")
        if marker == "PRESET_BUNDLE":
            assert code.strip() == (ROOT / "audio/preset_bundle.py").read_text(encoding="utf8").strip()
    assert bundle(TDK)[1]["status"] == "PASS"


def test_freeze(preset, tmp_path, monkeypatch):
    raw, report = bundle(preset, {"script": [{"speaker": "unknown", "utterance_id": "u001", "text": "Hello", "zone": "OPENING"}]})
    assert report["unmapped_speakers"] == ["unknown"] and report["missing_tracks"]
    assert bundle(preset, expected_sha256=report["sha256"])[0] == raw
    monkeypatch.setattr("sys.argv", ["preset_bundle", str(preset), "--export", str(tmp_path)])
    main()
    assert (tmp_path / "profile_demo.zip").read_bytes() == raw
    with pytest.raises(ValueError):
        main()
    (preset / "pronunciation_map.json").write_text("{}")
    with pytest.raises(ValueError, match="SHA-256"):
        bundle(preset, expected_sha256=report["sha256"])


@pytest.mark.parametrize("key,value", [
    ("character_aliases", {"Đường Tam Tạng": "Tôn Ngộ Không"}),
    ("character_voices", {"Name": ["male", 120]}),
    ("bgm_config", {"zone_bgm": {"greeting": {"file": "missing.mp3"}}}),
])
def test_reject_bad_data(preset, key, value):
    (preset / (key + ".json")).write_text(json.dumps(value))
    with pytest.raises(ValueError):
        bundle(preset)


def test_speaker(preset):
    text = "Đường Tăng: Đi thôi!"
    content = {"script": [{"speaker": "Đường Tam Tạng", "text": text}]}
    assert not summary_lines(content, "Edited", preset)[0]
    lines, warnings = summary_lines(content, text, preset)
    assert not warnings
    plain = "# SUMMARY_SPEAKERS\n" + build_min_header("Test") + lines
    assert validate_script(plain.splitlines()).ok
    segments = parse_script_to_segments(plain)
    result = spoken_segments(segments, preset, {})
    assert [(s.text, s.voice, s.rate) for s in result] == [("Đi thôi!", "male", "-5%")]
    assert content["script"][0]["text"] == text
    assert spoken_segments(segments, None, {}) is segments


def test_workspace_switch(preset, tmp_path, monkeypatch):
    import studio.overview_package as overview
    from audio.gui.workspace import load_project_narration

    model = {"content": {"script": [{"speaker": "Đường Tăng", "text": "Đi thôi!"}]},
             "package": {"package_type": "SUMMARY"}, "issues": [], "narration": "Đi thôi!"}
    monkeypatch.setattr(overview, "load_package_overview", lambda *a, **kw: model)
    state = {}
    original = load_project_narration(state, tmp_path)["plain_script"]
    state.update(_selected_audio_folder=str(preset), _using_story_profile=True)
    mapped = load_project_narration(state, tmp_path)["plain_script"]
    assert "[MALE][RATE=-5%]" in mapped and mapped != original
    state.update(plain_script_text="Manual edit", _using_story_profile=False)
    assert load_project_narration(state, tmp_path)["package_warnings"]
    assert state["plain_script_text"] == "Manual edit"


def test_bundle_rejects_duplicate_script_ids(preset):
    row = dict(utterance_id="u001", speaker="narrator", text="Hello", zone="OPENING")
    with pytest.raises(ValueError, match="Duplicate utterance_id"):
        bundle(preset, {"script": [row, dict(row, utterance_id="U001")]})
