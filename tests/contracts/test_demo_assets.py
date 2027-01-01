from pathlib import Path

from audio.gui.helpers import list_profile_bgm_files
from audio.paths import ASSETS_ROOT, DEMO_PROFILE_DIR, PACKAGE_PROFILE_ROOT
from audio.preset_bundle import validate
from audio.profile_config import ProfileConfig
from audio.profile_story import read_map
from audio.render_audio_app import RenderAudioAppRequest
from audio.services.render_runtime import resolve_runtime_context


def test_demo_zone_assets():
    assert validate(DEMO_PROFILE_DIR)[1]["status"] == "PASS"
    assert read_map(DEMO_PROFILE_DIR, "render_defaults")["bgm_strategy"] == "zones"
    tracks = list_profile_bgm_files(str(PACKAGE_PROFILE_ROOT), "demo")
    assert len(tracks) == 31 and "bgm_lofi.mp3" in tracks
    for name in ("bgm", "abbreviation_map.json", "bgm_config.json"):
        assert not (ASSETS_ROOT / name).exists()


def test_saved_defaults_follow_selected_profile(tmp_path):
    for name in ("demo", "tay_du_ky", "demo"):
        folder = PACKAGE_PROFILE_ROOT / name
        raw = dict(asset_profile=name, bgmdir=str(ASSETS_ROOT / "bgm"),
                   abbr_map=str(ASSETS_ROOT / "abbreviation_map.json"),
                   bgm_config=str(ASSETS_ROOT / "bgm_config.json"),
                   input_path=tmp_path / "script.txt", output_dir=tmp_path)
        for cls in (ProfileConfig, RenderAudioAppRequest):
            request = cls.from_mapping(raw)
            assert Path(request.abbr_map) == folder / "abbreviation_map.json"
            assert Path(request.bgm_config) == folder / "bgm_config.json"
            assert resolve_runtime_context(request.to_namespace()).bgm_dir == folder / "bgm"


def test_custom_paths_and_shared_dictionary(tmp_path):
    custom = tmp_path / "abbreviation_map.json"
    cfg = ProfileConfig.from_mapping(dict(asset_profile="demo", bgmdir=str(tmp_path),
                                          abbr_map=str(custom)))
    assert Path(cfg.abbr_map) == custom
    assert resolve_runtime_context(cfg.to_namespace()).bgm_dir == tmp_path
    other = ProfileConfig.from_mapping(dict(profile_root=str(tmp_path), asset_profile="other"))
    assert Path(other.abbr_map) == DEMO_PROFILE_DIR / "abbreviation_map.json"
    assert Path(other.bgmdir) == tmp_path / "other/bgm"


def test_profile_roundtrip(tmp_path):
    import io
    from zipfile import ZipFile

    from audio.preset_bundle import bundle
    from audio.profile_story import Soundtrack

    for name, strategy in (("demo", "zones"), ("tay_du_ky", "rules")):
        folder = PACKAGE_PROFILE_ROOT / name
        raw, report = bundle(folder)
        assert report["status"] == "PASS"
        with ZipFile(io.BytesIO(raw)) as archive:
            archive.extractall(tmp_path)
        cfg = read_map(tmp_path / name, "render_defaults")
        assert cfg == read_map(folder, "render_defaults")
        assert cfg["bgm_strategy"] == strategy
        assert (cfg["version"], cfg["mode"], cfg["local_model_target"], cfg["speed"]) == (1, "standard", "auto", 10)
        assert bool(Soundtrack(cfg, folder / "bgm").settings) == (strategy == "rules")


def test_legacy_and_invalid_defaults():
    import pytest

    from audio.preset_bundle import normalize_render_defaults

    legacy = dict(speed=10, min_seconds=0, gain=-18, ambient_gain=-24, rules={}, ambient={})
    assert normalize_render_defaults(legacy)["bgm_strategy"] == "rules"
    assert normalize_render_defaults(dict(legacy, bgm_strategy="zones"))["fallback"] == ""
    for invalid in (dict(version=2), dict(mode="unknown"), dict(local_model_target="../model"),
                    dict(fallback_gain=10), dict(bgm_strategy="invalid"), dict(fallback="../test.mp3")):
        with pytest.raises(ValueError):
            normalize_render_defaults({**legacy, **invalid})


def test_profile_model_selection(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from audio.gui import settings

    state, warnings = {}, []
    monkeypatch.setattr(settings, "st", SimpleNamespace(session_state=state, warning=warnings.append))
    paths = [tmp_path / name for name in ("partial", "first", "second")]
    for path in paths[1:]:
        (path / "onnx_int8").mkdir(parents=True)
        for marker in ("config.json", "tokenizer.json"):
            (path / marker).touch()
    monkeypatch.setattr(settings, "list_vieneu_local_models", lambda mode: list(map(str, paths)))
    for target, expected in (("auto", paths[1]), ("second", paths[2]), ("manual", "(manual)"),
                             ("missing", "(manual)"), ("auto", paths[1])):
        settings._apply_profile_model(dict(mode="standard", local_model_target=target))
        assert state["audio_local_model_target::vieneu"] == str(expected)
    assert len(warnings) == 1 and "missing" in warnings[0]


def test_switch_render_profiles(monkeypatch):
    from types import SimpleNamespace

    from audio.gui import settings

    state = {"vieneu_mode": "turbo", "vieneu_model_name": "original"}
    monkeypatch.setattr(settings, "st", SimpleNamespace(session_state=state))
    monkeypatch.setattr(settings, "_apply_voice_speed_master", lambda: None)
    monkeypatch.setattr(settings, "list_vieneu_local_models", lambda mode: ())
    for name in ("demo", "tay_du_ky", "demo"):
        folder = PACKAGE_PROFILE_ROOT / name
        cfg = read_map(folder, "render_defaults")
        settings._sync_profile_defaults(folder, cfg)
        assert state["_using_story_profile"] == (name == "tay_du_ky")
        assert state["vieneu_mode"] == "standard"
        assert state[settings.VOICE_SPEED_MASTER_KEY] == 10
        state[settings.VOICE_SPEED_MASTER_KEY] = 25
        settings._sync_profile_defaults(folder, cfg)
        assert state[settings.VOICE_SPEED_MASTER_KEY] == 25
    settings._sync_profile_defaults(None, {})
    assert state["vieneu_mode"] == "turbo"
    assert state["vieneu_model_name"] == "original"
