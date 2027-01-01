from unittest.mock import MagicMock

from audio.gui import tabs
from audio.runtime_diagnostics import (
    DependencyStatus,
    RuntimeDiagnosticsReport,
    ToolStatus,
)


def test_doctor_counts_availability_not_words_in_paths(monkeypatch):
    report = RuntimeDiagnosticsReport(
        tools=(ToolStatus("ffmpeg", "ffmpeg", "C:/error/ffmpeg.exe", "8", True),
               ToolStatus("ffprobe", "ffprobe", None, None, False)),
        dependencies=(DependencyStatus("vieneu", True, "1"),),
    )
    ui = MagicMock()
    ui.columns.return_value = [MagicMock() for _ in range(3)]
    monkeypatch.setattr(tabs, "st", ui)
    monkeypatch.setattr(tabs, "collect_runtime_diagnostics_for_settings", lambda *a, **k: report)
    monkeypatch.setattr(tabs, "render_runtime_diagnostics_block", MagicMock())
    tabs.render_doctor_tab({"vieneu_device": "cpu"})
    ui.columns.return_value[2].metric.assert_called_once_with("Vấn đề", 1)
    assert ui.success.call_count == 2
    assert ui.error.call_count == 1
