"""Summary content, narration, visual plan and export editors."""

from __future__ import annotations

import io
import json
import zipfile
from typing import Any, Mapping

from studio.artifact_validation import strict_json_bytes
from studio.studio_core import (
    render_dependency_notice,
)
from studio.summary_editing import replace_summary_rows
from studio.summary_exports import affected_artifacts, export_citations
from studio.summary_package import (
    PROJECTION_TARGETS,
    build_summary_package_bytes,
    canonical_json_bytes,
    project_summary_artifacts,
)
from studio.summary_preview import estimate_summary_timing, preview_projection_mapping
from studio.summary_visual import build_summary_visual_plan, visual_density
from studio.summary_visual_schema import validate_summary_visual_plan

SUMMARY_EDITOR_PENDING_KEY = "summary_json_editor_pending"


def queue_summary_editor_update(state: Any, text: str) -> None:
    """Queue canonical text for the next run, before the editor widget exists."""
    state[SUMMARY_EDITOR_PENDING_KEY] = text


def _records(value: Any) -> list[dict[str, Any]]:
    if hasattr(value, "to_dict"):
        return [dict(row) for row in value.to_dict("records")]
    return [dict(row) for row in value]


def _render_claims(st: Any, document: Mapping[str, Any]) -> None:
    field = st.selectbox(
        "Bảng dữ liệu",
        ("claims", "claim_relations", "numeric_facts", "glossary"),
        key="summary_editor_table",
        format_func={"claims": "Luận điểm", "claim_relations": "Quan hệ giữa các luận điểm",
                     "numeric_facts": "Số liệu", "glossary": "Thuật ngữ"}.__getitem__,
    )
    edited = st.data_editor(
        document[field],
        num_rows="dynamic",
        hide_index=True,
        width="stretch",
        key=f"summary_data_editor_{field}",
    )
    if st.button("Áp dụng thay đổi bảng", key=f"summary_apply_{field}"):
        try:
            updated = replace_summary_rows(document, field, _records(edited))
        except (TypeError, ValueError) as exc:
            st.error(str(exc))
        else:
            queue_summary_editor_update(
                st.session_state, canonical_json_bytes(updated).decode("utf-8")
            )
            st.session_state.pop("summary_projection_files", None)
            st.session_state.pop("summary_package_bytes", None)
            st.session_state.pop("summary_visual_plan", None)
            st.rerun()


def _render_narration(st: Any, document: Mapping[str, Any]) -> None:
    rate = st.number_input(
        "Tốc độ ước tính (từ/phút)",
        min_value=50,
        max_value=300,
        value=150,
        step=5,
        key="summary_narration_rate",
    )
    timing = estimate_summary_timing(document, rate_per_minute=float(rate))
    columns = st.columns(4)
    columns[0].metric("Số từ", timing["word_count"])
    columns[1].metric("Ước tính", f"{timing['estimated_minutes']:.2f} phút")
    columns[2].metric(
        "Mục tiêu",
        f"{timing['target_minutes']} phút" if timing["target_minutes"] else "—",
    )
    columns[3].metric(
        "Chênh lệch",
        f"{timing['delta_percent']}%" if timing["delta_percent"] is not None else "—",
    )

    edited = st.data_editor(
        document["narration"],
        num_rows="dynamic",
        hide_index=True,
        width="stretch",
        key="summary_narration_editor",
    )
    if st.button("Áp dụng lời đọc", type="primary"):
        try:
            updated = replace_summary_rows(document, "narration", _records(edited))
        except (TypeError, ValueError) as exc:
            st.error(str(exc))
        else:
            invalidated = affected_artifacts(["narration"])
            st.session_state["summary_invalidated_artifacts"] = invalidated
            queue_summary_editor_update(
                st.session_state, canonical_json_bytes(updated).decode("utf-8")
            )
            st.session_state.pop("summary_projection_files", None)
            st.session_state.pop("summary_package_bytes", None)
            st.session_state.pop("summary_projection_preview", None)
            st.session_state.pop("summary_visual_plan", None)
            st.rerun()
    invalidated = st.session_state.get("summary_invalidated_artifacts", ())
    if invalidated:
        render_dependency_notice(st, invalidated)

    if st.button("Preview narration → zone → scene → clip"):
        try:
            st.session_state["summary_projection_preview"] = preview_projection_mapping(
                document
            )
        except ValueError as exc:
            st.error(str(exc))
    preview = st.session_state.get("summary_projection_preview", [])
    if preview:
        st.dataframe(preview, hide_index=True, width="stretch")
    narration = "\n\n".join(str(row["text"]) for row in document["narration"]) + "\n"
    st.download_button(
        "Tải summary_narration.txt",
        narration.encode("utf-8"),
        file_name="summary_narration.txt",
        mime="text/plain",
    )


