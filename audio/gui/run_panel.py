from __future__ import annotations

import json
from pathlib import Path

import streamlit as st

from audio.exceptions import AudioStoryError
from audio.gui.config_bundle import GuiConfigBundle
from audio.gui.user_messages import UserMessage, render_user_message, show_missing_input
from audio.gui.workspace_source_outputs import workspace_source_outputs
from audio.gui.workspace_state import (
    append_global_run_event,
    get_workspace_target_field,
    send_audio_to_video,
    set_audio_handoff,
    update_global_run_monitor,
)
from audio.render_job_repository import JobRepository
from audio.services.render_runtime import build_voice_maps, resolve_runtime_context
from audio.tts_provider import get_tts_provider_choices, get_tts_provider_descriptor
from audio.voice_catalog import get_voice_choices, resolve_voice_selection
from studio.project_context import PROJECT_DIRECTORY_KEY

from .helpers import (
    ProgressCollector,
    make_request,
    normalize_plain_script_text,
)
from .run_results import (
    render_final_segment_rate_debug,
    render_output_downloads,
    render_preview_table,
)
from .service import (
    _preview_voice_rate,
    _preview_voice_role,
    _preview_voice_speed_key,
    format_runtime_error,
    preview_tts_sample,
    run_audio_job,
    summarize_audio_job,
    validate_plain_text,
    validate_provider_runtime_settings,
)
from .view_models import build_audio_run_summary
from .workspace import (
    load_project_narration,
    render_project_narration_caption,
    render_workspace_tab,
    script_package_type,
)


def _apply_pending_run_plain_text() -> None:
    pending = st.session_state.pop("pending_run_plain_text", None)
    if pending is not None:
        st.session_state["last_plain_script"] = pending
        st.session_state["run_plain_text"] = pending



