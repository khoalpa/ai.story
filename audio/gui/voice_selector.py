from __future__ import annotations

import streamlit as st

from audio.voice_catalog import (
    get_voice_choices,
    resolve_voice_selection,
)

from .vieneu_preferences import (
    _normalize_vieneu_backend_choice as _normalize_vieneu_backend_choice,
)
from .vieneu_preferences import (
    _normalize_vieneu_device_choice as _normalize_vieneu_device_choice,
)
from .voice_speed_controls import (
    VOICE_EN_FEMALE_SPEED_KEY,
    VOICE_EN_MALE_SPEED_KEY,
    VOICE_EN_NARRATOR_SPEED_KEY,
    VOICE_FEMALE_SPEED_KEY,
    VOICE_MALE_SPEED_KEY,
    VOICE_NARRATOR_SPEED_KEY,
)
from .voice_speed_controls import (
    render_voice_speed_master as _render_voice_speed_master,
)
from .voice_speed_controls import (
    render_voice_speed_slider as _render_voice_speed_slider,
)


def _voice_selectbox(
    label: str,
    *,
    provider: str,
    lang: str,
    role: str,
    current_value: str,
    fallback: str,
    key: str,
    allow_custom_input: bool = False,
) -> str:
    choices = list(get_voice_choices(tts_provider=provider, lang=lang, role=role))
    values = [item.value for item in choices]
    labels = {item.value: item.label for item in choices}
    selected = resolve_voice_selection(current_value, tts_provider=provider, lang=lang, role=role, fallback=fallback)
    if not values:
        return st.text_input(label, value=current_value or fallback, key=f"{key}_input")

    resolved_default = selected if selected in values else values[0]
    signature_key = f"{key}__options_signature"
    default_key = f"{key}__resolved_default"

    prior_selected = str(st.session_state.get(key) or "").strip()
    prior_default = str(st.session_state.get(default_key) or "").strip()
    options_signature = "|".join(values)
    options_changed = str(st.session_state.get(signature_key) or "") != options_signature

    if key not in st.session_state:
        st.session_state[key] = resolved_default
    elif prior_selected and prior_selected not in values:
        st.session_state[key] = resolve_voice_selection(
            prior_selected,
            tts_provider=provider,
            lang=lang,
            role=role,
            fallback=resolved_default,
        )
        if str(st.session_state.get(key) or "").strip() not in values:
            st.session_state[key] = resolved_default
    elif prior_selected == prior_default and prior_default != resolved_default:
        st.session_state[key] = resolved_default
    elif options_changed and prior_selected == prior_default:
        st.session_state[key] = resolved_default

    if str(st.session_state.get(key) or "").strip() not in values:
        st.session_state[key] = resolved_default

    st.session_state[signature_key] = options_signature
    st.session_state[default_key] = resolved_default

    selected_value = st.selectbox(
        label,
        options=values,
        format_func=lambda value: labels.get(value, value),
        key=key,
    )
    if not allow_custom_input:
        st.session_state.pop(f"{key}_override", None)
        st.session_state.pop(f"{key}_input", None)
        return str(selected_value).strip()
    override = st.text_input(
        f"{label} tùy chỉnh",
        value="" if selected_value in values else (current_value or ""),
        help="Để trống để dùng giọng đã chọn. Chỉ nhập tên hoặc mã giọng nếu giọng đó chưa có trong danh sách.",
        key=f"{key}_override",
    )
    return str(override or selected_value).strip()


def _render_voice_selector_block(*, provider: str, profile_defaults: dict, advanced: bool) -> tuple[str, str, str, str, str, str]:
    defaults = dict(profile_defaults or {})
    if advanced:
        st.header("Giọng đọc mặc định")
    else:
        st.subheader("Giọng đọc mặc định")
        st.caption("Danh sách giọng tự cập nhật theo dịch vụ đã chọn. Cài SDK VieNeu để dùng các giọng có sẵn.")

    master_speed = _render_voice_speed_master()

    voice_narrator = _voice_selectbox(
        "Người kể · Tiếng Việt",
        provider=provider,
        lang="vi",
        role="narrator",
        current_value=str(defaults["voice_narrator"]),
        fallback=str(defaults["voice_narrator"]),
        key="voice_vi_narrator",
        allow_custom_input=False,
    )
    _render_voice_speed_slider(
        key=VOICE_NARRATOR_SPEED_KEY,
        default_value=master_speed,
    )
    voice_female = _voice_selectbox(
        "Giọng nữ · Tiếng Việt",
        provider=provider,
        lang="vi",
        role="female",
        current_value=str(defaults["voice_female"]),
        fallback=str(defaults["voice_female"]),
        key="voice_vi_female",
        allow_custom_input=False,
    )
    _render_voice_speed_slider(
        key=VOICE_FEMALE_SPEED_KEY,
        default_value=master_speed,
    )
    voice_male = _voice_selectbox(
        "Giọng nam · Tiếng Việt",
        provider=provider,
        lang="vi",
        role="male",
        current_value=str(defaults["voice_male"]),
        fallback=str(defaults["voice_male"]),
        key="voice_vi_male",
        allow_custom_input=False,
    )
    _render_voice_speed_slider(
        key=VOICE_MALE_SPEED_KEY,
        default_value=master_speed,
    )
    voice_en_narrator = _voice_selectbox(
        "Người kể · Tiếng Anh",
        provider=provider,
        lang="en",
        role="narrator",
        current_value=str(defaults["voice_en_narrator"]),
        fallback=str(defaults["voice_en_narrator"]),
        key="voice_en_narrator_key",
        allow_custom_input=False,
    )
    _render_voice_speed_slider(
        key=VOICE_EN_NARRATOR_SPEED_KEY,
        default_value=master_speed,
    )
    voice_en_female = _voice_selectbox(
        "Giọng nữ · Tiếng Anh",
        provider=provider,
        lang="en",
        role="female",
        current_value=str(defaults["voice_en_female"]),
        fallback=str(defaults["voice_en_female"]),
        key="voice_en_female_key",
        allow_custom_input=False,
    )
    _render_voice_speed_slider(
        key=VOICE_EN_FEMALE_SPEED_KEY,
        default_value=master_speed,
    )
    voice_en_male = _voice_selectbox(
        "Giọng nam · Tiếng Anh",
        provider=provider,
        lang="en",
        role="male",
        current_value=str(defaults["voice_en_male"]),
        fallback=str(defaults["voice_en_male"]),
        key="voice_en_male_key",
        allow_custom_input=False,
    )
    _render_voice_speed_slider(
        key=VOICE_EN_MALE_SPEED_KEY,
        default_value=master_speed,
    )
    return (
        voice_narrator,
        voice_female,
        voice_male,
        voice_en_narrator,
        voice_en_female,
        voice_en_male,
    )


