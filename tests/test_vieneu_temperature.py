import pytest

from audio.gui.service import _get_vieneu_preview_config, _get_vieneu_render_config
from audio.gui.tuning import temperature


@pytest.mark.parametrize(("mode", "config", "default"), [
    ("preview", _get_vieneu_preview_config, 0.6),
    ("render", _get_vieneu_render_config, 0.7),
])
def test_temperature_precedence(mode, config, default):
    key = f"vieneu_{mode}_temperature"
    for value in (0.0, 0.1, 2.0):
        assert config({key: value})["temperature"] == value
        assert temperature(key, {key: value}, {key: 1.0}) == value
    assert temperature(key, {key: None}, {key: 0.0}) == 0.0
    assert config({})["temperature"] == config({key: None})["temperature"] == default


def test_tuning_uses_profile_defaults_and_preserves_edits():
    from streamlit.testing.v1 import AppTest

    app = AppTest.from_string("""
from audio.gui.vieneu_settings import initialize_tuning, render_tuning, tuning_values
import streamlit as st

initialize_tuning({"vieneu_preview_temperature": 0.0, "vieneu_render_use_batch": False},
                  {"vieneu_render_use_batch": True})
render_tuning()
st.session_state["result"] = tuning_values()
""").run()
    assert not app.exception
    assert app.number_input(key="vieneu_preview_temperature").value == 0.0
    assert app.number_input(key="vieneu_render_max_batch_size_run").disabled
    app.number_input(key="vieneu_render_temperature").set_value(0.0)
    app.checkbox(key="vieneu_render_use_batch").check().run()
    assert not app.exception
    assert not app.number_input(key="vieneu_render_max_batch_size_run").disabled
    assert app.session_state["result"]["vieneu_render_temperature"] == 0.0