def run_single_job(plain_text: str, settings: dict, repository: JobRepository) -> None:  # noqa: ARG001
    if not plain_text.strip():
        show_missing_input(
            "plain script",
            hint="Prepare content in the Input tab, then try again.",
            actions=["Dán kịch bản vào mục Kết xuất hoặc đồng bộ từ mục Đầu vào.", "Chạy lại khi đã có nội dung."],
        )
        return

    normalized_text, normalized = normalize_plain_script_text(plain_text)
    if normalized:
        st.session_state["last_plain_script"] = normalized_text
        render_user_message(
            UserMessage(
                level="info",
                title="Đã chuẩn hóa kịch bản",
                body="Đã tự thêm dòng SCRIPT: trước khi chạy.",
            )
        )

    status_slot = st.empty()
    progress_slot = st.empty()
    with st.expander("Sự kiện mới nhất", expanded=False):
        event_slot = st.empty()
        log_slot = st.empty()

    collector = ProgressCollector(status_slot, progress_slot, event_slot, log_slot)

    update_global_run_monitor(app="Audio", stage="Render", status="running", progress=10, summary={"mode": settings.get("mode"), "audio_format": settings.get("audio_format")})
    append_global_run_event(app="Audio", stage="Render", status="running", message=f"mode={settings.get('mode')} format={settings.get('audio_format')}")

    try:
        validate_provider_runtime_settings(settings)
        result = run_audio_job(
            plain_text=normalized_text,
            settings=settings,
            repository=repository,
            event_sink=collector,
        )
    except (AudioStoryError, OSError, ValueError) as exc:
        error_text = format_runtime_error(exc)
        update_global_run_monitor(app="Audio", stage="Render", status="failed", progress=100, error_text=error_text, summary={"mode": settings.get("mode"), "audio_format": settings.get("audio_format")})
        append_global_run_event(app="Audio", stage="Render", status="failed", message="Audio job failed", error_text=error_text)
        status_slot.error(error_text)
        st.session_state["last_event_log"] = collector.events
        return

    summary = {**build_audio_run_summary(settings), **summarize_audio_job(result)}
    st.session_state["last_result_summary"] = summary
    st.session_state["last_preview_segments"] = list(result.preview.segments) if result.preview else []
    st.session_state["last_event_log"] = collector.events
    outputs = workspace_source_outputs(st.session_state)
    outputs.audio_output = str(summary.get("out_file") or "")
    outputs.audio_srt_output = str(summary.get("srt_path") or "")
    update_global_run_monitor(
        app="Audio",
        stage="Render",
        status="completed" if result.mode != "validate_only" or not result.validate_exit_code else "failed",
        progress=100,
        output_path=workspace_source_outputs(st.session_state).audio_output,
        error_text="\n".join(summary.get("validate_errors") or []),
        summary=summary,
    )
    append_global_run_event(
        app="Audio",
        stage="Render",
        status="completed" if result.mode != "validate_only" or not result.validate_exit_code else "failed",
        message=f"segments={summary.get('segment_count') or 0} format={summary.get('audio_format') or '-'}",
        output_path=workspace_source_outputs(st.session_state).audio_output,
        error_text="\n".join(summary.get("validate_errors") or []),
    )
    set_audio_handoff(
        audio_output_path=workspace_source_outputs(st.session_state).audio_output,
        srt_output_path=workspace_source_outputs(st.session_state).audio_srt_output,
    )
    progress_slot.progress(1.0, text="100% - Complete")
    if result.mode == "validate_only":
        if result.validate_exit_code:
            status_slot.error("Kiểm tra không đạt")
        else:
            status_slot.success("Kiểm tra thành công")
    else:
        status_slot.success(f"Đã hoàn tất ở chế độ {result.mode}")
        mix = summary.get("mix_coverage")
        if mix:
            music = mix["bgm_coverage_percent"]
            ambient = mix["ambience_coverage_percent"]
            st.caption(f"Nhạc nền {music:g}% thời lượng · Âm thanh môi trường {ambient:g}%")
            if mix.get("intro_seconds") or mix.get("outro_seconds"):
                st.caption(f"Intro {mix['intro_seconds']:g} giây · Outro {mix['outro_seconds']:g} giây · Tỷ lệ nhạc nền không tính hai clip này vào phần có nhạc.")
            if not music:
                st.warning("Bản render không có nhạc nền.")

    st.json(summary)
    render_final_segment_rate_debug()
    if summary.get("validate_errors"):
        render_user_message(
            UserMessage(
                level="error",
                title="Kiểm tra không đạt",
                body=f"Phát hiện {len(summary.get('validate_errors') or [])} lỗi trong kịch bản. Mở phần chi tiết để xem từng lỗi.",
                technical_details="\n".join(summary.get("validate_errors") or []),
            ),
            show_details=True,
        )



def _preview_voice_options(provider: str, lang: str) -> tuple[list[str], dict[str, str]]:
    ordered_values: list[str] = []
    labels: dict[str, str] = {}
    for role in ("narrator", "female", "male"):
        for item in get_voice_choices(tts_provider=provider, lang=lang, role=role):
            value = str(item.value or "").strip()
            if not value or value in labels:
                continue
            ordered_values.append(value)
            labels[value] = str(item.label or value)
    return ordered_values, labels


def _preview_tts_context_key(*, text: str, provider: str, lang: str, voice: str, settings: dict) -> str:
    setting_keys = (
        "vieneu_core",
        "vieneu_mode",
        "vieneu_api_base",
        "vieneu_model_name",
        "vieneu_device",
        "vieneu_backend",
        "vieneu_preview_temperature",
        "vieneu_preview_max_chars_chunk",
        "vieneu_preview_use_batch",
        "vieneu_preview_max_batch_size_run",
        "vieneu_preview_text_max_len",
        "voice_narrator_speed",
        "voice_female_speed",
        "voice_male_speed",
        "voice_en_narrator_speed",
        "voice_en_female_speed",
        "voice_en_male_speed",
    )
    payload = {
        "text": str(text or "").strip(),
        "provider": str(provider or "").strip(),
        "lang": str(lang or "").strip(),
        "voice": str(voice or "").strip(),
        "settings": {key: settings.get(key) for key in setting_keys},
    }
    return json.dumps(payload, ensure_ascii=True, sort_keys=True, default=str)


