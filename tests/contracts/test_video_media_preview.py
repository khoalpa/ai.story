from __future__ import annotations

import wave
from pathlib import Path

import pytest
from PIL import Image
from streamlit.testing.v1 import AppTest

from video.gui.media_preview import _build_test_slideshow_segments


@pytest.fixture
def preview_inputs(tmp_path):
    for name in ("cover.png", "opening.png", "outro.png"):
        Image.new("RGB", (32, 18), "blue").save(tmp_path / name)
    audio = tmp_path / "story.wav"
    with wave.open(str(audio), "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(8000)
        stream.writeframes(b"\0\0" * 8000)
    return {"scenes_dir": tmp_path, "cover": tmp_path / "cover.png", "audio": audio,
            "output": tmp_path / "video.mp4", "image_readiness": None, "summary": {}}


@pytest.mark.parametrize("endpoints", [True, False])
def test_preview_shows_inputs_gallery_and_endpoint_settings(preview_inputs, endpoints):
    app = AppTest.from_string('''
import streamlit as st
from video.gui.media_preview import render_video_preview
from video.gui.tabs import _render_image_readiness_report
from video.validation import inspect_video_image_readiness
settings = st.session_state.settings
inputs = dict(st.session_state.inputs)
inputs["image_readiness"] = inspect_video_image_readiness(
    mode="slideshow", aspect="16x9", cover=inputs["cover"], scenes_dir=inputs["scenes_dir"],
    cover_first=settings["cover_first"], outro_last=settings["outro_last"],
)
render_video_preview(settings, inputs=inputs, render_readiness=_render_image_readiness_report)
''')
    app.session_state["inputs"] = preview_inputs
    app.session_state["settings"] = {
        "mode": "slideshow", "slideshow_timeline_mode": "fixed", "slideshow_match_audio": False,
        "cover_first": endpoints, "outro_last": endpoints, "duration_per_image": 20,
    }
    app.run()
    assert not app.exception
    assert any("Thứ tự trình chiếu ảnh" == heading.value for heading in app.subheader)
    table = app.dataframe[0].value.set_index("Hạng mục")
    assert table.loc["Âm thanh", "Trạng thái"] == "Sẵn sàng"
    assert table.loc["Video đầu ra", "Trạng thái"] == "Chờ tạo"
    assert sum('class="ais-photo"' in h.proto.body for h in app.get("html")) >= 1
    readiness = app.dataframe[1].value
    expected = ["cover.png", "outro.png"] if endpoints else []
    assert readiness.loc[readiness["Hạng mục"] != "Độ phân giải", "Trạng thái"].tolist() == expected
    assert len(app.warning) == 1


def test_preview_reports_missing_media_without_throwing(tmp_path):
    app = AppTest.from_string('''
import streamlit as st
from video.gui.media_preview import render_video_preview
from video.gui.tabs import _render_image_readiness_report
from video.validation import inspect_video_image_readiness
inputs = dict(st.session_state.inputs)
inputs["image_readiness"] = inspect_video_image_readiness(
    mode="slideshow", aspect="16x9", cover=inputs["cover"], scenes_dir=inputs["scenes_dir"],
    cover_first=True, outro_last=True,
)
render_video_preview({"mode": "slideshow"}, inputs=inputs, render_readiness=_render_image_readiness_report)
''')
    app.session_state["inputs"] = {"scenes_dir": tmp_path, "cover": tmp_path / "absent.png",
                                    "audio": None, "image_readiness": None, "errors": ["Audio is missing"]}
    app.run()
    assert not app.exception
    assert any("Chưa có âm thanh để nghe thử" in item.value for item in app.info)
    assert any("Chưa thể render" in item.value for item in app.error)
    assert app.dataframe[1].value["Trạng thái"].tolist() == [
        "Thiếu ảnh mở đầu. Dùng cảnh đầu tiên.", "Thiếu outro.png. Giữ cảnh cuối.",
    ]


def test_static_preview_shows_cover(preview_inputs):
    app = AppTest.from_string('''
import streamlit as st
from video.gui.media_preview import render_video_preview
render_video_preview({"mode": "static"}, inputs=st.session_state.inputs,
                     render_readiness=lambda _: None)
''')
    app.session_state["inputs"] = preview_inputs
    app.run()
    assert not app.exception
    assert sum('class="ais-photo"' in h.proto.body for h in app.get("html")) == 1


def test_slideshow_preview_preserves_endpoint_timing(preview_inputs):
    inputs = dict(preview_inputs, audio=None)
    segments, error = _build_test_slideshow_segments(inputs, {"slideshow_timeline_mode": "fixed", "duration_per_image": 20})
    assert error is None
    assert segments[0].image == inputs["cover"]
    assert segments[-1].image == Path(inputs["scenes_dir"]) / "outro.png"
    assert segments[0].start == 0
    assert segments[-1].end == 20
    assert all(left.end == right.start for left, right in zip(segments, segments[1:]))


def test_invalid_preview_configuration_returns_readable_error(preview_inputs):
    segments, error = _build_test_slideshow_segments(preview_inputs, {"slideshow_timeline_mode": "fixed", "duration_per_image": "invalid"})
    assert not segments
    assert "invalid" in error


def test_video_custom_outro_replaces_default(preview_inputs, tmp_path):
    custom = tmp_path / "end.png"
    custom.write_bytes((Path(preview_inputs["scenes_dir"]) / "outro.png").read_bytes())
    inputs = dict(preview_inputs, audio=None, outro=custom)
    settings = {"slideshow_timeline_mode": "fixed", "duration_per_image": 20}
    segments, error = _build_test_slideshow_segments(inputs, settings)
    assert error is None
    assert [s.image.name for s in segments] == ["cover.png", "opening.png", "end.png"]
    segments, error = _build_test_slideshow_segments(inputs, dict(settings, outro_last=False))
    assert error is None
    assert [s.image.name for s in segments] == ["cover.png", "opening.png"]
