from __future__ import annotations

import os
from pathlib import Path

import streamlit as st

from audio.adapters.tts_core import (
    DEFAULT_VIENEU_API_BASE,
    adopt_vieneu_cached_codec,
    adopt_vieneu_cached_distilhubert,
    get_default_vieneu_local_target,
    get_default_vieneu_model_name,
    get_first_vieneu_local_model,
    get_vieneu_cached_codec_snapshot,
    get_vieneu_cached_distilhubert_snapshot,
    is_vieneu_mode_model_compatible,
    list_vieneu_local_models,
    resolve_vieneu_model_name,
)
from audio.app_config import AppConfig
from audio.asset_profiles import preset_paths
from audio.exceptions import AudioStoryError
from audio.gui.sidebar_sections import SIDEBAR_SECTION_ORDER, SidebarSection
from audio.gui.user_messages import UserMessage, render_user_message
from audio.gui.vieneu_settings import (
    _build_vieneu_persisted_settings,
    _build_vieneu_runtime_settings,
    _render_audio_local_model_picker,
    _render_audio_provider_status,
    _resolve_vieneu_mode_default_model,
    initialize_tuning,
    render_tuning,
    tuning_values,
)
from audio.model_store import (
    list_local_models,
    list_local_targets,
    provider_models_dir,
    provider_target_dir,
)
from audio.profile_config import ProfileConfig
from audio.profile_story import read_map, rule_settings
from audio.providers.vieneu import BACKEND_OPTIONS as VIENEU_BACKEND_OPTIONS
from audio.providers.vieneu import CORE_OPTIONS as VIENEU_CORE_OPTIONS
from audio.providers.vieneu import MODE_OPTIONS as VIENEU_MODE_OPTIONS
from audio.providers.vieneu import RENDER_AUDIO_OPTIONS as VIENEU_RENDER_AUDIO_OPTIONS
from audio.runtime_checks import (
    collect_runtime_diagnostics_for_settings,
    runtime_diagnostics_to_lines,
)
from audio.services.render_runtime import DEFAULT_PROFILE_ROOT
from audio.tts_provider import get_tts_provider_choices, get_tts_provider_descriptor
from audio.voice_catalog import (
    find_local_voice_notice,
    get_voice_choices,
    resolve_voice_selection,
)
from studio.project_context import PROJECT_DIRECTORY_KEY

from .config_bundle import GuiConfigBundle
from .constants import DEFAULT_STORE_PATH
from .helpers import (
    find_binary,
    list_asset_profiles,
    list_profile_bgm_files,
    read_profile_bgm_config,
    read_profile_manifest,
)
from .service import (
    format_runtime_error,
    get_vieneu_runtime_model_details,
    normalize_vieneu_core,
    probe_vieneu_core_connection_from_settings,
    refresh_vieneu_voices_from_settings,
    resolve_vieneu_runtime_mode,
    resolve_vieneu_ui_mode,
)
from .vieneu_preferences import (
    _normalize_vieneu_backend_choice,
    _normalize_vieneu_device_choice,
)
from .voice_selector import _render_voice_selector_block
from .voice_selector import _voice_selectbox as _voice_selectbox
from .voice_speed_controls import (
    VOICE_EN_FEMALE_SPEED_KEY,
    VOICE_EN_MALE_SPEED_KEY,
    VOICE_EN_NARRATOR_SPEED_KEY,
    VOICE_FEMALE_SPEED_KEY,
    VOICE_MALE_SPEED_KEY,
    VOICE_NARRATOR_SPEED_KEY,
    VOICE_SPEED_KEYS,
    VOICE_SPEED_MASTER_KEY,
)
from .voice_speed_controls import (
    apply_voice_speed_master as _apply_voice_speed_master,
)
from .voice_speed_controls import (
    render_voice_speed_master as _render_voice_speed_master,
)
from .voice_speed_controls import (
    render_voice_speed_slider as _render_voice_speed_slider,
)


def _remember_output_dir() -> None:
    state = st.session_state
    value = state["audio_output_dir"].strip()
    if value and value != state.get(PROJECT_DIRECTORY_KEY):
        state["audio_output_override"] = value
    else:
        state.pop("audio_output_override", None)


def _render_output_dir(default: str) -> str:
    # Streamlit removes widget keys when navigating away from Audio Studio.
    state = st.session_state
    project = state.get(PROJECT_DIRECTORY_KEY)
    state["audio_output_dir"] = state.get("audio_output_override", project or default)
    output = st.text_input(
        "Thư mục đầu ra", key="audio_output_dir", on_change=_remember_output_dir
    )
    if project:
        st.button(
            "Khôi phục theo dự án", key="audio_reset_output_dir",
            disabled=output == project, on_click=state.pop, args=("audio_output_override", None),
        )
    return output


