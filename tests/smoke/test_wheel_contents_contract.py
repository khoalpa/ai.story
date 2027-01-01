from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_wheel_contents_checker_covers_packages_assets_and_launchers() -> None:
    content = (ROOT / 'scripts' / 'check_wheel_contents.py').read_text(encoding='utf-8')
    assert "'audio/__init__.py'" in content
    assert "'studio/__init__.py'" in content
    assert "'audio/assets/profiles/demo/abbreviation_map.json'" in content
    assert "'audio/assets/profiles/demo/bgm_config.json'" in content
    assert "'audio/assets/profiles/demo/bgm/bgm_lofi.mp3'" in content
    assert "'audio/assets/profiles/demo/bgm/zone_opening.mp3'" in content
    assert "'studio/gui_entry.py'" in content

