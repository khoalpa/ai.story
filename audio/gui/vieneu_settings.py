"""Local model selection and VieNeu provider configuration."""

from __future__ import annotations

import streamlit as st

from audio.adapters.tts_core import (
    get_default_vieneu_local_target,
    get_default_vieneu_model_name,
    get_first_vieneu_local_model,
    list_vieneu_local_models,
)
from audio.gui.tuning import TEMPERATURE_DEFAULTS, temperature
from audio.gui.user_messages import UserMessage, render_user_message
from audio.model_store import (
    list_local_targets,
    provider_target_dir,
)

from .service import (
    resolve_vieneu_runtime_mode,
)


def _render_audio_local_model_picker(*, provider_id: str, current_model: str, mode: str) -> tuple[str, str]:
    target_dir = provider_target_dir("audio", provider_id, __file__)
    local_targets = list(list_vieneu_local_models(mode=mode, max_depth=4)) if provider_id == "vieneu" else list_local_targets("audio", __file__, provider_id=provider_id, max_depth=4)
    options = ["(manual)", *local_targets]
    key = f"audio_local_model_target::{provider_id}"

    def _format_local_target_label(value: str) -> str:
        if value == "(manual)":
            return "(manual)"
        normalized = str(value or "").strip().replace("\\", "/").rstrip("/")
        name = normalized.rsplit("/", 1)[-1] if normalized else str(value or "").strip()
        if provider_id == "vieneu":
            if mode == "standard":
                family = "standard"
            elif mode in {"turbo", "fast", "cuda", "turbo_gpu", "xpu"}:
                family = "turbo"
            else:
                family = mode
            return f"{family} | {name}"
        return name

    request_key = f"use_first_local_model_request::{provider_id}"
    if st.session_state.pop(request_key, False):
        first_local = get_first_vieneu_local_model(mode=mode) if provider_id == "vieneu" else (local_targets[0] if local_targets else "")
        if first_local:
            st.session_state[key] = first_local
            if provider_id == "vieneu":
                st.session_state["vieneu_model_name"] = first_local
        else:
            st.session_state["audio_provider_action_status"] = ("warning", f"No suitable local model was found for mode={mode} in {target_dir}")

    selected = str(st.session_state.get(key) or "(manual)")
    normalized_current = str(current_model or "").strip().replace("\\", "/")
    available_targets = {str(item).strip().replace("\\", "/") for item in local_targets}
    if normalized_current and normalized_current in available_targets and selected == "(manual)":
        selected = normalized_current
        st.session_state[key] = selected
    if selected not in options:
        selected = "(manual)"
        st.session_state[key] = selected

    selected = st.selectbox(
        "Mô hình trên máy",
        options=options,
        index=options.index(selected),
        key=key,
        format_func=_format_local_target_label,
        help="Chọn mô hình đã có trong audio/models/vieneu/.",
    )
    st.caption(f"Update target: {target_dir}")
    if local_targets:
        preview_targets = ", ".join(_format_local_target_label(item) for item in local_targets[:6])
        st.caption(f"Scanned local targets ({mode}): {preview_targets}{' ...' if len(local_targets) > 6 else ''}")
    else:
        st.caption(f"No suitable local model was found for mode={mode} in {target_dir}")

    def _request_use_first_local_model() -> None:
        st.session_state[request_key] = True


    if selected != "(manual)":
        st.session_state["vieneu_model_name"] = selected
    else:
        st.session_state.setdefault("vieneu_model_name", current_model)
    manual_value = st.text_input(
        "Mô hình hoặc kho VieNeu",
        key="vieneu_model_name",
        help="Turbo dùng GGUF, Standard dùng mô hình tương thích PyTorch. Khi dùng API từ xa, tên mô hình được gửi tới máy chủ.",
    )

    st.button(
        "Dùng mô hình đầu tiên trên máy",
        width="stretch",
        key=f"use_first_local_model::{provider_id}",
        on_click=_request_use_first_local_model,
    )
    return (selected if selected != "(manual)" else str(manual_value).strip()), str(target_dir)


