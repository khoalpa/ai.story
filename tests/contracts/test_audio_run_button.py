from unittest.mock import MagicMock

import pytest

from audio.app_config import AppConfig
from audio.gui import run_panel
from audio.gui.config_bundle import GuiConfigBundle
from audio.profile_config import ProfileConfig


@pytest.mark.parametrize("package_type", ["STORY", "SUMMARY"])
@pytest.mark.parametrize("use_bundle", [True, False])
def test_render_button_passes_job_settings(monkeypatch, package_type, use_bundle):
    bundle = GuiConfigBundle(AppConfig.from_mapping({}), ProfileConfig.from_mapping({}))
    original = bundle.to_payload()
    settings = bundle if use_bundle else dict(original)
    ui = MagicMock()
    ui.session_state = {run_panel.PROJECT_DIRECTORY_KEY: "unused"}
    ui.text_area.return_value = "SCRIPT: Hello"
    ui.button.side_effect = lambda label, **kw: label == "Tạo âm thanh"
    ui.columns.side_effect = lambda spec: [MagicMock() for _ in range(spec if isinstance(spec, int) else len(spec))]
    job = MagicMock()
    monkeypatch.setattr(run_panel, "st", ui)
    monkeypatch.setattr(run_panel, "_render_audio_focus_hint", lambda: None)
    monkeypatch.setattr(run_panel, "_resolve_runtime_voice_preview", lambda _: (None, None))
    monkeypatch.setattr(run_panel, "_has_music", lambda *_: True)
    monkeypatch.setattr(run_panel, "script_package_type", lambda *_: package_type)
    monkeypatch.setattr(run_panel, "run_single_job", job)

    repository = MagicMock()
    run_panel.render_run_tab(settings, repository)

    job.assert_called_once_with(run_panel.normalize_plain_script_text(ui.text_area.return_value)[0],
                                {**original, "package_type": package_type}, repository)
    assert (bundle.to_payload() if use_bundle else settings) == original