def _radio(label: str, options: list[str], *, index: int = 0, **kwargs):
    radio_fn = getattr(st, "radio", None)
    if callable(radio_fn):
        return radio_fn(label, options, index=index, **kwargs)
    return options[index]


def _expander(label: str, *, expanded: bool = False):
    expander_fn = getattr(st, "expander", None)
    if callable(expander_fn):
        return expander_fn(label, expanded=expanded)

    class _NoopContext:
        def __enter__(self):
            return self
        def __exit__(self, exc_type, exc, tb):
            return False
    return _NoopContext()


def _profile_preference():
    return Path(os.getenv("LOCALAPPDATA") or Path.home()) / ".ai-story" / "audio-profile.txt"


def _remember_profile():
    path = _profile_preference()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(st.session_state["story_profile"], encoding="utf-8")
    except OSError:
        st.warning("Không lưu được lựa chọn cấu hình trên máy.")


def _apply_profile_model(defaults):
    mode = defaults["mode"]
    target = defaults.get("local_model_target", "auto")
    model = None
    if target != "manual":
        for item in list_vieneu_local_models(mode=mode):
            path = Path(item)
            if target != "auto" and path.name.casefold() != target.casefold():
                continue
            if not is_vieneu_mode_model_compatible(mode, item):
                continue
            if mode == "standard" and not (
                (path / "onnx_int8").is_dir() and (path / "config.json").is_file()
                and (path / "tokenizer.json").is_file()
            ):
                continue
            model = item
            break
        if not model and target != "auto":
            st.warning(f"Không tìm thấy mô hình phù hợp cho {mode}: {target}")
    st.session_state["vieneu_mode"] = mode
    st.session_state["_vieneu_mode_last"] = mode
    st.session_state["audio_local_model_target::vieneu"] = model or "(manual)"
    st.session_state["vieneu_model_name"] = model or get_default_vieneu_model_name(mode)


def _sync_profile_defaults(folder, defaults, reset=False):
    if reset or st.session_state.get("_selected_audio_folder") != str(folder):
        if defaults.get("mode"):
            if "_previous_voice_model" not in st.session_state:
                st.session_state["_previous_voice_model"] = {
                    k: st.session_state.get(k) for k in ("vieneu_mode", "vieneu_model_name", "audio_local_model_target::vieneu")
                }
            _apply_profile_model(defaults)
        else:
            for key, value in st.session_state.pop("_previous_voice_model", {}).items():
                if value:
                    st.session_state[key] = value
                else:
                    st.session_state.pop(key, None)
        if defaults or st.session_state.get("_using_render_defaults"):
            for role in ("male", "female", "narrator"):
                for suffix in ("", "_input"):
                    st.session_state.pop("voice_vi_" + role + suffix, None)
            st.session_state[VOICE_SPEED_MASTER_KEY] = int(defaults.get("speed", 10))
            _apply_voice_speed_master()
        st.session_state["_selected_audio_folder"] = str(folder)
        st.session_state["_using_render_defaults"] = bool(defaults)
        st.session_state["_using_story_profile"] = bool(rule_settings(defaults))


def _story_controls(folder, story):
    files = {"intro", "outro", "narration", *story["rules"], *story["ambient"].values()}
    missing = [name for name in sorted(files) if not (folder / "bgm" / (name + ".mp3")).is_file()]
    st.caption("Nhạc theo bối cảnh · Tự giảm âm khi có lời kể")
    if missing:
        st.warning("Thiếu âm thanh: " + ", ".join(missing))
    if st.button("Kiểm tra tài nguyên"):
        from audio.preset_bundle import validate

        try:
            _, report = validate(folder)
        except (OSError, ValueError) as exc:
            st.error(f"Preset không hợp lệ · {exc}")
        else:
            st.success(f"Cấu hình hợp lệ · {report['profile_id']} v{report['version']}")
            if report["missing_tracks"]:
                st.warning("Cần kiểm tra: " + ", ".join(report["missing_tracks"]))
    if st.button("Mở thư mục preset"):
        if hasattr(os, "startfile"):
            try:
                os.startfile(str(folder.resolve()))
            except OSError:
                st.code(str(folder))
        else:
            st.code(str(folder))
    return st.button("Khôi phục mặc định")