def _render_tts_preview_card(settings: dict) -> None:
    st.subheader("Nghe thử giọng đọc")
    st.caption("Nghe thử một câu bằng giọng và dịch vụ đã chọn trước khi tạo toàn bộ âm thanh.")

    preview_text = st.text_input(
        "Câu nghe thử",
        key="preview_tts_text",
    )
    default_provider = str(st.session_state.get("preview_tts_provider") or settings.get("tts_provider") or "")
    provider_options = get_tts_provider_choices()
    if default_provider not in provider_options:
        default_provider = provider_options[0] if provider_options else "edge"
    provider_index = provider_options.index(default_provider) if default_provider in provider_options else 0

    col1, col2, col3, col4 = st.columns(4)
    with col1:
        preview_provider = st.selectbox("Dịch vụ tổng hợp giọng nói", provider_options, index=provider_index, key="preview_tts_provider")
    with col2:
        preview_lang = st.selectbox("Ngôn ngữ", ["vi", "en"], key="preview_tts_lang")
    preview_voice_values, preview_voice_labels = _preview_voice_options(preview_provider, preview_lang)
    default_voice = str(
        st.session_state.get("preview_tts_voice")
        or (settings.get("voice_en_narrator") if preview_lang == "en" else settings.get("voice_narrator"))
        or ""
    ).strip()
    selected_voice = resolve_voice_selection(
        default_voice,
        tts_provider=preview_provider,
        lang=preview_lang,
        role="narrator",
        fallback=preview_voice_values[0] if preview_voice_values else default_voice,
    )
    with col3:
        if preview_voice_values:
            default_index = preview_voice_values.index(selected_voice) if selected_voice in preview_voice_values else 0
            preview_voice = st.selectbox(
                "Chọn giọng đọc",
                options=preview_voice_values,
                index=default_index,
                format_func=lambda value: preview_voice_labels.get(value, value),
                key="preview_tts_voice",
            )
        else:
            preview_voice = st.text_input("Chọn giọng đọc", value=selected_voice, key="preview_tts_voice")
    inferred_role = _preview_voice_role(preview_provider, preview_lang, preview_voice)
    speed_key = _preview_voice_speed_key(preview_lang, inferred_role)
    speed_value = _preview_voice_rate(settings, preview_lang, inferred_role)
    preview_context_key = _preview_tts_context_key(
        text=preview_text,
        provider=preview_provider,
        lang=preview_lang,
        voice=preview_voice,
        settings=settings,
    )
    st.caption(f"Vai nghe thử `{inferred_role}` | nguồn tốc độ `{speed_key}` = `{speed_value}`")
    with col4:
        if st.button("Nghe thử một câu", width="stretch"):
            try:
                audio_path = preview_tts_sample(
                    text=preview_text,
                    settings=settings,
                    lang=preview_lang,
                    voice_choice=preview_voice,
                    provider_override=preview_provider,
                )
            except (AudioStoryError, OSError, ValueError) as exc:
                st.session_state["last_preview_audio_error"] = format_runtime_error(exc)
                st.session_state["last_preview_audio_path"] = ""
                st.session_state["last_preview_audio_context"] = preview_context_key
            else:
                st.session_state["last_preview_audio_error"] = ""
                st.session_state["last_preview_audio_path"] = str(audio_path)
                st.session_state["last_preview_audio_context"] = preview_context_key


    provider_desc = get_tts_provider_descriptor(preview_provider)
    st.caption(f"Dịch vụ nghe thử hiện tại {provider_desc.label} - {provider_desc.description}")
    if preview_provider != str(settings.get("tts_provider") or ""):
        render_user_message(
            UserMessage(
                level="info",
                title="Bản nghe thử đang dùng dịch vụ khác",
                body="Giọng mặc định và cấu hình lấy từ thanh bên. Hãy kiểm tra mã giọng nếu bạn đổi dịch vụ.",
            )
        )

    result_matches_context = st.session_state.get("last_preview_audio_context", "") == preview_context_key
    preview_error = st.session_state.get("last_preview_audio_error", "") if result_matches_context else ""
    if preview_error:
        render_user_message(
            UserMessage(
                level="error",
                title="Không tạo được bản nghe thử",
                body="Kiểm tra dịch vụ, giọng đọc và cấu hình môi trường trước khi thử lại.",
                technical_details=str(preview_error),
            ),
            show_details=True,
        )
    preview_audio_path = st.session_state.get("last_preview_audio_path", "") if result_matches_context else ""
    if preview_audio_path and Path(preview_audio_path).is_file():
        audio_file = Path(preview_audio_path)
        st.audio(str(audio_file))
        st.download_button(
            "Tải bản nghe thử WAV",
            data=audio_file.read_bytes(),
            file_name=audio_file.name,
            mime="audio/wav",
            width="stretch",
        )