def _render_visual_plan(st: Any, document: Mapping[str, Any]) -> None:
    plan = st.session_state.get("summary_visual_plan")
    if not isinstance(plan, Mapping) or validate_summary_visual_plan(plan, document):
        plan = build_summary_visual_plan(document)
        st.session_state["summary_visual_plan"] = plan

    timing = estimate_summary_timing(document)
    density = visual_density(document, plan, timing["estimated_minutes"])
    columns = st.columns(3)
    columns[0].metric("Cảnh", density["scene_count"])
    columns[1].metric("Giây/scene", f"{density['seconds_per_scene']:.1f}")
    target_density = density["target_density_seconds"]
    columns[2].metric("Mục tiêu", f"{target_density} giây" if target_density else "—")
    st.caption(
        "DATA_CHART phải liên kết ít nhất một numeric_fact_id; các scene khác có thể "
        "dùng số liệu khi cần."
    )
    edited = st.data_editor(
        plan["scenes"],
        num_rows="dynamic",
        hide_index=True,
        width="stretch",
        key="summary_visual_scene_editor",
    )
    if st.button("Áp dụng Scene plan", type="primary"):
        candidate = dict(plan)
        candidate["scenes"] = _records(edited)
        errors = validate_summary_visual_plan(candidate, document)
        if errors:
            st.error(f"Scene plan chưa hợp lệ · {len(errors)} lỗi")
            for error in errors:
                st.write(f"- {error}")
        else:
            st.session_state["summary_visual_plan"] = candidate
            st.session_state["summary_invalidated_artifacts"] = affected_artifacts(
                ["scene"]
            )
            st.session_state.pop("summary_projection_files", None)
            st.session_state.pop("summary_package_bytes", None)
            st.success(
                "Đã áp dụng Scene plan; projection và package cũ đã bị vô hiệu hóa."
            )
            st.rerun()
    st.download_button(
        "Tải summary_visual_plan.json",
        canonical_json_bytes(plan),
        file_name="summary_visual_plan.json",
        mime="application/json",
    )


def _render_exports(st: Any, document: Mapping[str, Any]) -> None:
    citation_style = st.selectbox(
        "Kiểu trích dẫn",
        ("MARKDOWN", "APA", "MLA", "CHICAGO", "BIBTEX"),
        index=0,
        key="summary_citation_style",
    )
    citations = export_citations(document, citation_style)
    st.code(citations or "Không có nguồn để xuất citation.", language=None)
    st.download_button(
        "Tải citation",
        citations.encode("utf-8"),
        file_name="summary_citations.bib"
        if citation_style == "BIBTEX"
        else "summary_citations.md",
        mime="text/plain",
    )

    targets = st.multiselect(
        "Đích xuất dữ liệu",
        PROJECTION_TARGETS,
        default=list(PROJECTION_TARGETS),
        key="summary_projection_targets",
        format_func={"story": "Truyện", "visual": "Kế hoạch hình ảnh",
                     "image": "Ảnh", "video": "Video"}.__getitem__,
    )
    if st.button("Tạo projection", type="primary", disabled=not targets):
        try:
            st.session_state["summary_projection_files"] = project_summary_artifacts(
                document, targets, st.session_state.get("summary_visual_plan")
            )
        except ValueError as exc:
            st.error(str(exc))
    projected = st.session_state.get("summary_projection_files", {})
    if projected:
        st.success(f"Đã tạo {len(projected)} artifact và chạy validator đích.")
        for name, raw in projected.items():
            st.download_button(
                f"Tải {name}",
                raw,
                file_name=name,
                mime="application/json",
                key=f"summary_download_{name}",
            )

    st.markdown("#### Ảnh render và kiểm định")
    landscape_uploads = st.file_uploader(
        "Ảnh landscape bắt buộc",
        type=["png"],
        accept_multiple_files=True,
        key="summary_landscape_uploads",
    )
    portrait_uploads = st.file_uploader(
        "Ảnh portrait tùy chọn",
        type=["png"],
        accept_multiple_files=True,
        key="summary_portrait_uploads",
    )
    review_upload = st.file_uploader(
        "Media review đã duyệt", type=["json"], key="summary_media_review_upload"
    )
    media = {
        f"{orientation}/{upload.name}": upload.getvalue()
        for orientation, uploads in (
            ("landscape", landscape_uploads),
            ("portrait", portrait_uploads),
        )
        for upload in uploads
    }
    media_review = None
    if review_upload is not None:
        try:
            media_review = strict_json_bytes(review_upload.getvalue())
        except (UnicodeError, ValueError, json.JSONDecodeError) as exc:
            st.error(f"Media review không hợp lệ: {exc}")

    if st.button("Build và audit summary_package.zip", disabled=not targets):
        try:
            st.session_state["summary_package_bytes"] = build_summary_package_bytes(
                document,
                targets,
                st.session_state.get("summary_visual_plan"),
                media=media,
                media_review=media_review,
            )
        except (OSError, ValueError) as exc:
            st.error(str(exc))
    package = st.session_state.get("summary_package_bytes")
    if isinstance(package, bytes):
        with zipfile.ZipFile(io.BytesIO(package)) as archive:
            package_status = json.loads(archive.read("summary_manifest.json"))["status"]
        if package_status == "COMPLETE":
            st.success("Package COMPLETE: đủ ảnh bắt buộc, review PASS và audit đạt.")
        else:
            st.warning(
                f"Package {package_status}: audit cấu trúc đạt nhưng media chưa hoàn tất."
            )
        st.download_button(
            "Tải summary_package.zip",
            package,
            file_name="summary_package.zip",
            mime="application/zip",
        )