def render_settings_sidebar() -> GuiConfigBundle:
    app_defaults = AppConfig.defaults()
    profile_defaults = ProfileConfig.defaults()

    with st.sidebar:
        from studio.settings_mode import render_settings_mode

        render_settings_mode("audio")
        sidebar_slots = {section: st.empty() for section in SIDEBAR_SECTION_ORDER}
        with sidebar_slots[SidebarSection.PROFILES].container(), _expander(SidebarSection.PROFILES, expanded=False):
            profile_root = st.text_input("Thư mục hồ sơ", value=str(DEFAULT_PROFILE_ROOT))
            discovered_profiles = list_asset_profiles(profile_root)
            profile_options = ["", *discovered_profiles]
            default_profile = profile_defaults.get("asset_profile") or ""
            if default_profile not in profile_options:
                default_profile = "demo" if "demo" in profile_options else ""
            try:
                saved = _profile_preference().read_text(encoding="utf-8").strip()
                if saved in profile_options:
                    default_profile = saved
            except OSError:
                pass
            labels = {key: (read_profile_manifest(profile_root, key) or {}).get("name") or key
                      for key in discovered_profiles}
            asset_profile = st.selectbox(
                "Hồ sơ có sẵn",
                options=profile_options,
                format_func=lambda key: labels.get(key, "Không sử dụng"),
                key="story_profile",
                on_change=_remember_profile,
                index=profile_options.index(default_profile) if default_profile in profile_options else 0,
                help="Để trống nếu không dùng hồ sơ.",
            )

            manifest = read_profile_manifest(profile_root, asset_profile)
            folder = Path(profile_root) / asset_profile if asset_profile else None
            profile_defaults["bgmdir"], profile_defaults["bgm_config"], profile_defaults["abbr_map"] = preset_paths(
                profile_root, asset_profile, profile_defaults["bgmdir"],
                profile_defaults["bgm_config"], profile_defaults["abbr_map"],
            )
            defaults = read_map(folder, "render_defaults")
            story = rule_settings(defaults)
            reset = False
            if story:
                reset = _story_controls(folder, story)
                if reset:
                    for field in ("fallback", "directory", "config", "abbr", "provider"):
                        st.session_state.pop(f"story_{field}_{folder}", None)
                story_preview = st.container()
                profile_defaults["bgm"] = story.get("fallback", "")
            if story or defaults.get("mode"):
                profile_defaults["tts_provider"] = "vieneu"
            _sync_profile_defaults(folder, defaults, reset)
            if manifest:
                st.caption(f"Thông tin hồ sơ {manifest.get('profile_id', asset_profile)}")
                manifest_voices = manifest.get("voices")
                if isinstance(manifest_voices, dict):
                    for key in (
                        "voice_narrator",
                        "voice_female",
                        "voice_male",
                        "voice_en_narrator",
                        "voice_en_female",
                        "voice_en_male",
                        "vi_narrator",
                        "vi_female",
                        "vi_male",
                        "en_narrator",
                        "en_female",
                        "en_male",
                    ):
                        value = manifest_voices.get(key)
                        if isinstance(value, str) and value.strip():
                            canonical_key = {
                                "vi_narrator": "voice_narrator",
                                "vi_female": "voice_female",
                                "vi_male": "voice_male",
                                "en_narrator": "voice_en_narrator",
                                "en_female": "voice_en_female",
                                "en_male": "voice_en_male",
                            }.get(key, key)
                            profile_defaults[canonical_key] = value.strip()

            bgm_files = list_profile_bgm_files(profile_root, asset_profile) if asset_profile else []
            bgm_options = ["", *bgm_files] if bgm_files else [""]
            bgm_default = profile_defaults.get("bgm") or ("bgm_lofi.mp3" if "bgm_lofi.mp3" in bgm_options else "")
            def field_key(field):
                return f"story_{field}_{folder}" if story else None

            bgm = (
                st.selectbox(
                    "Nhạc nền dự phòng", bgm_options, key=field_key("fallback"),
                    format_func=lambda value: value or ("Tự động theo bối cảnh" if story else "—"),
                    index=bgm_options.index(bgm_default) if bgm_default in bgm_options else 0,
                )
                if bgm_files else st.text_input("Nhạc nền dự phòng", value=bgm_default)
            )
            bgmdir = st.text_input("Thư mục nhạc nền", key=field_key("directory"), value=str(profile_defaults["bgmdir"]))
            bgm_config = st.text_input(
                "Cấu hình nhạc nền", key=field_key("config"),
                value="bgm_config.json" if asset_profile and read_profile_bgm_config(profile_root, asset_profile) else (profile_defaults.get("bgm_config") or ""),
            )
            abbr_map = st.text_input("Bảng từ viết tắt", key=field_key("abbr"), value=str(profile_defaults["abbr_map"]))

        with sidebar_slots[SidebarSection.PROVIDER].container(), _expander(SidebarSection.PROVIDER, expanded=False):
            st.session_state.setdefault(
                "vieneu_device",
                _normalize_vieneu_device_choice(profile_defaults.get("vieneu_device") or app_defaults.get("vieneu_device") or "auto"),
            )
            st.session_state.setdefault(
                "vieneu_backend",
                _normalize_vieneu_backend_choice(profile_defaults.get("vieneu_backend") or app_defaults.get("vieneu_backend") or "auto"),
            )
            tts_provider_options = get_tts_provider_choices()
            default_tts = str(profile_defaults.get("tts_provider") or app_defaults["tts_provider"])
            tts_provider = st.selectbox(
                "Dịch vụ tổng hợp giọng nói",
                tts_provider_options, key=field_key("provider"),
                index=tts_provider_options.index(default_tts) if default_tts in tts_provider_options else 0,
                help="Ứng dụng tìm dịch vụ trong audio/providers.",
            )
            st.caption(get_tts_provider_descriptor(tts_provider).description)
            local_vi_notice = find_local_voice_notice(tts_provider=tts_provider, lang="vi")
            if local_vi_notice:
                render_user_message(UserMessage(level="warning", title="Lưu ý về giọng trên máy", body=local_vi_notice))
            st.session_state["vieneu_device"] = _normalize_vieneu_device_choice(st.session_state.get("vieneu_device"))
            st.selectbox(
                "Tạo âm thanh",
                list(VIENEU_RENDER_AUDIO_OPTIONS),
                index=0 if _normalize_vieneu_device_choice(st.session_state.get("vieneu_device")) == "auto" else 1,
                key="vieneu_device",
                help="Chọn thiết bị để nghe thử và kết xuất bằng VieNeu. Chế độ tự động ưu tiên GPU, sau đó đến CPU.",
            )
        st.session_state.setdefault("vieneu_core", "local")
        st.session_state.setdefault(
            "vieneu_mode",
            resolve_vieneu_ui_mode(
                st.session_state.get("vieneu_core") or "local",
                profile_defaults.get("vieneu_mode") or app_defaults.get("vieneu_mode") or "standard",
                st.session_state.get("vieneu_device"),
            ),
        )
        st.session_state.setdefault("vieneu_api_base", str(profile_defaults.get("vieneu_api_base") or app_defaults.get("vieneu_api_base") or ""))
        st.session_state.setdefault(
            "vieneu_model_name",
            _resolve_vieneu_mode_default_model(
                core=str(st.session_state.get("vieneu_core") or "local"),
                mode=str(st.session_state.get("vieneu_mode") or "standard"),
                current_model=str(profile_defaults.get("vieneu_model_name") or app_defaults.get("vieneu_model_name") or resolve_vieneu_model_name("", st.session_state.get("vieneu_mode") or "standard")),
            ),
        )
        initialize_tuning(profile_defaults, app_defaults)
        vieneu_core = normalize_vieneu_core(st.session_state.get("vieneu_core") or "local")
        vieneu_mode_requested = str(st.session_state.get("vieneu_mode") or "standard")
        vieneu_mode = resolve_vieneu_ui_mode(vieneu_core, vieneu_mode_requested, st.session_state.get("vieneu_device"))
        vieneu_api_base = str(st.session_state.get("vieneu_api_base") or "")
        if vieneu_mode != vieneu_mode_requested:
            st.session_state["vieneu_mode"] = vieneu_mode
            if not is_vieneu_mode_model_compatible(vieneu_mode, st.session_state.get("vieneu_model_name")):
                st.session_state["vieneu_model_name"] = get_default_vieneu_model_name(vieneu_mode)
        vieneu_model_name = resolve_vieneu_model_name(st.session_state.get("vieneu_model_name"), vieneu_mode)
        audio_update_target = str(provider_target_dir("audio", "vieneu", __file__))
        if tts_provider == "vieneu":
            with _expander("VieNeu TTS core", expanded=False):
                previous_vieneu_mode = str(st.session_state.get("_vieneu_mode_last") or vieneu_mode or "standard")
                previous_vieneu_model_name = str(st.session_state.get("vieneu_model_name") or "").strip()
                if str(st.session_state.get("vieneu_core") or "") not in set(VIENEU_CORE_OPTIONS):
                    st.session_state["vieneu_core"] = vieneu_core if vieneu_core in set(VIENEU_CORE_OPTIONS) else "local"
                vieneu_core = st.selectbox(
                    "Bộ máy VieNeu",
                    list(VIENEU_CORE_OPTIONS),
                    key="vieneu_core",
                    format_func=lambda value: "headless/local" if value == "local" else "remote API",
                    help="Chọn chạy trực tiếp trên máy hoặc qua API từ xa.",
                )
                if str(st.session_state.get("vieneu_mode") or "") not in set(VIENEU_MODE_OPTIONS):
                    st.session_state["vieneu_mode"] = vieneu_mode if vieneu_mode in set(VIENEU_MODE_OPTIONS) else "standard"
                vieneu_mode = st.selectbox(
                    "Chế độ VieNeu",
                    list(VIENEU_MODE_OPTIONS),
                    key="vieneu_mode",
                    help="v4 chỉ dùng qua VieNeu API; turbo/v3turbo/standard dùng runtime local hoặc API theo core đã chọn.",
                )
                previous_default_model = _resolve_vieneu_mode_default_model(
                    core=str(st.session_state.get("vieneu_core") or vieneu_core or "local"),
                    mode=previous_vieneu_mode,
                    current_model=previous_vieneu_model_name,
                )
                current_default_model = _resolve_vieneu_mode_default_model(
                    core=str(st.session_state.get("vieneu_core") or vieneu_core or "local"),
                    mode=vieneu_mode,
                    current_model=previous_vieneu_model_name,
                )
                if not previous_vieneu_model_name or previous_vieneu_model_name == previous_default_model:
                    st.session_state["vieneu_model_name"] = current_default_model
                st.session_state["_vieneu_mode_last"] = vieneu_mode
                vieneu_model_name, audio_update_target = _render_audio_local_model_picker(
                    provider_id="vieneu",
                    current_model=str(st.session_state.get("vieneu_model_name") or "").strip(),
                    mode=vieneu_mode,
                )
                if str(st.session_state.get("vieneu_backend") or "") not in set(VIENEU_BACKEND_OPTIONS):
                    st.session_state["vieneu_backend"] = "auto"
                st.selectbox(
                    "Bộ xử lý",
                    list(VIENEU_BACKEND_OPTIONS),
                    key="vieneu_backend",
                    help="auto tự chọn bộ xử lý, native dùng bộ tích hợp, lmdeploy dùng LMDeploy nếu mô hình hỗ trợ.",
                )
                vieneu_runtime_settings = _build_vieneu_runtime_settings(
                    core=vieneu_core,
                    mode=vieneu_mode,
                    api_base=vieneu_api_base,
                    model_name=vieneu_model_name,
                    local_update_target=audio_update_target,
                )
                runtime_details = get_vieneu_runtime_model_details(vieneu_runtime_settings, allow_network=False)
                st.caption(f"Mô hình đang dùng {runtime_details.get('runtime_model') or '-'}")
                st.caption(f"Bộ xử lý đang dùng {runtime_details.get('backend') or '-'} (đã chọn {runtime_details.get('backend_requested') or 'auto'})")
                if str(runtime_details.get("warning") or "").strip():
                    render_user_message(UserMessage(level="warning", title="Mô hình VieNeu đang dùng", body=str(runtime_details.get("warning") or "")))
                if vieneu_core == "local" and vieneu_mode == "standard":
                    cached_codec_snapshot = get_vieneu_cached_codec_snapshot()
                    st.caption(f"Bộ mã hóa đã lưu {cached_codec_snapshot or '-'}")
                    st.caption(f"Thư mục đích của bộ mã hóa {provider_target_dir('audio', 'vieneu_codec', __file__)}")
                    if st.button(
                        "Dùng bộ mã hóa từ bộ nhớ đệm",
                        width="stretch",
                        key="audio_adopt_cached_codec",
                        disabled=not bool(cached_codec_snapshot),
                        help="Sao chép bộ mã hóa từ bộ nhớ đệm Hugging Face vào audio/models/vieneu_codec/ để dùng ngoại tuyến.",
                    ):
                        try:
                            adopted_path = adopt_vieneu_cached_codec()
                            st.session_state["audio_provider_action_status"] = ("success", f"Adopted cached codec into {adopted_path}")
                            rerun = getattr(st, "rerun", None)
                            if callable(rerun):
                                rerun()
                        except Exception as exc:
                            st.session_state["audio_provider_action_status"] = ("error", format_runtime_error(exc))

                    cached_distilhubert_snapshot = get_vieneu_cached_distilhubert_snapshot()
                    st.caption(f"DistilHuBERT đã lưu {cached_distilhubert_snapshot or '-'}")
                    st.caption(f"Thư mục đích của DistilHuBERT {provider_target_dir('audio', 'vieneu_distilhubert', __file__)}")
                    if st.button(
                        "Dùng DistilHuBERT từ bộ nhớ đệm",
                        width="stretch",
                        key="audio_adopt_cached_distilhubert",
                        disabled=not bool(cached_distilhubert_snapshot),
                        help="Sao chép ntu-spml/distilhubert từ bộ nhớ đệm Hugging Face vào audio/models/vieneu_distilhubert/ để dùng trên máy.",
                    ):
                        try:
                            adopted_path = adopt_vieneu_cached_distilhubert()
                            st.session_state["audio_provider_action_status"] = ("success", f"Adopted cached distilhubert into {adopted_path}")
                            rerun = getattr(st, "rerun", None)
                            if callable(rerun):
                                rerun()
                        except Exception as exc:
                            st.session_state["audio_provider_action_status"] = ("error", format_runtime_error(exc))
                if vieneu_core == "remote_api":
                    if not str(st.session_state.get("vieneu_api_base") or "").strip():
                        st.session_state["vieneu_api_base"] = vieneu_api_base or DEFAULT_VIENEU_API_BASE
                    st.text_input(
                        "Địa chỉ API VieNeu",
                        help="Ví dụ http://127.0.0.1:23333/v1",
                        key="vieneu_api_base",
                    )
                    vieneu_api_base = str(st.session_state.get("vieneu_api_base") or "").strip()
                else:
                    vieneu_api_base = str(vieneu_api_base or "")
                    st.caption("Chế độ cục bộ chạy trực tiếp trên máy và không cần địa chỉ API.")

                render_tuning()

                col_test, col_refresh, col_update = st.columns([1, 1, 1])
                with col_test:
                    if st.button("Kiểm tra", width="stretch"):
                        try:
                            if tts_provider == "vieneu":
                                message = probe_vieneu_core_connection_from_settings(vieneu_runtime_settings, allow_network=False)
                            else:
                                message = "Audio: edge_tts test OK - local/system provider, no model download is required."
                            st.session_state["audio_provider_action_status"] = ("success", message)
                        except Exception as exc:
                            st.session_state["audio_provider_action_status"] = ("error", format_runtime_error(exc))
                with col_refresh:
                    if st.button("Làm mới", width="stretch"):
                        try:
                            if tts_provider == "vieneu":
                                message = refresh_vieneu_voices_from_settings(vieneu_runtime_settings, allow_network=False)
                            else:
                                local_models = list_local_models("audio", __file__)
                                message = f"Audio: refreshed edge_tts - models dir={provider_models_dir('audio', __file__)} - local assets={len(local_models)}"
                            st.session_state["audio_provider_action_status"] = ("success", message)
                            rerun = getattr(st, "rerun", None)
                            if callable(rerun):
                                rerun()
                        except Exception as exc:
                            st.session_state["audio_provider_action_status"] = ("error", format_runtime_error(exc))
                with col_update:
                    if st.button("Cập nhật", width="stretch"):
                        try:
                            if tts_provider == "vieneu":
                                message = refresh_vieneu_voices_from_settings(
                                    vieneu_runtime_settings,
                                    allow_network=True,
                                    force_reload=True,
                                )
                                message = f"{message} | Update target={audio_update_target} | Online mode was enabled temporarily to refresh cache/model assets under models/."
                            else:
                                edge_target = provider_target_dir("audio", "edge_tts", __file__)
                                message = f"Audio: edge_tts has no Update model step. Update target={edge_target}. The app only refreshes local/system voices and does not download anything from the internet."
                            st.session_state["audio_provider_action_status"] = ("success", message)
                            rerun = getattr(st, "rerun", None)
                            if callable(rerun):
                                rerun()
                        except Exception as exc:
                            st.session_state["audio_provider_action_status"] = ("error", format_runtime_error(exc))

                _render_audio_provider_status()
                render_user_message(UserMessage(level="info", title="Môi trường VieNeu", body="Bộ máy VieNeu quyết định chạy trên máy hay qua API từ xa. Chế độ quyết định nhóm mô hình và cấu hình có sẵn."))
        with sidebar_slots[SidebarSection.INPUTS_OUTPUTS].container(), _expander(SidebarSection.INPUTS_OUTPUTS, expanded=False):
            output_dir = _render_output_dir(str(app_defaults["output_dir"]))
            audio_format = st.selectbox(
                "Định dạng âm thanh",
                ["wav", "mp3"],
                index=0 if app_defaults["audio_format"] == "wav" else 1,
                help="WAV giữ chất lượng cao, MP3 có dung lượng nhỏ hơn.",
            )
            loudness_profiles = ["narration", "social_video", "broadcast"]
            current_loudness_profile = str(app_defaults.get("loudness_profile") or "narration")
            loudness_profile = st.selectbox(
                "Mức âm lượng chuẩn",
                loudness_profiles,
                index=loudness_profiles.index(current_loudness_profile) if current_loudness_profile in loudness_profiles else 0,
                help="Lời kể (narration) −16 LUFS, mạng xã hội (social_video) −14 LUFS, phát sóng (broadcast) −23 LUFS.",
            )
            output_channels = st.selectbox(
                "Kênh âm thanh đầu ra",
                [2, 1],
                index=0 if int(app_defaults.get("output_channels", 2)) == 2 else 1,
                format_func=lambda value: "Stereo" if value == 2 else "Mono",
                help="Âm thanh nổi giữ không gian nhạc nền, âm thanh đơn kênh ưu tiên giọng đọc và giảm dung lượng.",
            )
            mp3_bitrate_kbps = st.selectbox(
                "Tốc độ bit MP3",
                [128, 160, 192, 256, 320],
                index=[128, 160, 192, 256, 320].index(int(app_defaults.get("mp3_bitrate_kbps", 192))),
                disabled=audio_format != "mp3",
            )
            quality_gate = st.checkbox(
                "Kiểm tra chất lượng âm thanh",
                value=bool(app_defaults.get("quality_gate", True)),
                help="Đo âm lượng, đỉnh thực, thời lượng, tần số lấy mẫu và số kênh sau khi xuất.",
            )
            pacing_presets = ["off", "compact", "natural", "dramatic"]
            current_pacing_preset = str(app_defaults.get("pacing_preset") or "natural")
            pacing_preset = st.selectbox(
                "Nhịp đọc",
                pacing_presets,
                index=pacing_presets.index(current_pacing_preset) if current_pacing_preset in pacing_presets else 2,
                help="Khoảng nghỉ giữa các câu thay đổi theo nhịp đọc. Nhanh 350 ms, tự nhiên 550 ms, kịch tính 750 ms.",
            )
        with sidebar_slots[SidebarSection.RENDER].container(), _expander(SidebarSection.RENDER, expanded=False):
            validate_only = st.checkbox("Chỉ kiểm tra", value=bool(app_defaults["validate_only"]))
            debug_mode = st.checkbox("Chỉ gỡ lỗi (lưu các đoạn dưới dạng JSON)", value=bool(app_defaults["debug"]))
            max_concurrent_tts = st.slider(
                "Số tác vụ đọc đồng thời",
                1,
                32,
                int(app_defaults["max_concurrent_tts"]),
                help="Tăng số tác vụ có thể giúp VieNeu và Edge chạy nhanh hơn nhưng dùng nhiều CPU, RAM hoặc VRAM hơn.",
            )
            st.caption("Kích thước lô chỉ áp dụng cho VieNeu Standard/PyTorch. Turbo/GGUF xử lý từng đoạn.")

        with sidebar_slots[SidebarSection.ADVANCED].container(), _expander("Giọng đọc và xử lý âm thanh", expanded=False):
            (
                voice_narrator,
                voice_female,
                voice_male,
                voice_en_narrator,
                voice_en_female,
                voice_en_male,
            ) = _render_voice_selector_block(provider=tts_provider, profile_defaults=profile_defaults, advanced=True)

            st.session_state["voice_narrator"] = voice_narrator
            st.session_state["voice_female"] = voice_female
            st.session_state["voice_male"] = voice_male
            st.session_state["voice_en_narrator"] = voice_en_narrator
            st.session_state["voice_en_female"] = voice_en_female
            st.session_state["voice_en_male"] = voice_en_male

            st.subheader("Tùy chọn kết xuất")
            sentiment_tone = st.checkbox("Ngữ điệu cảm xúc", value=bool(app_defaults["sentiment_tone"]))
            auto_en_lines = st.checkbox("Tự nhận diện câu tiếng Anh", value=bool(app_defaults["auto_en_lines"]))
            post_fx_preset = st.selectbox("Hiệu ứng hậu kỳ", ["none", "storytelling_vi"], index=1 if app_defaults["post_fx_preset"] == "storytelling_vi" else 0)

            st.subheader("Lịch sử và xử lý theo lô")
            store_path = st.text_input("Nơi lưu lịch sử tác vụ", value=str(DEFAULT_STORE_PATH))

        with sidebar_slots[SidebarSection.RUNTIME].container(key="audio_advanced_panel"), _expander(SidebarSection.RUNTIME, expanded=False):
            ffmpeg_exe = st.text_input("Tệp thực thi FFmpeg", value=find_binary(str(app_defaults["ffmpeg_exe"])))
            ffprobe_exe = st.text_input("Tệp thực thi FFprobe", value=find_binary(str(app_defaults["ffprobe_exe"])))
            diagnostics = collect_runtime_diagnostics_for_settings(
                ffmpeg_exe,
                ffprobe_exe,
                tts_provider=tts_provider,
                vieneu_mode=resolve_vieneu_runtime_mode(
                    vieneu_core,
                    vieneu_mode,
                    st.session_state.get("vieneu_device"),
                    vieneu_model_name,
                ),
            )
            st.caption("Kiểm tra môi trường")
            for line in runtime_diagnostics_to_lines(diagnostics):
                st.caption(f"- {line}")

    vieneu_persisted_settings = _build_vieneu_persisted_settings(
        core=vieneu_core,
        mode=vieneu_mode,
        api_base=vieneu_api_base,
        model_name=vieneu_model_name,
        local_update_target=audio_update_target,
    )
    tuning = tuning_values()
    app_config = AppConfig.from_mapping({
        "ffmpeg_exe": ffmpeg_exe,
        "ffprobe_exe": ffprobe_exe,
        "output_dir": output_dir,
        "audio_format": audio_format,
        "loudness_profile": loudness_profile,
        "output_channels": output_channels,
        "mp3_bitrate_kbps": mp3_bitrate_kbps,
        "quality_gate": quality_gate,
        "pacing_preset": pacing_preset,
        "tts_provider": tts_provider,
        "validate_only": validate_only,
        "debug_mode": debug_mode,
        "sentiment_tone": sentiment_tone,
        "auto_en_lines": auto_en_lines,
        "post_fx_preset": post_fx_preset,
        "max_concurrent_tts": max_concurrent_tts,
        "store_path": store_path,
        "runtime_diagnostics": diagnostics,
        **tuning,
        **vieneu_persisted_settings,
    })
    profile_config = ProfileConfig.from_mapping({
        "profile_root": profile_root,
        "asset_profile": asset_profile,
        "bgm": bgm,
        "bgmdir": bgmdir,
        "bgm_config": bgm_config,
        "abbr_map": abbr_map,
        "tts_provider": tts_provider,
        "voice_narrator": voice_narrator,
        "voice_female": voice_female,
        "voice_male": voice_male,
        "voice_en_narrator": voice_en_narrator,
        "voice_en_female": voice_en_female,
        "voice_en_male": voice_en_male,
        **{key: st.session_state[key] for key in VOICE_SPEED_KEYS},
        **tuning,
        **vieneu_persisted_settings,
    })
    bundle = GuiConfigBundle(app=app_config, profile=profile_config)
    if story:
        with story_preview:
            st.caption(f"{voice_narrator} · {st.session_state[VOICE_SPEED_MASTER_KEY]:+d}%")
            if st.button("Nghe thử preset"):
                from audio.gui.service import preview_tts_sample
                try:
                    sample = preview_tts_sample(
                        text="Đường Tam Tạng lên đường sang Tây Trúc thỉnh kinh.",
                        settings=bundle.to_payload(), voice_choice=voice_narrator,
                        provider_override=tts_provider,
                    )
                    st.audio(str(sample))
                    if (folder / "bgm" / "narration.mp3").is_file():
                        st.audio(str(folder / "bgm" / "narration.mp3"))
                except (AudioStoryError, OSError, RuntimeError, ValueError) as exc:
                    st.warning(str(exc))
    return bundle


def get_audio_settings() -> GuiConfigBundle:
    return render_settings_sidebar()


def get_settings() -> GuiConfigBundle:
    return get_audio_settings()


def render_settings() -> GuiConfigBundle:
    return get_audio_settings()


def render_sidebar() -> GuiConfigBundle:
    return render_settings_sidebar()