def render_input_tab() -> None:
    render_workspace_tab()


def render_test_tts_tab(settings: dict) -> None:
    _render_tts_preview_card(settings)




def _describe_runtime_voice_source(configured_value: str, runtime_value: str, profile_defaults: dict[str, str], *profile_keys: str) -> str:
    if configured_value == runtime_value:
        return "GUI/default"
    for key in profile_keys:
        candidate = str(profile_defaults.get(key) or "").strip()
        if candidate and candidate == runtime_value:
            return f"profile:{key}"
    return "runtime override"


def _settings_to_payload(settings: object) -> dict:
    if settings is None:
        return {}
    if isinstance(settings, dict):
        return dict(settings)
    to_payload = getattr(settings, "to_payload", None)
    if callable(to_payload):
        payload = to_payload()
        if isinstance(payload, dict):
            return dict(payload)
    get_payload = getattr(settings, "get", None)
    if callable(get_payload):
        try:
            probe_keys = (
                "tts_provider",
                "vieneu_core",
                "vieneu_mode",
                "vieneu_api_base",
                "vieneu_model_name",
                "voice_narrator",
                "voice_female",
                "voice_male",
                "voice_en_narrator",
                "voice_en_female",
                "voice_en_male",
                "voice_narrator_speed",
                "voice_female_speed",
                "voice_male_speed",
                "voice_en_narrator_speed",
                "voice_en_female_speed",
                "voice_en_male_speed",
                "output_dir",
                "audio_format",
                "mode",
            )
            return {key: get_payload(key) for key in probe_keys if get_payload(key) is not None}
        except Exception:
            return {}
    return {}



def _build_runtime_preview_settings(settings: object) -> dict:
    merged = _settings_to_payload(settings)
    live_key_aliases = {
        "tts_provider": ("tts_provider",),
        "vieneu_core": ("vieneu_core",),
        "vieneu_mode": ("vieneu_mode",),
        "vieneu_api_base": ("vieneu_api_base",),
        "vieneu_model_name": ("vieneu_model_name",),
        "voice_narrator": ("voice_narrator", "voice_vi_narrator"),
        "voice_female": ("voice_female", "voice_vi_female"),
        "voice_male": ("voice_male", "voice_vi_male"),
        "voice_en_narrator": ("voice_en_narrator", "voice_en_narrator_key"),
        "voice_en_female": ("voice_en_female", "voice_en_female_key"),
        "voice_en_male": ("voice_en_male", "voice_en_male_key"),
        "voice_narrator_speed": ("voice_narrator_speed",),
        "voice_female_speed": ("voice_female_speed",),
        "voice_male_speed": ("voice_male_speed",),
        "voice_en_narrator_speed": ("voice_en_narrator_speed",),
        "voice_en_female_speed": ("voice_en_female_speed",),
        "voice_en_male_speed": ("voice_en_male_speed",),
    }
    for canonical_key, session_keys in live_key_aliases.items():
        for session_key in session_keys:
            if session_key in st.session_state:
                value = st.session_state.get(session_key)
                if value is not None:
                    merged[canonical_key] = value
                    break
    return merged



