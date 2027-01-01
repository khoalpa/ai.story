from pathlib import Path

from streamlit.testing.v1 import AppTest

from studio.project_context import PROJECT_DIRECTORY_KEY, initialize_project_directory
from studio.recent_projects import history_file, recent_projects


def test_recent_navigation(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.chdir(tmp_path)

    def launch():
        return AppTest.from_string(
            "from studio.overview import render_overview\nrender_overview()", default_timeout=30
        ).run()

    app = launch()
    assert not app.exception
    assert not history_file().exists()
    projects = [tmp_path / f"[TDK-{i}] Tây Du Ký" for i in range(4)]
    for path in projects:
        path.mkdir()
        app.text_input[0].input(str(path)).run()
        assert not app.exception
    a, b, c, d = projects
    assert recent_projects() == [d, c, b]
    assert a.is_dir()
    app.button(key=f"studio_recent_{b}").click().run()
    assert not app.exception
    assert recent_projects() == [b, d, c]
    assert app.text_input[0].value == str(b)
    for key in ("story_studio_directory", "audio_output_dir", "video_input_root"):
        assert app.session_state[key] == str(b)
    app.text_input[0].input("  ").run()
    assert app.error and recent_projects() == [b, d, c]
    assert launch().text_input[0].value == str(b)
    b.rmdir()
    assert launch().text_input[0].value == str(d)


def test_invalid_history(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    history_file().parent.mkdir()
    history_file().write_text("{", encoding="utf-8")
    state = {}
    initialize_project_directory(state)
    assert Path(state[PROJECT_DIRECTORY_KEY]) == tmp_path / "output"
