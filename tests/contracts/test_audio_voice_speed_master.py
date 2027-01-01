from __future__ import annotations

import importlib

from streamlit.testing.v1 import AppTest


def test_voice_speed_sliders_start_at_ten_percent_and_stay_in_sync() -> None:
    app = AppTest.from_string("""
from audio.gui.voice_speed_controls import (
    VOICE_SPEED_KEYS, render_voice_speed_master, render_voice_speed_slider,
)

master_speed = render_voice_speed_master()
for key in VOICE_SPEED_KEYS:
    render_voice_speed_slider(key=key, default_value=master_speed)
""").run()

    assert not app.exception
    assert [slider.label for slider in app.slider] == ["Tốc độ chung cho các giọng", *(["Tốc độ"] * 6)]
    assert [slider.value for slider in app.slider] == [10] * 7
    assert {slider.proto.format for slider in app.slider} == {"%d%%"}

    app.slider[1].set_value(5).run()
    assert [slider.value for slider in app.slider][:3] == [10, 5, 10]

    app.slider[0].set_value(35).run()
    assert [slider.value for slider in app.slider] == [35] * 7


def test_voice_speed_master_updates_all_six_voice_speeds() -> None:
    settings = importlib.import_module("audio.gui.settings")
    state = {settings.VOICE_SPEED_MASTER_KEY: 35}

    settings._apply_voice_speed_master(state)

    assert len(settings.VOICE_SPEED_KEYS) == 6
    assert {state[key] for key in settings.VOICE_SPEED_KEYS} == {35}


def test_voice_speed_master_clamps_invalid_range() -> None:
    settings = importlib.import_module("audio.gui.settings")
    state = {settings.VOICE_SPEED_MASTER_KEY: 150}

    settings._apply_voice_speed_master(state)

    assert state[settings.VOICE_SPEED_MASTER_KEY] == 100
    assert {state[key] for key in settings.VOICE_SPEED_KEYS} == {100}