def _resolve_runtime_voice_preview(settings: dict) -> tuple[dict[str, object] | None, str | None]:
    try:
        preview_settings = _build_runtime_preview_settings(settings)
        request = make_request(
            input_path=Path("runtime_voice_preview.txt"),
            output_dir=Path(str(preview_settings.get("output_dir") or ".")),
            settings=preview_settings,
        )
        args = request.to_namespace()
        runtime_ctx = resolve_runtime_context(args)
        voice_maps = build_voice_maps(args, runtime_ctx.profile_voice_defaults)
        profile_defaults = dict(runtime_ctx.profile_voice_defaults or {})
        rows = [
            {
                "slot": "VI narrator",
                "gui": str(request.voice_narrator),
                "runtime": str(voice_maps.voice_map_vi.get("narrator") or ""),
                "source": _describe_runtime_voice_source(
                    str(request.voice_narrator),
                    str(voice_maps.voice_map_vi.get("narrator") or ""),
                    profile_defaults,
                    "vi_narrator",
                    "voice_narrator",
                ),
            },
            {
                "slot": "VI female",
                "gui": str(request.voice_female),
                "runtime": str(voice_maps.voice_map_vi.get("female") or ""),
                "source": _describe_runtime_voice_source(
                    str(request.voice_female),
                    str(voice_maps.voice_map_vi.get("female") or ""),
                    profile_defaults,
                    "vi_female",
                    "voice_female",
                ),
            },
            {
                "slot": "VI male",
                "gui": str(request.voice_male),
                "runtime": str(voice_maps.voice_map_vi.get("male") or ""),
                "source": _describe_runtime_voice_source(
                    str(request.voice_male),
                    str(voice_maps.voice_map_vi.get("male") or ""),
                    profile_defaults,
                    "vi_male",
                    "voice_male",
                ),
            },
            {
                "slot": "EN narrator",
                "gui": str(request.voice_en_narrator),
                "runtime": str(voice_maps.voice_map_en.get("narrator") or ""),
                "source": _describe_runtime_voice_source(
                    str(request.voice_en_narrator),
                    str(voice_maps.voice_map_en.get("narrator") or ""),
                    profile_defaults,
                    "en_narrator",
                    "voice_en_narrator",
                ),
            },
            {
                "slot": "EN female",
                "gui": str(request.voice_en_female),
                "runtime": str(voice_maps.voice_map_en.get("female") or ""),
                "source": _describe_runtime_voice_source(
                    str(request.voice_en_female),
                    str(voice_maps.voice_map_en.get("female") or ""),
                    profile_defaults,
                    "en_female",
                    "voice_en_female",
                ),
            },
            {
                "slot": "EN male",
                "gui": str(request.voice_en_male),
                "runtime": str(voice_maps.voice_map_en.get("male") or ""),
                "source": _describe_runtime_voice_source(
                    str(request.voice_en_male),
                    str(voice_maps.voice_map_en.get("male") or ""),
                    profile_defaults,
                    "en_male",
                    "voice_en_male",
                ),
            },
        ]
        payload = {
            "provider": str(getattr(request, "tts_provider", "") or ""),
            "vieneu_mode": str(getattr(request, "vieneu_mode", "") or ""),
            "vieneu_model_name": str(getattr(request, "vieneu_model_name", "") or ""),
            "asset_profile": str(getattr(request, "asset_profile", "") or ""),
            "rows": rows,
            "vi_effective": {
                "narrator": str(voice_maps.voice_map_vi.get("narrator") or ""),
                "female": str(voice_maps.voice_map_vi.get("female") or ""),
                "male": str(voice_maps.voice_map_vi.get("male") or ""),
            },
            "en_effective": {
                "narrator": str(voice_maps.voice_map_en.get("narrator") or ""),
                "female": str(voice_maps.voice_map_en.get("female") or ""),
                "male": str(voice_maps.voice_map_en.get("male") or ""),
            },
        }
        return payload, None
    except Exception as exc:
        return None, format_runtime_error(exc)


def _render_audio_focus_hint() -> None:
    if st.session_state.get("workspace_active_app") != "Audio":
        return
    if st.session_state.get("audio_embedded_view_selector") != "run":
        return
    target_field = str(get_workspace_target_field("Audio", "") or "").strip()
    if not target_field:
        return
    mapping = {"plain_script": "Plain script", "doctor": "Audio Doctor"}
    st.info(f"Deep-link target: {mapping.get(target_field, target_field)}")