def _resolve_vieneu_mode_default_model(*, core: str, mode: str, current_model: str) -> str:
    clean_current = str(current_model or "").strip()
    repo_default = get_default_vieneu_model_name(mode)
    local_default = get_default_vieneu_local_target(mode)
    local_default_path = provider_target_dir("audio", "vieneu", __file__) / local_default
    first_local = get_first_vieneu_local_model(mode=mode)
    local_placeholders = {
        get_default_vieneu_local_target("standard"),
        get_default_vieneu_local_target("turbo"),
    }
    repo_placeholders = {
        get_default_vieneu_model_name("standard"),
        get_default_vieneu_model_name("turbo"),
    }
    if core == "local":
        preferred_local = local_default if local_default_path.exists() else str(first_local or "").strip()
        if preferred_local and (not clean_current or clean_current in repo_placeholders or clean_current in local_placeholders):
            return preferred_local
    if not clean_current or clean_current == get_default_vieneu_model_name("standard"):
        return repo_default
    return clean_current


def _render_audio_provider_status() -> None:
    payload = st.session_state.get("audio_provider_action_status")
    if not isinstance(payload, tuple) or len(payload) != 2:
        return
    level, message = payload
    render_user_message(UserMessage(level=str(level or "info"), title="Audio provider", body=str(message or "")))


def _build_vieneu_runtime_settings(
    *,
    core: str,
    mode: str,
    api_base: str,
    model_name: str,
    local_update_target: str = "",
) -> dict[str, object]:
    return {
        "vieneu_core": core,
        "vieneu_mode": mode,
        "vieneu_api_base": api_base,
        "vieneu_model_name": model_name,
        "vieneu_device": st.session_state.get("vieneu_device"),
        "vieneu_backend": st.session_state.get("vieneu_backend"),
        "local_update_target": local_update_target,
    }


def _build_vieneu_persisted_settings(
    *,
    core: str,
    mode: str,
    api_base: str,
    model_name: str,
    local_update_target: str = "",
) -> dict[str, object]:
    return {
        "vieneu_core": core,
        "vieneu_mode": resolve_vieneu_runtime_mode(
            core,
            mode,
            st.session_state.get("vieneu_device"),
            model_name,
        ),
        "vieneu_api_base": api_base,
        "vieneu_model_name": model_name,
        "vieneu_device": st.session_state.get("vieneu_device"),
        "vieneu_backend": st.session_state.get("vieneu_backend"),
        "local_update_target": local_update_target,
    }


_TUNING_DEFAULTS = {
    **TEMPERATURE_DEFAULTS,
    "vieneu_preview_max_chars_chunk": 160,
    "vieneu_preview_text_max_len": 100,
    "vieneu_preview_use_batch": False,
    "vieneu_preview_max_batch_size_run": 1,
    "vieneu_render_max_chars_chunk": 240,
    "vieneu_render_use_batch": False,
    "vieneu_render_max_batch_size_run": 1,
}


def initialize_tuning(profile: dict, app: dict) -> None:
    for key, default in _TUNING_DEFAULTS.items():
        if st.session_state.get(key) is not None:
            continue
        if key.endswith("_temperature"):
            value = temperature(key, profile, app)
        elif isinstance(default, bool):
            value = bool(profile.get(key) if profile.get(key) is not None else app.get(key, default))
        else:
            value = int(profile.get(key) or app.get(key) or default)
        st.session_state[key] = value


def tuning_values() -> dict:
    return {key: st.session_state[key] for key in _TUNING_DEFAULTS}


def render_tuning() -> None:
    with st.container(key="audio_advanced_tuning"), st.expander("Tinh chỉnh giọng VieNeu"):
        st.caption("Áp dụng riêng cho nghe thử và kết xuất toàn bộ.")
        for column, mode, title in zip(st.columns(2), ("preview", "render"), ("Nghe thử", "Kết xuất")):
            prefix = f"vieneu_{mode}_"
            with column:
                st.markdown(f"#### {title}")
                st.number_input(f"{title} · Độ ngẫu nhiên", min_value=0.0, max_value=2.0,
                                step=0.05, key=prefix + "temperature")
                st.number_input(
                    f"{title} · Số ký tự mỗi đoạn", min_value=1,
                    max_value=2000 if mode == "preview" else 4000, step=10,
                    key=prefix + "max_chars_chunk",
                    help="Khi kết xuất, mỗi đoạn có tối đa 160 ký tự để hạn chế mất tiếng."
                    if mode == "render" else None,
                )
                if mode == "preview":
                    st.number_input("Nghe thử · Độ dài tối đa", min_value=1, max_value=2000,
                                    step=10, key=prefix + "text_max_len")
                batch = st.checkbox(f"{title} · Xử lý theo lô", key=prefix + "use_batch")
                st.number_input(f"{title} · Kích thước lô", min_value=1, max_value=64,
                                step=1, key=prefix + "max_batch_size_run", disabled=not batch)
