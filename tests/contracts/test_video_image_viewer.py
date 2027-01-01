import json
import re
from html import unescape

from PIL import Image
from streamlit.testing.v1 import AppTest


def test_client_gallery_uses_selected_index_and_media_urls(tmp_path):
    path = tmp_path / "scene.png"
    Image.new("RGB", (1200, 800)).save(path)
    app = AppTest.from_string("""
import streamlit as st
from video.gui.image_viewer import image_preview
image_preview(st.session_state.slides, 1, "test", "scene")
""")
    app.session_state.slides = [(tmp_path / "missing.png", ""), (path, "00:01-00:09")]
    app.run()
    assert not app.exception and not app.button
    html = app.get("html")[0].proto
    assert html.unsafe_allow_javascript
    assert "trigger.addEventListener('click'" in html.body
    assert "document.addEventListener('click'" not in html.body
    assert 'data-index="1"' in html.body
    slides = json.loads(unescape(re.search(r'data-slides="([^"]+)"', html.body)[1]))
    assert slides[0][2] == ""
    assert slides[1][:2] == ["scene.png", "00:01-00:09"]
    assert "/media/" in slides[1][2]
    assert "data:image/png" not in html.body
    assert str(tmp_path) not in html.body


def test_caption_and_timing_are_escaped(tmp_path):
    path = tmp_path / "portrait.png"
    Image.new("RGB", (900, 1600)).save(path)
    app = AppTest.from_string("""
import streamlit as st
from video.gui.image_viewer import image_preview
image_preview([(st.session_state.path, st.session_state.label)], 0, "test", st.session_state.label)
""")
    app.session_state.path = path
    app.session_state.label = '"><script>unexpected()</script>'
    app.run()
    assert not app.exception
    body = app.get("html")[0].proto.body
    assert body.count("<script>") == 1
    assert "&lt;script&gt;" in body
