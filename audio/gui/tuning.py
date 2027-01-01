"""VieNeu settings shared by the sidebar, preview and render paths."""

from collections.abc import Mapping
from typing import Any

TEMPERATURE_DEFAULTS = {"vieneu_preview_temperature": 0.6, "vieneu_render_temperature": 0.7}


def temperature(key: str, *sources: Mapping[str, Any]) -> float:
    for source in sources:
        value = source.get(key)
        if value is not None:
            return float(value)
    return TEMPERATURE_DEFAULTS[key]
