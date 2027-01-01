from audio.paths import PACKAGE_PROFILE_ROOT
from audio.pipeline.segment_planner import Segment, auto_assign_bgm_for_zones
from audio.profile_manifest_schema import load_profile_manifest_schema
from audio.profile_story import Soundtrack, read_map, spoken_segments

ROOT = PACKAGE_PROFILE_ROOT / "tay_du_ky"


def test_tdk_standalone_clips():
    from audio.bgm_config_utils import load_bgm_runtime_config
    from audio.render_job import RuntimeContext
    from audio.services.render_orchestration import build_mix_config

    config = load_bgm_runtime_config(ROOT / "bgm_config.json")
    ctx = RuntimeContext(ROOT, {}, config, ROOT / "bgm")
    mix = build_mix_config(ctx, "none", "ffmpeg", "ffprobe")
    assert (mix.intro_clip_fades_ms, mix.outro_clip_fades_ms) == ((800, 1200), (1200, 1800))
    assert mix.intro_clip_gain_db == mix.outro_clip_gain_db == -6
    for clip, zone in [(config.intro_clip, "greeting"), (config.outro_clip, "farewell")]:
        assert clip["loop"] is False
        assert clip["file"] != config.zone_bgm[zone]["file"]
        assert (ctx.bgm_dir / clip["file"]).is_file()


def test_story_assets():
    profile = load_profile_manifest_schema(ROOT / "manifest.json", expected_profile_id=ROOT.name)
    assert profile.voices["voice_narrator"] == "Vĩnh"
    cfg = read_map(ROOT, "render_defaults")
    names = {"intro", "outro", "narration", *cfg["rules"], *cfg["ambient"].values()}
    assert len(names) == 17
    for name in names:
        assert (ROOT / "bgm" / (name + ".mp3")).stat().st_size > 1000


def test_spoken_copy_preserves_subtitles():
    source = Segment("Tôn Ngộ Không: ĐTT gặp kiếp nạn thứ 6.", "narrator", "+10%")
    spoken, = spoken_segments([source], ROOT, {})
    assert spoken.text == "Đường Tam Tạng gặp kiếp nạn thứ sáu."
    assert (spoken.voice, spoken.rate) == ("male", "+15%")
    assert source.text.startswith("Tôn Ngộ Không: ĐTT") and source.rate == "+10%"
    assert spoken_segments([source], ROOT.parent / "demo", {}) == [source]


def test_story_timing_override_and_missing_music(tmp_path):
    settings = read_map(ROOT, "render_defaults")
    track = Soundtrack(settings, ROOT / "bgm")
    segments = [Segment(text, "narrator", "+10%") for text in ("rừng sâu", "giao chiến", "giao chiến")]
    for seg in segments:
        track.apply(seg, 10)
    assert [s.bgm for s in segments] == ["forest.mp3", "forest.mp3", "battle.mp3"]
    assert segments[0].ambience == "forest_night.mp3"
    manual = Segment("chùa", "male", "+10%", bgm="custom.mp3")
    track.apply(manual, 3)
    assert manual.bgm == "custom.mp3"
    off = Segment("chùa", "male", "+10%", bgm_disabled=True)
    auto_assign_bgm_for_zones([off], "fallback.mp3")
    track.apply(off, 3)
    assert off.bgm is None
    dry = Segment("chùa", "female", "+10%")
    Soundtrack(settings, tmp_path).apply(dry, 5)
    assert dry.bgm is None and dry.ambience is None


def test_story_zone_mood_fallback_and_override():
    from audio.bgm_config_utils import load_bgm_runtime_config

    config = load_bgm_runtime_config(ROOT / "bgm_config.json")
    cfg = read_map(ROOT, "render_defaults")
    assert len(config.zone_bgm) == 8
    for zone, entry in config.zone_bgm.items():
        seg = Segment("Lời kể", "narrator", "+10%", zone=zone)
        auto_assign_bgm_for_zones([seg], cfg["fallback"], config)
        Soundtrack(cfg, ROOT / "bgm").apply(seg, 25)
        assert (seg.bgm, seg.bgm_gain_db) == (entry["file"], entry["gain_db"])
        assert (ROOT / "bgm" / seg.bgm).is_file()

    scene = Segment("Thỉnh kinh", "narrator", "+10%", zone="development")
    missing = Segment("Lời kể", "narrator", "+10%", zone="unknown")
    manual = Segment("Thỉnh kinh", "narrator", "+10%", bgm="custom.mp3")
    off = Segment("Thỉnh kinh", "narrator", "+10%", bgm_disabled=True)
    segments = [scene, missing, manual, off]
    auto_assign_bgm_for_zones(segments, cfg["fallback"], config)
    music = Soundtrack(cfg, ROOT / "bgm")
    for segment in segments:
        music.apply(segment, 25)
    assert (scene.bgm, scene.ambience) == ("journey.mp3", "mountain_wind.mp3")
    assert (missing.bgm, missing.bgm_gain_db) == ("narration.mp3", -22)
    assert manual.bgm == "custom.mp3"
    assert off.bgm is None and off.ambience is None
