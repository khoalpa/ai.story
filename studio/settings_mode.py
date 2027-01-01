"""Shared sidebar display preference. Keep hidden widgets mounted to retain edits."""


def render_settings_mode(app: str) -> None:
    import streamlit as st

    key = f"{app}_settings_mode"
    options = ("Cơ bản", "Nâng cao")
    choice = st.radio(
        "Chế độ cài đặt", options, horizontal=True, key=f"_{key}",
        index=options.index(st.session_state.get(key, options[0])),
        help="Chế độ cơ bản ẩn các thông số kỹ thuật và giữ nguyên giá trị đã chọn.",
    )
    st.session_state[key] = choice
    if choice == options[0]:
        st.html(
            f"<style>.st-key-{app}_advanced_panel, .st-key-{app}_advanced_tuning"
            "{display:none!important}</style>"
        )
