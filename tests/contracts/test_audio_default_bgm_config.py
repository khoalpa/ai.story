from __future__ import annotations

from audio.bgm_config_schema import normalize_env_key
from audio.bgm_config_utils import load_bgm_runtime_config
from audio.paths import DEMO_PROFILE_DIR
from studio.story_environments import CANONICAL_STORY_ENVIRONMENT_SET


def test_default_bgm_config_is_valid() -> None:
    config = load_bgm_runtime_config(DEMO_PROFILE_DIR / "bgm_config.json")

    assert config is not None
    assert config.intro_clip is not None
    assert config.intro_clip["gain_db"] == -6
    assert "cafe_soft" in config.env_ambience_map
    assert "rain_soft" in config.env_ambience_map
    assert "cafe" not in config.env_ambience_map
    assert "rain" not in config.env_ambience_map


def test_legacy_audio_environment_aliases_normalize_to_story_contract() -> None:
    assert normalize_env_key("cafe") == "cafe_soft"
    assert normalize_env_key("rain") == "rain_soft"
    assert normalize_env_key("cafe_soft") == "cafe_soft"
    assert normalize_env_key("rain_soft") == "rain_soft"
    assert set(load_bgm_runtime_config(DEMO_PROFILE_DIR / "bgm_config.json").env_ambience_map) == (
        CANONICAL_STORY_ENVIRONMENT_SET - {"none"}
    )


def test_profile_music_levels():
    for profile in ("demo", "tay_du_ky"):
        root = DEMO_PROFILE_DIR.parent / profile
        config = load_bgm_runtime_config(root / "bgm_config.json")
        for clip in (config.intro_clip, config.outro_clip):
            assert clip["gain_db"] == -6
            assert (root / "bgm" / clip["file"]).is_file()
