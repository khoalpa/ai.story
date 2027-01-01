"""Shared workflow intent presets for Story and Summary Studio."""

from __future__ import annotations

from copy import deepcopy
from typing import Any, Mapping

WORKFLOW_PRESETS = (
    "FICTION", "NONFICTION", "DOCUMENTARY", "ADAPTED_SOURCE", "SUMMARY_ANALYSIS",
)

PRESET_DEFINITIONS: dict[str, dict[str, Any]] = {
    "FICTION": {
        "studios": ("STORY",), "source_required": False, "citation_required": False,
        "allowed_grounding": ("FACT", "INFERENCE", "FICTIONALIZATION"),
        "description": "Sáng tác nguyên bản. Có thể bổ sung nguồn và trích dẫn.",
    },
    "NONFICTION": {
        "studios": ("STORY", "SUMMARY"), "source_required": True, "citation_required": True,
        "allowed_grounding": ("FACT", "INFERENCE"),
        "description": "Mọi khẳng định cần có nguồn hoặc được ghi rõ là suy luận.",
    },
    "DOCUMENTARY": {
        "studios": ("STORY", "SUMMARY"), "source_required": True, "citation_required": True,
        "allowed_grounding": ("FACT", "INFERENCE"),
        "description": "Phải nêu căn cứ và trích dẫn nguồn. Không thêm tình tiết hư cấu.",
    },
    "ADAPTED_SOURCE": {
        "studios": ("STORY",), "source_required": True, "citation_required": True,
        "allowed_grounding": ("FACT", "INFERENCE", "FICTIONALIZATION"),
        "description": "Chuyển thể từ tài liệu gốc. Cần nêu rõ các chi tiết hư cấu và liên kết với nguồn.",
    },
    "SUMMARY_ANALYSIS": {
        "studios": ("SUMMARY",), "source_required": True, "citation_required": True,
        "allowed_grounding": ("FACT", "INFERENCE"),
        "description": "Tóm tắt kèm phân tích, sơ đồ luận điểm và trích dẫn nguồn.",
    },
}


def preset_definition(preset: str) -> Mapping[str, Any]:
    if preset not in PRESET_DEFINITIONS:
        raise ValueError(f"Workflow preset không hỗ trợ: {preset}")
    return PRESET_DEFINITIONS[preset]


def apply_workflow_preset(
    document: Mapping[str, Any], preset: str, *, studio: str
) -> dict[str, Any]:
    """Apply schema-safe defaults to a copy; never mutate the canonical input."""
    definition = preset_definition(preset)
    if studio not in definition["studios"]:
        raise ValueError(f"Preset {preset} không áp dụng cho {studio} Studio")
    result = deepcopy(dict(document))
    meta = dict(result.get("meta") or {})
    if studio == "SUMMARY":
        if preset == "SUMMARY_ANALYSIS":
            meta.update(output_type="SUMMARY_ANALYSIS", style="CRITICAL")
        elif preset == "DOCUMENTARY":
            meta.update(output_type="SUMMARY", style="DOCUMENTARY")
        elif preset == "NONFICTION":
            meta.update(output_type="SUMMARY", source_genre="NONFICTION")
        meta["citation_style"] = meta.get("citation_style") or "MARKDOWN"
    result["meta"] = meta
    return result


def workflow_preset_issues(
    preset: str,
    *,
    studio: str,
    document: Mapping[str, Any] | None = None,
    source_record: Mapping[str, Any] | None = None,
) -> list[str]:
    definition = preset_definition(preset)
    issues: list[str] = []
    if studio not in definition["studios"]:
        return [f"Preset {preset} không áp dụng cho {studio} Studio"]
    has_context = document is not None or source_record is not None
    document = document or {}
    if definition["source_required"] and has_context:
        has_summary_sources = bool(document.get("sources"))
        has_story_sources = bool(source_record and source_record.get("sources"))
        if not (has_summary_sources or has_story_sources):
            issues.append("Preset yêu cầu ít nhất một nguồn.")
    if definition["citation_required"] and studio == "SUMMARY" and has_context:
        meta = document.get("meta")
        if not isinstance(meta, Mapping) or not meta.get("citation_style"):
            issues.append("Preset yêu cầu citation_style.")
    if source_record:
        allowed = set(definition["allowed_grounding"])
        invalid = sorted({
            str(row.get("grounding_type")) for row in source_record.get("excerpts", [])
            if isinstance(row, Mapping) and row.get("grounding_type") not in allowed
        })
        if invalid:
            issues.append("Grounding không được preset cho phép: " + ", ".join(invalid))
    return issues


def render_workflow_preset(
    st: Any, state: Any, *, studio: str, document: Mapping[str, Any] | None = None,
    source_record: Mapping[str, Any] | None = None, key: str,
) -> str:
    """Render a shared preset selector and its current requirements."""
    options = [name for name in WORKFLOW_PRESETS if studio in PRESET_DEFINITIONS[name]["studios"]]
    default = "SUMMARY_ANALYSIS" if studio == "SUMMARY" else "FICTION"
    state.setdefault(key, default)
    labels = {
        "FICTION": "Hư cấu", "NONFICTION": "Phi hư cấu", "DOCUMENTARY": "Tư liệu",
        "ADAPTED_SOURCE": "Chuyển thể", "SUMMARY_ANALYSIS": "Tóm tắt và phân tích",
    }
    preset = st.selectbox("Mẫu quy trình", options, key=key, format_func=labels.__getitem__)
    definition = preset_definition(preset)
    st.caption(definition["description"])
    issues = workflow_preset_issues(
        preset, studio=studio, document=document, source_record=source_record
    )
    if document is None and source_record is None:
        st.info("Mẫu này sẽ được áp dụng khi tạo bản nháp mới.")
    elif issues:
        st.warning(" · ".join(issues))
    else:
        st.success("Dữ liệu hiện tại đáp ứng yêu cầu cơ bản của mẫu.")
    return preset


__all__ = [
    "PRESET_DEFINITIONS", "WORKFLOW_PRESETS", "apply_workflow_preset",
    "preset_definition", "render_workflow_preset", "workflow_preset_issues",
]