def _has_music(text, settings):
    from audio.profile_story import Soundtrack, read_map
    from audio.services.render_script import prepare_segments

    request = make_request(input_path=Path("music_preview.txt"), output_dir=Path("."),
                           settings=_build_runtime_preview_settings(settings))
    ctx = resolve_runtime_context(request.to_namespace())
    plan = prepare_segments(text, bgm_fallback=request.bgm, runtime_ctx=ctx)
    tracks = Soundtrack(read_map(ctx.profile_dir, "render_defaults"), ctx.bgm_dir)
    for segment in plan.segments:
        if segment.text.strip():
            tracks.apply(segment, 0)
            if segment.bgm and (ctx.bgm_dir / segment.bgm).is_file():
                return True
    return False


def render_run_tab(settings: dict | GuiConfigBundle, repository: JobRepository) -> None:
    _apply_pending_run_plain_text()

    _render_audio_focus_hint()

    root = Path(str(st.session_state.get(PROJECT_DIRECTORY_KEY) or "output")).expanduser()
    if (root / "package.json").is_file():
        if st.button("Nạp lời kể từ gói dự án", key="audio_run_load_project_narration"):
            try:
                metadata = load_project_narration(st.session_state, root)
            except (OSError, ValueError, TypeError, AttributeError) as exc:
                st.error(f"Không thể nạp lời kể từ gói: {exc}")
            else:
                st.session_state["run_plain_text"] = metadata["plain_script"]
                render_project_narration_caption(metadata)

    if not st.session_state.get("run_plain_text"):
        st.session_state["run_plain_text"] = (st.session_state.get("last_plain_script") or st.session_state.get("plain_script_text") or "")

    plain_text = st.text_area(
        "Kịch bản để tạo âm thanh",
        height=340,
        key="run_plain_text",
    )
    package_type = script_package_type(st.session_state, root, plain_text)
    st.session_state["last_plain_script"] = plain_text

    st.caption("Giọng đọc thực tế sau khi kết hợp thiết lập và asset profile")
    runtime_voice_preview, runtime_voice_error = _resolve_runtime_voice_preview(settings)
    if runtime_voice_preview:
        provider = str(runtime_voice_preview.get("provider") or "").strip().lower()
        effective_mode = str(runtime_voice_preview.get("vieneu_mode") or "").strip() or "-"
        effective_model = str(runtime_voice_preview.get("vieneu_model_name") or "").strip() or "-"
        vi_effective = dict(runtime_voice_preview.get("vi_effective") or {})
        en_effective = dict(runtime_voice_preview.get("en_effective") or {})
        rows = list(runtime_voice_preview.get("rows") or [])

        if provider == "vieneu":
            st.markdown("\n".join(
                    [
                        "**Effective VieNeu mode**",
                        f"- mode: `{effective_mode}`",
                        f"- model: `{effective_model}`",
                        f"- VI map: narrator=`{vi_effective.get('narrator', '')}`, female=`{vi_effective.get('female', '')}`, male=`{vi_effective.get('male', '')}`",
                        f"- EN map: narrator=`{en_effective.get('narrator', '')}`, female=`{en_effective.get('female', '')}`, male=`{en_effective.get('male', '')}`",
                    ]
                )
            )
        else:
            st.markdown("\n".join(
                    [
                        "**Effective TTS runtime**",
                        f"- provider: `{provider or '-'}`",
                        "- VieNeu mode: not applicable for the current provider",
                    ]
                )
            )

        st.dataframe(rows, width="stretch", height=248)
    elif runtime_voice_error:
        render_user_message(
            UserMessage(
                level="warning",
                title="Không xác định được giọng nghe thử",
                body="Bạn vẫn có thể kết xuất âm thanh khi chưa có bản nghe thử.",
                technical_details=str(runtime_voice_error),
            ),
            show_details=True,
        )

    run_summary = build_audio_run_summary(settings)
    if plain_text.strip():
        try:
            if not _has_music(normalize_plain_script_text(plain_text)[0], settings):
                st.warning("Kịch bản đang tắt nhạc hoặc không tìm thấy nhạc nền. Kiểm tra BGM dir, BGM config và BGM fallback trước khi render.")
        except (AudioStoryError, OSError, ValueError) as exc:
            st.warning(f"Không thể kiểm tra nhạc nền trước khi render. {exc}")
    st.markdown("#### Xác nhận trước khi render")
    summary_columns = st.columns(4)
    summary_columns[0].metric("Kịch bản", f"{len(plain_text.split()):,} từ" if plain_text.strip() else "Chưa có")
    summary_columns[1].metric("Nhà cung cấp", str(run_summary.get("tts_provider") or "—"))
    summary_columns[2].metric("Định dạng", str(run_summary.get("audio_format") or "—").upper())
    summary_columns[3].metric("Nhịp đọc", str(run_summary.get("pacing_preset") or "—"))
    with st.expander("Cấu hình và runtime chi tiết", expanded=False):
        st.json(run_summary)
        diagnostics = settings.get("runtime_diagnostics")
        if diagnostics:
            st.caption("Môi trường chạy")
            st.json(diagnostics.as_dict())

    if st.button("Kiểm tra nhanh", width="stretch", disabled=not plain_text.strip()):
        normalized_text, normalized = normalize_plain_script_text(plain_text)
        if normalized:
            st.session_state["pending_run_plain_text"] = normalized_text
            render_user_message(
                UserMessage(
                    level="info",
                    title="Đã chuẩn hóa kịch bản",
                    body="Đã tự thêm dòng SCRIPT: trước khi kiểm tra.",
                )
            )
        exit_code, errors, warnings = validate_plain_text(normalized_text, package_type=package_type)
        if exit_code:
            render_user_message(
                UserMessage(
                    level="error",
                    title="Kiểm tra nhanh không đạt",
                    body=f"Phát hiện {len(errors)} lỗi trong kịch bản. Mở phần chi tiết để xem từng lỗi.",
                    technical_details="\n".join(errors),
                ),
                show_details=True,
            )
        else:
            st.success(f"Kiểm tra đạt. Số cảnh báo {warnings}")

    if st.button("Tạo âm thanh", type="primary", width="stretch", disabled=not plain_text.strip()):
        normalized_text, normalized = normalize_plain_script_text(plain_text)
        if normalized:
            st.session_state["pending_run_plain_text"] = normalized_text
        job_settings = _settings_to_payload(settings)
        job_settings["package_type"] = package_type
        run_single_job(normalized_text, job_settings, repository)

    summary = st.session_state.get("last_result_summary")
    if summary:
        st.divider()
        st.subheader("Kết quả gần nhất")
        output_name = summary.get("out_file_name") or Path(str(summary.get("out_file") or "")).name
        if output_name:
            st.caption(f"Tệp đầu ra {output_name}")
        with st.expander("Chi tiết kỹ thuật của kết quả", expanded=False):
            st.json(summary)

        handoff_cols = st.columns([1.2, 1.0])
        with handoff_cols[0]:
            if st.button("Gửi sang Video", width="stretch", key="send_audio_to_video_btn"):
                send_audio_to_video(
                    audio_output_path=str(summary.get("out_file") or ""),
                    srt_output_path=str(summary.get("srt_path") or ""),
                )
                st.success("Đã gửi audio và phụ đề sang Video Studio.")
                st.rerun()
        with handoff_cols[1]:
            st.checkbox(
                "Khóa Video theo bản bàn giao Audio",
                key="video_lock_to_audio_handoff",
                help="Video tự cập nhật âm thanh và phụ đề mới nhất từ mục Âm thanh.",
            )

        render_output_downloads(summary)



def render_preview_tab() -> None:
    summary = st.session_state.get("last_result_summary")
    if summary:
        top = st.columns(4)
        top[0].metric("Phân đoạn", summary.get("segment_count") or 0)
        top[1].metric("Thời lượng dự kiến", summary.get("estimated_duration") or "-")
        top[2].metric("Chế độ", summary.get("mode") or "-")
        top[3].metric("Định dạng", str(summary.get("audio_format") or "-").upper())
    render_preview_table()

    events = st.session_state.get("last_event_log", [])
    if events:
        with st.expander(f"Nhật ký sự kiện · {len(events)} mục", expanded=False):
            st.code(json.dumps(events, ensure_ascii=False, indent=2), language="json")
