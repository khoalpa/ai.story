from __future__ import annotations

import pytest

from audio.story_package_v416 import (
    parse_story_text,
    validate_story,
)


@pytest.mark.parametrize("raw", [
    '{}', '[]', '{"x":1,"x":2}', '{"x":NaN}', '{"x":Infinity}', '{"x":1e400}', '\ufeff{}', '{',
])
def test_story_parser_rejects_noncanonical_json(raw):
    with pytest.raises(ValueError):
        parse_story_text(raw)


def test_story_root_must_be_an_object():
    assert validate_story(None) == ["Root phải là object."]
