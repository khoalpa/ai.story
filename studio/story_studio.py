"""Unified authoring, validation, quality, continuity, and tools workspace."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from typing import Any, BinaryIO, Mapping

from audio.gui.story_editor import DRAFT_KEY, render_story_editor
from studio.audio_delivery_report import (
    PRODUCTION_FILES,
    load_audio_delivery,
    read_audio_delivery_override,
    render_audio_delivery,
)
from studio.character_pack import render_character_pack_workspace
from studio.image_prompt_validation import render_image_prompt_plan
from studio.package_quality_report import (
    _items,
    _object,
    _read_report,
)
from studio.package_snapshot import render_package_snapshot_dry_run
from studio.project_assets import inspect_report_bindings, render_project_assets
from studio.project_context import (
    STORY_DIRECTORY_KEY,
    STORY_DIRECTORY_WIDGET_KEY,
    choose_story_directory,
    prepare_story_directory_widget,
    project_directory_has_files,
)
from studio.project_review import (
    inspect_selected_workflow,
    required_report_keys,
    review_package,
    story_production_status,
    verification_source_label,
)
from studio.project_tools import render_project_tools_workspace
from studio.prompt_contract import is_v5_prompt_version
from studio.series_anchor_report import (
    _validate_series_anchor,
    render_series_anchor_report,
)
from studio.story_catalog_views import render_story_catalog_workspace
from studio.story_editing import replace_story_rows, update_story_meta
from studio.story_images import render_aspect_cover_gallery
from studio.story_ingestion import build_story_draft_from_source
from studio.story_mapping import (
    story_affected_artifacts,
    story_mapping_issues,
    story_projection_mapping,
)
from studio.story_projection_views import render_story_draft_projection
from studio.story_repetition import analyze_story_repetition
from studio.story_report import _validate_story, render_story_report
from studio.story_sources import (
    CITATION_STYLES,
    build_story_source_record,
    export_story_citation,
    replace_story_source_rows,
    story_grounding_audit,
    story_source_bytes,
    update_story_source,
)
from studio.story_validation_report import (
    render_story_validation_report,
)
from studio.studio_core import render_dependency_notice, render_status_dashboard
from studio.summary_ingestion import extract_source
from studio.ui_components import render_empty_state
from studio.video_delivery_report import (
    apply_video_report_override,
    discover_video_report_names,
    load_video_deliveries,
    render_video_deliveries,
    video_report_identity,
)
from studio.workflow_lineage import build_story_lineage, render_workflow_lineage
from studio.workflow_package import WORKFLOW_FILES, read_json
from studio.workflow_presets import apply_workflow_preset, render_workflow_preset
from studio.workflow_views import (
    render_video_plan,
    render_visual_bible,
    render_workflow_summary,
    render_workflow_workspace,
)

REPORT_SPECS = {
    "story": ("story.json", "Nội dung", _validate_story),
    "validation": ("validation_report.json", "Kiểm định", None),
    "anchor": ("series_anchor.json", "Series", _validate_series_anchor),
}

STORY_STUDIO_SECTIONS = (
    "Trạng thái gói",
    "Gói & quy trình",
    "Nội dung",
    "Kiểm định",
    "Chất lượng",
    "Visual Bible",
    "Bộ ảnh nhân vật",
    "Kế hoạch ảnh",
    "Tài nguyên",
    "Kế hoạch video",
    "Âm thanh & phụ đề",
    "Video đầu ra",
    "Series",
    "Danh mục truyện",
    "Công cụ",
)

STORY_STUDIO_GROUPS = {
    "Biên tập": ("Nội dung", "Series", "Visual Bible"),
    "Kiểm định": ("Kiểm định", "Chất lượng"),
    "Hình ảnh": ("Bộ ảnh nhân vật", "Kế hoạch ảnh", "Tài nguyên"),
    "Bàn giao": (
        "Trạng thái gói",
        "Gói & quy trình",
        "Kế hoạch video",
        "Âm thanh & phụ đề",
        "Video đầu ra",
        "Danh mục truyện",
        "Công cụ",
    ),
}

STORY_STUDIO_SECTION_INTROS = {
    "Gói & quy trình": (
        "Gói truyện & quy trình",
        "Kiểm tra manifest, ZIP, bytes kế thừa và bằng chứng theo từng stage; không sửa gói nguồn.",
    ),
    "Visual Bible": (
        "Visual Bible · lineage Stage 2",
        "Tra cứu kế hoạch hình ảnh và khóa continuity; được giữ read-only trong gói Stage 2–4.",
    ),
    "Bộ ảnh nhân vật": (
        "Character Image Pack",
        "Kiểm bộ bốn ảnh mỗi nhân vật và tạo repair snapshot Stage 2 khi liên kết FRONT có chủ đích.",
    ),
    "Kế hoạch ảnh": (
        "Kế hoạch prompt ảnh Stage 1",
        "Kiểm source hash, asset links và prompt ngang/dọc trước khi tạo ảnh.",
    ),
    "Kế hoạch video": (
        "Kế hoạch video",
        "Trong v5 đây là artifact Stage 1; gói v4 legacy có thể đặt ở Stage 4.",
    ),
    "Tài nguyên": (
        "Tài nguyên dự án",
        "Duyệt ảnh nhân vật, so sánh ngang/dọc và đối chiếu kích thước, SHA-256.",
    ),
    "Trạng thái gói": (
        "Trạng thái gói truyện",
        "Kiểm tra độ đầy đủ, mức độ sẵn sàng và các điều kiện bàn giao của gói truyện.",
    ),
    "Nội dung": (
        "Nội dung truyện",
        "Đọc kịch bản theo vùng truyện và tra cứu dàn ý, nhân vật, giọng đọc, môi trường.",
    ),
    "Kiểm định": (
        "Kiểm định truyện",
        "Xem cổng kiểm định, chất lượng cảnh, lỗi đã tinh chỉnh và bằng chứng kỹ thuật.",
    ),
    "Chất lượng": (
        "Chất lượng gói",
        "Đánh giá kết luận xuất bản, điểm theo tiêu chí, tài nguyên ảnh và lỗi chặn.",
    ),
    "Âm thanh & phụ đề": (
        "Âm thanh & phụ đề",
        "Nghe audio, kiểm tra loudness, đọc timeline phụ đề và xác minh gói bàn giao video.",
    ),
    "Video đầu ra": (
        "Video đầu ra",
        "Xem từng phiên bản video, kết quả kiểm định hình ảnh, phụ đề và mức độ sẵn sàng xuất bản.",
    ),
    "Series": (
        "Series & Continuity",
        "Theo dõi canon, đầu mối, hệ quả và yêu cầu bắt buộc cho tập tiếp theo.",
    ),
    "Công cụ": (
        "Công cụ dự án",
        "Kiểm tra dữ liệu kỹ thuật, JSON nguồn và các lệnh QA cấp repository.",
    ),
    "Danh mục truyện": (
        "Danh mục các gói truyện",
        "Quét thư mục, gom các stage của cùng một truyện và xuất story_catalog.json để kiểm tra trùng lặp trước khi sáng tác.",
    ),
}

STORY_STUDIO_SECTION_ANCHORS = {
    "Trạng thái gói": "story-studio-package-status",
    "Gói & quy trình": "story-studio-package-workflow",
    "Bộ ảnh nhân vật": "story-studio-character-image-pack",
    "Kế hoạch ảnh": "story-studio-image-prompts",
    "Nội dung": "story-studio-content",
    "Kiểm định": "story-studio-validation",
    "Chất lượng": "story-studio-quality",
    "Tài nguyên": "story-studio-assets",
    "Visual Bible": "story-studio-visual-bible",
    "Kế hoạch video": "story-studio-video-plan",
    "Âm thanh & phụ đề": "story-studio-audio-subtitles",
    "Video đầu ra": "story-studio-video-output",
    "Series": "story-studio-series",
    "Công cụ": "story-studio-tools",
    "Danh mục truyện": "story-studio-catalog",
}


def load_story_package(directory: Path) -> tuple[dict[str, Any], dict[str, str]]:
    """Load all recognized reports from a directory and return per-file diagnostics."""
    reports: dict[str, Any] = {}
    statuses: dict[str, str] = {}
    if not directory.is_dir():
        keys = (*REPORT_SPECS, *PRODUCTION_FILES)
        return reports, {key: "Không tìm thấy thư mục" for key in keys}
    for key, (filename, _label, validator) in REPORT_SPECS.items():
        path = directory / filename
        if not path.is_file():
            statuses[key] = "Thiếu"
            continue
        try:
            report = _read_report(path)
            if validator is not None:
                validator(report)
        except (OSError, ValueError) as exc:
            statuses[key] = f"Không hợp lệ: {exc}"
            continue
        reports[key] = report
        statuses[key] = "Có dữ liệu"
    for key, filename in WORKFLOW_FILES.items():
        path = directory / filename
        if not path.is_file():
            statuses[key] = "Thiếu"
            continue
        try:
            if path.stat().st_size > 5 * 1024 * 1024:
                raise ValueError("JSON vượt giới hạn 5 MiB")
            reports[key] = read_json(path.read_bytes())
            statuses[key] = "Có dữ liệu"
        except (OSError, ValueError, RecursionError) as exc:
            statuses[key] = f"Không hợp lệ: {exc}"
    manifest = _object(reports.get("workflow"))
    manifest_stage = manifest.get("stage")
    stage = (
        f"STAGE{manifest_stage}"
        if type(manifest_stage) is int and manifest_stage in range(1, 5)
        else None
    )
    is_v5 = is_v5_prompt_version(manifest.get("prompt_version"))
    for key, applicable in (
        ("quality", stage in {"STAGE3", "STAGE4"}),
        ("image_prompts", is_v5),
        ("visual_bible", stage in {"STAGE2", "STAGE3", "STAGE4"}),
        ("video_prompts", is_v5 or stage == "STAGE4"),
    ):
        if (
            stage in {"STAGE1", "STAGE2", "STAGE3", "STAGE4"}
            and not applicable
            and statuses.get(key) == "Thiếu"
        ):
            statuses[key] = (
                f"Không thuộc gói {stage.replace('STAGE', 'Stage ')} · lineage Visual Bible bắt buộc từ Stage 2"
                if key == "visual_bible"
                else "Chưa áp dụng ở stage này"
            )
    story_profile = _object(_object(reports.get("story")).get("meta")).get("profile")
    manifest_has_anchor = any(
        row.get("path") == "series_anchor.json"
        for row in _items(_object(reports.get("workflow")).get("files"))
    )
    if (
        statuses.get("anchor") == "Thiếu"
        and story_profile != "SERIAL_DETECTIVE"
        and not manifest_has_anchor
    ):
        statuses["anchor"] = "Không áp dụng"
    production, production_statuses = load_audio_delivery(directory)
    reports.update(production)
    statuses.update(production_statuses)
    video_variants, video_statuses = load_video_deliveries(directory)
    if video_variants:
        reports["video_deliveries"] = video_variants
    statuses.update(video_statuses)
    return reports, statuses


def _prepare_overrides(state: Any, directory: Path) -> dict[str, bytes]:
    root = str(directory.resolve())
    if state.get("story_override_root") != root:
        for key in list(state):
            if key.startswith("story_studio_upload_") or key == "story_evidence_range":
                state.pop(key, None)
        state["story_overrides"] = {}
        state["story_override_root"] = root
    return state.setdefault("story_overrides", {})


def _has_active_overrides(state: Any, directory: Path) -> bool:
    """Return whether uploaded project data is active for this directory."""
    return state.get("story_override_root") == str(directory.resolve()) and bool(
        state.get("story_overrides")
    )


def load_effective_package(
    directory: Path, state: Any
) -> tuple[dict[str, Any], dict[str, str]]:
    """Re-read disk files, then apply durable project-scoped uploaded bytes."""
    reports, statuses = load_story_package(directory)
    overrides = (
        state.get("story_overrides", {})
        if state.get("story_override_root") == str(directory.resolve())
        else {}
    )
    for key, raw in overrides.items():
        try:
            source = BytesIO(raw)
            if key in REPORT_SPECS:
                reports[key] = _read_override(source, key)
            elif key == "video_prompts":
                reports[key] = read_json(raw)
            elif key in PRODUCTION_FILES:
                reports[key] = read_audio_delivery_override(source, key)
            else:
                apply_video_report_override(
                    reports.setdefault("video_deliveries", {}), source, key
                )
            statuses[key] = "Có dữ liệu · tệp thay thế"
        except (OSError, UnicodeError, ValueError) as exc:
            if key in REPORT_SPECS or key in PRODUCTION_FILES:
                reports.pop(key, None)
            elif key == "video_prompts":
                reports.pop(key, None)
            else:
                variant, kind = video_report_identity(key)
                reports.get("video_deliveries", {}).get(variant, {}).pop(kind, None)
            statuses[key] = f"Không hợp lệ: {exc}"
    return reports, statuses


def render_source_provenance(
    directory: Path,
    reports: Mapping[str, Any],
    statuses: Mapping[str, str],
    *,
    compact: bool = False,
) -> None:
    import streamlit as st

    overrides = (
        st.session_state.get("story_overrides", {})
        if st.session_state.get("story_override_root") == str(directory.resolve())
        else {}
    )
    content_detail = (
        f"{len(overrides)} tệp thay thế đang dùng" if overrides else "Từ thư mục"
    )
    if not compact:
        st.caption(f"Nguồn nội dung: {directory.resolve()} · {content_detail}")
        st.caption(
            f"Nguồn kiểm định: {verification_source_label(directory, st.session_state)}"
        )
    source_label = "Thông tin nguồn" if compact else "Nguồn dữ liệu và độ mới báo cáo"
    with st.expander(source_label):
        if compact:
            st.caption(f"Nguồn nội dung: {directory.resolve()} · {content_detail}")
            st.caption(
                f"Nguồn kiểm định: {verification_source_label(directory, st.session_state)}"
            )
        st.caption(
            "Điểm là khai báo của báo cáo; kiểm tra tại máy chỉ đối chiếu bytes và tài nguyên, không chấm lại truyện."
        )
        st.dataframe(
            [
                {"Thành phần": key, "Nguồn / trạng thái": value}
                for key, value in statuses.items()
            ],
            hide_index=True,
            width="stretch",
        )
        for row in inspect_report_bindings(
            directory, reports, story_bytes=overrides.get("story")
        ):
            message = f"{row['report']}: {row['status']}"
            (st.warning if "đã cũ" in row["status"] else st.caption)(message)


def _read_override(source: BinaryIO, key: str) -> dict[str, Any]:
    report = _read_report(source)
    validator = REPORT_SPECS[key][2]
    if validator is not None:
        validator(report)
    return report


def _load_source_from_session() -> tuple[dict[str, Any], dict[str, str]]:
    """Load the active package without rendering the overview-only source controls."""
    import streamlit as st

    default_directory = str((Path.cwd() / "output").resolve())
    prepare_story_directory_widget(st.session_state, default_directory)
    directory_text = str(st.session_state.get(STORY_DIRECTORY_KEY) or default_directory)
    directory = Path(directory_text.strip()).expanduser()
    if (directory / "package.json").is_file():
        return {}, {}
    _prepare_overrides(st.session_state, directory)
    return load_effective_package(directory, st.session_state)


def _render_source_selector() -> tuple[dict[str, Any], dict[str, str]]:
    import streamlit as st

    default_directory = str((Path.cwd() / "output").resolve())
    prepare_story_directory_widget(st.session_state, default_directory)
    directory_col, picker_col = st.columns([6, 1])
    directory_text = directory_col.text_input(
        "Thư mục gói nội dung",
        key=STORY_DIRECTORY_WIDGET_KEY,
        disabled=True,
        help=(
            "Mặc định theo Thư mục dữ liệu dự án. Dùng nút Chọn thư mục để chọn "
            "một thư mục gói nội dung khác."
        ),
    )
    picker_col.markdown("<div style='height:1.75rem'></div>", unsafe_allow_html=True)
    picker_col.button(
        "Chọn thư mục",
        key="story_choose_package_directory",
        width="stretch",
        on_click=choose_story_directory,
        args=(st.session_state,),
    )
    st.session_state[STORY_DIRECTORY_KEY] = directory_text
    if st.session_state.get("story_studio_directory_error"):
        st.error(st.session_state["story_studio_directory_error"])
    else:
        st.caption(
            "Mặc định đồng bộ theo Thư mục dữ liệu dự án; lựa chọn riêng chỉ áp dụng cho Story Studio."
        )
    directory = Path(directory_text.strip()).expanduser()
    if (directory / "package.json").is_file():
        return {}, {}
    overrides = _prepare_overrides(st.session_state, directory)
    reports, statuses = load_effective_package(directory, st.session_state)

    active_override_count = sum(
        key in overrides for key in (*REPORT_SPECS, "video_prompts", *PRODUCTION_FILES)
    )
    st.caption(f"NGUỒN · {directory} · {active_override_count} tệp thay thế")
    with st.expander("Quản lý nguồn dữ liệu", expanded=False):
        st.caption(
            "Tệp thay thế dùng chung giữa các mục và Overview của cùng dự án. Không ghi đè tệp trên đĩa; dùng nút bên dưới để trở lại dữ liệu thư mục."
        )

        def clear_overrides() -> None:
            st.session_state["story_overrides"] = {}
            for key in list(st.session_state):
                if key.startswith("story_studio_upload_"):
                    st.session_state.pop(key, None)

        st.button("Bỏ tất cả tệp thay thế", on_click=clear_overrides)
        columns = st.columns(2)
        for index, (key, (filename, label, _validator)) in enumerate(
            REPORT_SPECS.items()
        ):
            uploaded = columns[index % 2].file_uploader(
                f"{label} · {filename}", type=["json"], key=f"story_studio_upload_{key}"
            )
            if uploaded is None:
                continue
            overrides[key] = uploaded.getvalue()
            try:
                reports[key] = _read_override(uploaded, key)
                statuses[key] = "Có dữ liệu · tệp thay thế"
            except (OSError, ValueError) as exc:
                reports.pop(key, None)
                statuses[key] = f"Không hợp lệ: {exc}"
        video_prompts_index = len(REPORT_SPECS)
        uploaded_video_prompts = columns[video_prompts_index % 2].file_uploader(
            "Kế hoạch video · video_prompts.json",
            type=["json"],
            key="story_studio_upload_video_prompts",
        )
        if uploaded_video_prompts is not None:
            overrides["video_prompts"] = uploaded_video_prompts.getvalue()
            try:
                reports["video_prompts"] = read_json(uploaded_video_prompts.getvalue())
                statuses["video_prompts"] = "Có dữ liệu · tệp thay thế"
            except (UnicodeError, ValueError) as exc:
                reports.pop("video_prompts", None)
                statuses["video_prompts"] = f"Không hợp lệ: {exc}"
        production_uploads = (
            ("audio_quality", "Chất lượng audio", ["json"]),
            ("subtitle", "Phụ đề", ["srt"]),
            ("handoff", "Bàn giao video", ["json"]),
        )
        for index, (key, label, file_types) in enumerate(
            production_uploads, start=len(REPORT_SPECS) + 1
        ):
            filename = PRODUCTION_FILES[key]
            uploaded = columns[index % 2].file_uploader(
                f"{label} · {filename}",
                type=file_types,
                key=f"story_studio_upload_{key}",
            )
            if uploaded is None:
                continue
            overrides[key] = uploaded.getvalue()
            try:
                reports[key] = read_audio_delivery_override(uploaded, key)
                statuses[key] = "Có dữ liệu · tệp thay thế"
            except (OSError, UnicodeError, ValueError) as exc:
                reports.pop(key, None)
                statuses[key] = f"Không hợp lệ: {exc}"
        video_variants = reports.setdefault("video_deliveries", {})
        video_names = discover_video_report_names(directory)
        offset = len(REPORT_SPECS) + 1 + len(production_uploads)
        for index, filename in enumerate(video_names, start=offset):
            variant, kind = video_report_identity(filename)
            label = "Kết quả video" if kind == "result" else "Chất lượng video"
            uploaded = columns[index % 2].file_uploader(
                f"{label} · {filename}",
                type=["json"],
                key=f"story_studio_upload_video_{filename}",
            )
            if uploaded is None:
                continue
            overrides[filename] = uploaded.getvalue()
            try:
                apply_video_report_override(video_variants, uploaded, filename)
                statuses[filename] = "Có dữ liệu · tệp thay thế"
            except (OSError, ValueError) as exc:
                video_variants.setdefault(variant, {}).pop(kind, None)
                statuses[filename] = f"Không hợp lệ: {exc}"

    render_source_provenance(directory, reports, statuses)
    status_columns = st.columns(4)
    for column, (key, (_filename, label, _validator)) in zip(
        status_columns, REPORT_SPECS.items()
    ):
        status = statuses.get(key, "Thiếu")
        icon = (
            "✓"
            if status.startswith("Có dữ liệu")
            else ("—" if status == "Thiếu" else "!")
        )
        short_status, separator, detail = status.partition(": ")
        column.metric(label, f"{icon} {short_status}", help=detail if separator else None)
    stage_number = _object(reports.get("workflow")).get("stage")
    stage = (
        f"STAGE{stage_number}"
        if type(stage_number) is int and stage_number in range(1, 5)
        else None
    )
    if stage == "STAGE2":
        visual_status = statuses.get("visual_bible", "Thiếu")
        icon = "✓" if visual_status.startswith("Có dữ liệu") else "!"
        st.caption("ARTIFACT THEO STAGE")
        st.metric("Visual Bible", f"{icon} {visual_status}")
    st.caption("ĐẦU RA SẢN XUẤT")
    production_columns = st.columns(3)
    for column, (key, label) in zip(
        production_columns,
        (("audio_quality", "Audio"), ("subtitle", "Phụ đề"), ("handoff", "Handoff")),
    ):
        status = statuses.get(key, "Thiếu")
        icon = (
            "✓"
            if status.startswith("Có dữ liệu")
            else ("—" if status == "Thiếu" else "!")
        )
        short_status, separator, detail = status.partition(": ")
        column.metric(label, f"{icon} {short_status}", help=detail if separator else None)
    video_variants = reports.get("video_deliveries", {})
    st.caption("ĐẦU RA VIDEO")
    if isinstance(video_variants, Mapping) and video_variants:
        video_columns = st.columns(min(4, len(video_variants)))
        for column, (variant, variant_reports) in zip(
            video_columns, sorted(video_variants.items())
        ):
            result_ok = (
                isinstance(variant_reports, Mapping) and "result" in variant_reports
            )
            quality_ok = (
                isinstance(variant_reports, Mapping) and "quality" in variant_reports
            )
            column.metric(
                variant.replace("video_", "").replace("_", " ").title(),
                f"{'✓' if result_ok and quality_ok else '!'} {int(result_ok) + int(quality_ok)}/2 báo cáo",
            )
    else:
        st.info("Chưa phát hiện báo cáo video.")
    return reports, statuses


def _story_title(reports: Mapping[str, Mapping[str, Any]]) -> str:
    story_meta = _object(_object(reports.get("story")).get("meta"))
    quality_identity = _object(_object(reports.get("quality")).get("package_identity"))
    anchor_series = _object(_object(reports.get("anchor")).get("series"))
    return str(
        story_meta.get("title")
        or quality_identity.get("title")
        or anchor_series.get("title")
        or "Gói nội dung"
    )


def _render_overview(
    reports: Mapping[str, Mapping[str, Any]], statuses: Mapping[str, str]
) -> None:
    import streamlit as st

    story = _object(reports.get("story"))
    validation = _object(reports.get("validation"))
    anchor = _object(reports.get("anchor"))
    continuity = _object(anchor.get("continuity"))
    checks = _items(validation.get("checks"))
    passed_checks = sum(
        row.get("status") in {"PASS", "NOT_APPLICABLE"} for row in checks
    )
    failed_checks = sum(row.get("status") == "FAIL" for row in checks)
    remaining_work = _items(validation.get("remaining_work"))
    repetition = analyze_story_repetition(story) if story else {"summary": {}}
    repetition_summary = _object(repetition.get("summary"))
    repetition_pairs = int(repetition_summary.get("pair_count") or 0)
    repeated_sentences = int(repetition_summary.get("affected_sentence_count") or 0)

    image_root = Path(
        str(st.session_state.get(STORY_DIRECTORY_KEY) or Path.cwd() / "output")
    ).expanduser()
    review = review_package(image_root, reports, statuses, st.session_state)
    production_status = story_production_status(reports, review)
    render_status_dashboard(
        st,
        (
            ("Nội dung", production_status["content"]),
            ("Projection", production_status["projection"]),
            ("Media", production_status["media"]),
            ("Package", production_status["package"]),
            ("Xuất bản", production_status["publish"]),
        ),
        caption="Trạng thái chuẩn hóa dùng chung với Summary Studio.",
    )
    publish_ready = review["package_ready"]
    production_ready = review["story_ready"]
    missing = [
        label
        for key, (_filename, label, _validator) in REPORT_SPECS.items()
        if statuses.get(key) == "Thiếu" and key in required_report_keys(reports)
    ]
    if review["workflow"]["stage"]:
        st.info(
            "Trạng thái gói nằm trong quy trình bên trên. Audio/video render được theo dõi độc lập."
        )
    elif (
        failed_checks
        or remaining_work
        or review["issues"]
        or (validation and not production_ready)
    ):
        verdict, message = (
            "Cần xử lý",
            "Có lỗi hoặc cổng kiểm định cần xem lại trước khi tiếp tục.",
        )
        st.error(f"**{verdict}** · {message}")
    elif publish_ready and production_ready:
        st.success(
            "**Gói nội dung đạt** · Theo báo cáo truyện và chất lượng gói; chưa phải kết luận xuất bản audio/video."
        )
    elif production_ready:
        st.info(
            "**Truyện đạt theo báo cáo** · Cần hoàn tất các kiểm tra chất lượng gói và tài nguyên bên dưới."
        )
    else:
        st.warning("**Chưa đủ dữ liệu kết luận** · Bổ sung các báo cáo còn thiếu.")

    st.subheader("Hành động ưu tiên")
    actions: list[str] = [
        f"Mở **{issue['section']}**: {issue['text']}" for issue in review["issues"]
    ]
    if review["asset_issues"]:
        actions.append(
            f"Mở **Tài nguyên**: {len(review['asset_issues'])} ảnh cần kiểm tra."
        )
    if missing:
        actions.append("Bổ sung dữ liệu: " + ", ".join(missing) + ".")
    if failed_checks:
        actions.append(
            f"Mở **Kiểm định** và xử lý {failed_checks} phép kiểm tra chưa đạt."
        )
    if remaining_work:
        actions.append(
            f"Mở **Kiểm định** và hoàn tất {len(remaining_work)} đầu việc còn lại."
        )
    if repetition_pairs:
        actions.append(
            f"Mở **Nội dung → Lặp câu** để xem lại {repetition_pairs} cặp câu lặp hoặc gần trùng."
        )
    open_threads = sum(
        item.get("status") == "open" for item in _items(continuity.get("open_threads"))
    )
    if open_threads:
        actions.append(
            f"Mở **Series** để theo dõi {open_threads} luồng truyện đang mở."
        )
    if not actions:
        actions.append(
            "Không có hành động bắt buộc cho gói nội dung."
            if publish_ready
            else "Chưa đủ dữ liệu kết luận; kiểm tra nguồn báo cáo."
        )

    def open_section(section: str) -> None:
        st.session_state["story_studio_section"] = section

    for index, item in enumerate(actions):
        text_col, button_col = st.columns([4, 1])
        text_col.markdown(f"- {item}")
        section = next(
            (name for name in STORY_STUDIO_SECTIONS if f"**{name}" in item), None
        )
        if section:
            button_col.button(
                f"Mở {section}",
                key=f"story_priority_{index}",
                on_click=open_section,
                args=(section,),
            )

    with st.expander("Quy trình, gate và bằng chứng", expanded=False):
        render_workflow_summary(review["workflow"])

    st.subheader(_story_title(reports))
    columns = st.columns(6)
    columns[0].metric("Stage", review["workflow"].get("stage") or "—")
    columns[1].metric("Trạng thái", validation.get("status", "—"))
    columns[2].metric(
        "Kiểm tra đạt", f"{passed_checks}/{len(checks)}" if checks else "—"
    )
    columns[3].metric("Không đạt", failed_checks)
    columns[4].metric("Việc còn lại", len(remaining_work))
    columns[5].metric("Câu lặp cần xem", repeated_sentences)

    image_root = Path(
        str(st.session_state.get("story_studio_directory") or Path.cwd() / "output")
    ).expanduser()
    st.subheader("Hình ảnh truyện")
    stage_number = _object(reports.get("workflow")).get("stage")
    stage = (
        f"STAGE{stage_number}"
        if type(stage_number) is int and stage_number in range(1, 5)
        else None
    )
    render_aspect_cover_gallery(
        image_root, key_prefix="story_overview_cover", stage=stage
    )


def _render_missing(label: str, filename: str, status: str) -> None:
    import streamlit as st

    render_empty_state(
        f"Chưa có dữ liệu {label.lower()}",
        f"Thêm {filename} vào thư mục gói hoặc mở Trạng thái gói để chọn một tệp thay thế.",
        icon="＋",
    )
    if status not in {"Thiếu", ""}:
        st.error(status)


def _render_technical(reports: Mapping[str, Mapping[str, Any]]) -> None:
    import streamlit as st

    st.subheader("Dữ liệu kỹ thuật")
    if not reports:
        render_empty_state(
            "Chưa có báo cáo kỹ thuật",
            "Chọn thư mục gói ở Trạng thái gói; JSON nguồn và công cụ QA sẽ xuất hiện tại đây.",
            icon="{}",
        )
    for key, report in reports.items():
        if key not in REPORT_SPECS:
            continue
        filename, label, _validator = REPORT_SPECS[key]
        with st.expander(f"{label} · {filename}"):
            st.caption(f"{len(report):,} trường cấp cao")
            st.json(report, expanded=False)
    st.divider()
    render_project_tools_workspace(embedded=True)


def render_story_studio_navigation() -> str:
    """Render the shared Story Studio section selector."""
    import streamlit as st

    current = str(st.session_state.get("story_studio_section") or "Nội dung")
    if current not in STORY_STUDIO_SECTIONS:
        current = "Nội dung"
        st.session_state["story_studio_section"] = current
    current_group = next(
        group for group, sections in STORY_STUDIO_GROUPS.items() if current in sections
    )
    if st.session_state.get("story_studio_group") not in STORY_STUDIO_GROUPS:
        st.session_state["story_studio_group"] = current_group
    elif st.session_state.get("story_studio_group") != current_group:
        # A direct section link takes precedence over the last visible group.
        st.session_state["story_studio_group"] = current_group

    def select_group() -> None:
        group = str(st.session_state.get("story_studio_group") or "Biên tập")
        st.session_state["story_studio_section"] = STORY_STUDIO_GROUPS[group][0]

    group = (
        st.segmented_control(
            "Nhóm nội dung",
            tuple(STORY_STUDIO_GROUPS),
            key="story_studio_group",
            on_change=select_group,
        )
        or "Biên tập"
    )
    options = STORY_STUDIO_GROUPS[group]
    if st.session_state.get("story_studio_section") not in options:
        st.session_state["story_studio_section"] = options[0]
    selected = (
        st.segmented_control(
            "Mục",
            options,
            key="story_studio_section",
            label_visibility="collapsed" if len(options) == 1 else "visible",
        )
        or options[0]
    )
    return selected if selected in STORY_STUDIO_SECTIONS else "Nội dung"


def render_story_studio_workspace(
    *, embedded: bool = False, show_navigation: bool = True
) -> None:
    import streamlit as st

    if not embedded:
        st.set_page_config(
            page_title="Story Studio",
            page_icon=":material/auto_stories:",
            layout="wide",
        )
        st.header("Story Studio")
    if show_navigation:
        section = render_story_studio_navigation()
    else:
        section = str(st.session_state.get("story_studio_section") or "Nội dung")
        if section not in STORY_STUDIO_SECTIONS:
            section = "Nội dung"
    # Give every section a stable, distinct delta-tree slot. Reusing one slot
    # for two different st.tabs layouts can leave the previous tab group visible
    # after navigation; the inactive slots below are explicitly empty instead.
    section_slots = {name: st.empty() for name in STORY_STUDIO_SECTIONS}
    with section_slots[section].container():
        _render_story_studio_section(section)


def _render_story_ingestion_panel(st: Any, directory: Path) -> str:
    source_identity = str(directory.resolve())
    if st.session_state.get("story_studio_editor_source") not in {None, source_identity}:
        st.session_state.pop("story_studio_editor_open", None)
    with st.expander("Nhập manuscript hoặc transcript", expanded=False):
        manuscript = st.file_uploader(
            "Nguồn TXT, Markdown, DOCX, PDF, SRT/VTT hoặc transcript JSON",
            type=["txt", "md", "docx", "pdf", "srt", "vtt", "json"],
            key="story_studio_manuscript_upload",
        )
        draft_title = st.text_input(
            "Tiêu đề bản nháp",
            value="Manuscript nhập vào",
            key="story_studio_manuscript_title",
        )
        if st.button(
            "Tạo story draft",
            disabled=manuscript is None,
            key="story_studio_create_manuscript_draft",
        ):
            try:
                extracted = extract_source(
                    manuscript.name,
                    manuscript.getvalue(),
                    getattr(manuscript, "type", None),
                )
                draft = apply_workflow_preset(
                    build_story_draft_from_source(extracted, title=draft_title),
                    str(st.session_state.get("story_workflow_preset") or "FICTION"),
                    studio="STORY",
                )
            except (OSError, UnicodeError, ValueError) as exc:
                st.error(f"Không thể tạo story draft: {exc}")
            else:
                serialized = json.dumps(
                    draft, ensure_ascii=False, indent=2, allow_nan=False
                ) + "\n"
                st.session_state["canonical_editor"] = serialized
                st.session_state["canonical_json_text"] = serialized
                st.session_state["story_studio_editor_source"] = source_identity
                st.session_state["story_studio_editor_open"] = True
                st.session_state["story_studio_imported_draft"] = True
                st.session_state["story_studio_changed_domains"] = [
                    "meta", "character", "outline", "script"
                ]
                st.session_state["story_studio_import_provenance"] = {
                    "name": extracted.name,
                    "sha256": extracted.sha256,
                    "size_bytes": extracted.size_bytes,
                    "extraction_method": extracted.extraction_method,
                    "block_count": len(extracted.blocks),
                    "warnings": list(extracted.warnings),
                }
                st.session_state["story_studio_source_record"] = (
                    build_story_source_record(extracted, draft)
                )
                st.session_state["story_studio_draft_updated_at"] = (
                    datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
                )
                st.session_state[DRAFT_KEY] = True
                st.rerun()
        st.caption(
            "Draft chỉ ánh xạ extractive tám vùng truyện, chưa tạo nhân vật, continuity, "
            "visual plan, validation hoặc package được chứng nhận. PDF scan không có text "
            "chỉ dùng OCR khi runtime có đủ pdftoppm và Tesseract."
        )
    return source_identity


def _render_story_structured_editor(st: Any) -> None:
    try:
        draft_document = json.loads(str(st.session_state.get("canonical_editor") or ""))
    except json.JSONDecodeError:
        return
    if not isinstance(draft_document, dict):
        return
    with st.expander("Metadata, nhân vật và dàn ý", expanded=False):
        meta = _object(draft_document.get("meta"))
        with st.form("story_studio_meta_editor"):
            title = st.text_input("Tiêu đề", value=str(meta.get("title") or ""))
            author = st.text_input("Tác giả", value=str(meta.get("author") or ""))
            genre = st.text_input("Thể loại", value=str(meta.get("genre") or ""))
            tone = st.text_input("Sắc thái", value=str(meta.get("tone") or ""))
            target_minutes = st.number_input(
                "Thời lượng mục tiêu (phút)",
                min_value=0.1,
                value=float(meta.get("target_minutes") or 1.0),
                step=0.5,
            )
            tags = st.text_input(
                "Tags, phân cách bằng dấu phẩy",
                value=", ".join(meta.get("tags", [])),
            )
            apply_meta = st.form_submit_button("Áp dụng metadata")
        if apply_meta:
            try:
                updated = update_story_meta(
                    draft_document,
                    {
                        "title": title,
                        "author": author,
                        "genre": genre,
                        "tone": tone,
                        "target_minutes": target_minutes,
                        "tags": [
                            item.strip() for item in tags.split(",") if item.strip()
                        ],
                    },
                )
            except ValueError as exc:
                st.error(f"Metadata chưa hợp lệ: {exc}")
            else:
                serialized = json.dumps(
                    updated, ensure_ascii=False, indent=2, allow_nan=False
                ) + "\n"
                st.session_state["canonical_editor"] = serialized
                st.session_state["canonical_json_text"] = serialized
                st.session_state[DRAFT_KEY] = True
                st.session_state["story_studio_changed_domains"] = ["meta"]
                st.session_state["story_studio_draft_updated_at"] = (
                    datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
                )
                st.rerun()
        table = st.selectbox(
            "Bảng cấu trúc",
            ("characters", "outline"),
            key="story_studio_structured_table",
        )
        edited_rows = st.data_editor(
            draft_document.get(table, []),
            num_rows="dynamic",
            hide_index=True,
            width="stretch",
            key=f"story_studio_{table}_editor",
        )
        if st.button("Áp dụng bảng", key=f"story_studio_apply_{table}"):
            rows = (
                edited_rows.to_dict("records")
                if hasattr(edited_rows, "to_dict")
                else edited_rows
            )
            try:
                updated = replace_story_rows(draft_document, table, rows)
            except (TypeError, ValueError) as exc:
                st.error(f"Bảng chưa hợp lệ: {exc}")
            else:
                serialized = json.dumps(
                    updated, ensure_ascii=False, indent=2, allow_nan=False
                ) + "\n"
                st.session_state["canonical_editor"] = serialized
                st.session_state["canonical_json_text"] = serialized
                st.session_state[DRAFT_KEY] = True
                st.session_state["story_studio_changed_domains"] = [
                    "character" if table == "characters" else "outline"
                ]
                st.session_state["story_studio_draft_updated_at"] = (
                    datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
                )
                st.rerun()


def _render_story_source_sidecar(st: Any) -> None:
    record = st.session_state.get("story_studio_source_record")
    if not isinstance(record, Mapping):
        return
    try:
        story = json.loads(str(st.session_state.get("canonical_editor") or ""))
    except json.JSONDecodeError:
        story = None
    with st.expander("Nguồn, locator và grounding", expanded=False):
        source = _object(record.get("source"))
        with st.form("story_source_metadata_form"):
            title = st.text_input("Tên tài liệu", value=str(source.get("title") or ""))
            authors = st.text_input(
                "Tác giả, phân cách bằng dấu phẩy",
                value=", ".join(source.get("authors", [])),
            )
            published_at = st.text_input(
                "Năm/ngày xuất bản", value=str(source.get("published_at") or "")
            )
            publisher = st.text_input(
                "Nhà xuất bản", value=str(source.get("publisher") or "")
            )
            url = st.text_input("URL", value=str(source.get("url") or ""))
            apply_source = st.form_submit_button("Áp dụng nguồn")
        if apply_source:
            try:
                updated = update_story_source(
                    record,
                    {
                        "title": title,
                        "authors": [item.strip() for item in authors.split(",") if item.strip()],
                        "published_at": published_at.strip() or None,
                        "publisher": publisher.strip() or None,
                        "url": url.strip() or None,
                    },
                    story if isinstance(story, Mapping) else None,
                )
            except ValueError as exc:
                st.error(f"Nguồn chưa hợp lệ: {exc}")
            else:
                st.session_state["story_studio_source_record"] = updated
                st.rerun()

        table = st.selectbox(
            "Bảng grounding",
            ("locators", "excerpts"),
            key="story_source_table",
        )
        table_rows = [dict(row) for row in record.get(table, [])]
        if table == "excerpts":
            for row in table_rows:
                row["script_ids"] = ", ".join(row.get("script_ids", []))
        edited = st.data_editor(
            table_rows,
            num_rows="dynamic",
            hide_index=True,
            width="stretch",
            key=f"story_source_{table}_editor",
        )
        if st.button("Áp dụng bảng grounding", key=f"story_source_apply_{table}"):
            rows = edited.to_dict("records") if hasattr(edited, "to_dict") else edited
            rows = [dict(row) for row in rows]
            if table == "excerpts":
                for row in rows:
                    row["script_ids"] = [
                        item.strip() for item in str(row.get("script_ids") or "").split(",")
                        if item.strip()
                    ]
            try:
                updated = replace_story_source_rows(
                    record,
                    table,
                    rows,
                    story if isinstance(story, Mapping) else None,
                )
            except (TypeError, ValueError) as exc:
                st.error(f"Grounding chưa hợp lệ: {exc}")
            else:
                st.session_state["story_studio_source_record"] = updated
                st.rerun()

        if isinstance(story, Mapping):
            try:
                audit = story_grounding_audit(story, record)
            except ValueError as exc:
                st.error(f"Không thể audit grounding: {exc}")
            else:
                unsupported = sum(
                    row["status"] in {"UNSUPPORTED", "SOURCE_TEXT_MISMATCH"}
                    for row in audit
                )
                disclosed = sum(
                    row["status"] in {"INFERENCE_DISCLOSED", "FICTIONALIZED"}
                    for row in audit
                )
                if unsupported:
                    st.error(
                        f"{unsupported} câu script chưa có nguồn hỗ trợ hoặc không còn khớp excerpt."
                    )
                else:
                    st.success("Mọi câu script đều có liên kết grounding được khai báo.")
                if disclosed:
                    st.info(f"{disclosed} câu được công bố là inference hoặc fictionalization.")
                st.dataframe(audit, hide_index=True, width="stretch")

        citation_style = st.selectbox(
            "Citation style",
            CITATION_STYLES,
            key="story_source_citation_style",
        )
        citation = export_story_citation(record, citation_style)
        st.code(citation, language=None)
        download_json, download_citation = st.columns(2)
        download_json.download_button(
            "Tải story_sources.json",
            story_source_bytes(record),
            file_name="story_sources.json",
            mime="application/json",
            key="story_studio_source_sidecar_download",
            width="stretch",
        )
        download_citation.download_button(
            "Tải citation",
            citation.encode("utf-8"),
            file_name="story_source.bib" if citation_style == "BIBTEX" else "story_source.md",
            mime="text/plain",
            key="story_studio_source_citation_download",
            width="stretch",
        )
        st.caption(
            f"{len(record.get('locators', []))} locator · SHA-256 {source.get('sha256')} · "
            "FACT không đồng nghĩa fact-check độc lập."
        )


def _render_story_draft_projection(st: Any) -> None:
    """Compatibility wrapper for the extracted draft projection renderer."""
    render_story_draft_projection(st)

def _render_story_studio_section(section: str) -> None:
    """Render one Story Studio section as a replaceable UI subtree."""
    import streamlit as st

    prepare_story_directory_widget(st.session_state, str((Path.cwd() / "output").resolve()))
    directory = Path(
        str(st.session_state.get(STORY_DIRECTORY_KEY) or Path.cwd() / "output")
    ).expanduser()
    unified = (directory / "package.json").is_file()
    heading, caption = STORY_STUDIO_SECTION_INTROS[section]
    if unified and section == "Visual Bible":
        heading = "Visual Bible"
        caption = "Tra cứu nội dung và các ràng buộc hình ảnh theo cảnh."
    elif unified and section == "Bộ ảnh nhân vật":
        heading = "Bộ ảnh nhân vật"
        caption = "Xem ảnh tham chiếu trong gói và trạng thái phê duyệt."
    if section != "Nội dung":
        st.header(heading, anchor=STORY_STUDIO_SECTION_ANCHORS[section])
        st.caption(caption)
    else:
        st.markdown(
            f'<span id="{STORY_STUDIO_SECTION_ANCHORS[section]}"></span>',
            unsafe_allow_html=True,
        )
    from studio.story_package_view import render_story_package

    if (
        unified
        and section not in {"Danh mục truyện", "Âm thanh & phụ đề", "Video đầu ra", "Trạng thái gói"}
    ):
        render_story_package(st, directory, section)
        return
    if section == "Trạng thái gói":
        reports, statuses = _render_source_selector()
        directory = Path(
            str(st.session_state.get(STORY_DIRECTORY_KEY) or Path.cwd() / "output")
        ).expanduser()
        if (directory / "package.json").is_file():
            render_story_package(st, directory, section)
            return
        if (
            directory.is_dir()
            and not project_directory_has_files(directory)
            and not _has_active_overrides(st.session_state, directory)
        ):
            render_empty_state(
                "Thư mục dữ liệu dự án đang trống",
                "Chưa có dữ liệu để hiển thị hoặc kiểm định. Hãy chọn thư mục đã chứa gói nội dung hoặc thêm dữ liệu dự án để bắt đầu.",
                icon="○",
            )
            return
        _render_overview(reports, statuses)
        return
    if section == "Bộ ảnh nhân vật":
        render_character_pack_workspace()
        return
    if section == "Danh mục truyện":
        render_story_catalog_workspace()
        return

    reports, statuses = _load_source_from_session()
    render_workflow_preset(
        st,
        st.session_state,
        studio="STORY",
        document=_object(reports.get("story")),
        source_record=_object(st.session_state.get("story_studio_source_record")),
        key="story_workflow_preset",
    )
    directory = Path(
        str(st.session_state.get(STORY_DIRECTORY_KEY) or Path.cwd() / "output")
    ).expanduser()
    if (
        directory.is_dir()
        and not project_directory_has_files(directory)
        and not _has_active_overrides(st.session_state, directory)
    ):
        if section not in {"Nội dung", "Gói & quy trình"}:
            render_empty_state(
                "Thư mục dữ liệu dự án đang trống",
                "Chưa có dữ liệu để hiển thị hoặc kiểm định. Hãy mở Nội dung để nhập manuscript, hoặc mở Trạng thái gói để chọn thư mục đã có dữ liệu.",
                icon="○",
            )
            return
    render_source_provenance(
        directory, reports, statuses, compact=section == "Nội dung"
    )
    if section == "Gói & quy trình":
        lineage_nodes, lineage_edges = build_story_lineage(
            directory, st.session_state
        )

        def open_lineage_target(target: str) -> None:
            st.session_state["story_studio_section"] = target

        with st.expander("Workflow lineage", expanded=True):
            render_workflow_lineage(
                st,
                lineage_nodes,
                lineage_edges,
                key="story_lineage",
                open_target=open_lineage_target,
            )
        if (directory / "manifest.json").is_file():
            with st.expander("Migration & repair package", expanded=True):
                render_package_snapshot_dry_run(
                    st,
                    directory,
                    "STORY",
                    st.session_state,
                    key="story_package_snapshot",
                )
        render_workflow_workspace(directory, reports, st.session_state)
    elif section == "Kế hoạch ảnh":
        render_image_prompt_plan(_object(reports.get("image_prompts")), root=directory)
    elif section == "Visual Bible":
        stage_number = _object(reports.get("workflow")).get("stage")
        stage = (
            f"STAGE{stage_number}"
            if type(stage_number) is int and stage_number in range(1, 5)
            else None
        )
        if stage not in {"STAGE2", "STAGE3", "STAGE4"}:
            st.info("Visual Bible không áp dụng ở stage này.")
            if reports.get("visual_bible"):
                st.warning(
                    "Phát hiện visual_plan.json ngoài phạm vi manifest của stage hiện tại; kiểm tra lại thư mục giải nén."
                )
        else:
            render_visual_bible(reports.get("visual_bible", {}), root=directory)
    elif section == "Kế hoạch video":
        render_video_plan(reports.get("video_prompts", {}), root=directory)
    elif section == "Nội dung" and "story" in reports:
        directory = Path(
            str(st.session_state.get("story_studio_directory") or Path.cwd() / "output")
        ).expanduser()
        render_story_report(
            reports["story"], include_technical=False, images_root=directory
        )
        mapping = story_projection_mapping(
            _object(reports["story"]),
            _object(reports.get("image_prompts")),
            _object(reports.get("video_prompts")),
        )
        with st.expander("Liên kết script → cảnh → ảnh → video", expanded=False):
            issues = story_mapping_issues(mapping)
            if issues:
                st.warning(" · ".join(issues))
                st.caption(
                    "UNLINKED là chẩn đoán coverage để biên tập, không tự động kết luận package FAIL."
                )
            elif mapping:
                st.success("Mọi mục script đều có liên kết ảnh và video trong dữ liệu hiện tại.")
            st.dataframe(
                [
                    {
                        "Script": row["script_id"],
                        "Vùng": row["zone"],
                        "Cảnh": row["scene_id"],
                        "Người nói": row["speaker"],
                        "Ảnh": ", ".join(row["image_assets"]) or "—",
                        "Trạng thái ảnh": row["image_status"],
                        "Video": ", ".join(row["video_clips"]) or "—",
                        "Trạng thái video": row["video_status"],
                        "Nội dung": row["text"],
                    }
                    for row in mapping
                ],
                hide_index=True,
                width="stretch",
            )
        source_identity = _render_story_ingestion_panel(st, directory)
        if st.button("Mở bản nháp biên tập", key="story_studio_open_draft_editor"):
            st.session_state["canonical_editor"] = json.dumps(
                reports["story"], ensure_ascii=False, indent=2, allow_nan=False
            ) + "\n"
            st.session_state["canonical_json_text"] = st.session_state["canonical_editor"]
            st.session_state["story_studio_editor_source"] = source_identity
            st.session_state["story_studio_editor_open"] = True
            story_path = directory / "story.json"
            st.session_state["story_studio_draft_updated_at"] = (
                datetime.fromtimestamp(story_path.stat().st_mtime, timezone.utc)
                .isoformat()
                .replace("+00:00", "Z")
                if story_path.is_file()
                else None
            )
            st.session_state.pop("story_studio_imported_draft", None)
            st.session_state.pop("story_studio_import_provenance", None)
            st.session_state.pop("story_studio_source_record", None)
            st.session_state.pop("story_studio_changed_domains", None)
            st.session_state[DRAFT_KEY] = False
            st.rerun()
        if (
            st.session_state.get("story_studio_editor_open")
            and st.session_state.get("story_studio_editor_source") == source_identity
        ):
            with st.expander("Biên tập lời thoại trong session", expanded=True):
                if st.session_state.get("story_studio_imported_draft"):
                    st.warning(
                        "Đây là draft extractive từ manuscript; chưa kế thừa kiểm định hoặc lineage của package đang mở."
                    )
                    provenance = st.session_state.get("story_studio_import_provenance")
                    if isinstance(provenance, Mapping):
                        st.caption(
                            f"Nguồn: {provenance.get('name')} · "
                            f"{provenance.get('extraction_method')} · "
                            f"{provenance.get('block_count')} khối · "
                            f"SHA-256 {provenance.get('sha256')}"
                        )
                render_story_editor(directory)
                _render_story_structured_editor(st)
                _render_story_source_sidecar(st)
                _render_story_draft_projection(st)
                if st.session_state.get(DRAFT_KEY):
                    changed_domains = st.session_state.get(
                        "story_studio_changed_domains", ["script"]
                    )
                    render_dependency_notice(
                        st,
                        story_affected_artifacts(changed_domains),
                    )
    elif section == "Kiểm định" and "validation" in reports:
        package_inspection = (
            inspect_selected_workflow(directory, st.session_state)
            if (directory / "manifest.json").is_file()
            else None
        )
        render_story_validation_report(
            reports["validation"],
            include_technical=False,
            root=directory,
            package_inspection=package_inspection,
        )
    elif section == "Chất lượng":
        st.info(
            "Prompt v5 và v4 legacy không có package_quality_report.json riêng. Kết quả chất lượng và giới hạn nằm trong validation_report.json."
        )
        if "validation" in reports:
            package_inspection = (
                inspect_selected_workflow(directory, st.session_state)
                if (directory / "manifest.json").is_file()
                else None
            )
            render_story_validation_report(
                reports["validation"],
                include_technical=False,
                root=directory,
                package_inspection=package_inspection,
            )
    elif section == "Tài nguyên":
        render_project_assets(directory, reports)
    elif section == "Âm thanh & phụ đề":
        directory = Path(
            str(st.session_state.get("story_studio_directory") or Path.cwd() / "output")
        ).expanduser()
        render_audio_delivery(reports, directory)
    elif section == "Video đầu ra":
        directory = Path(
            str(st.session_state.get("story_studio_directory") or Path.cwd() / "output")
        ).expanduser()
        variants = reports.get("video_deliveries", {})
        render_video_deliveries(
            variants if isinstance(variants, Mapping) else {}, directory
        )
    elif section == "Series" and "anchor" in reports:
        render_series_anchor_report(reports["anchor"], include_technical=False)
    elif section == "Series" and "anchor" not in required_report_keys(reports):
        st.info(
            "Series không bắt buộc theo manifest/profile hoặc khai báo standalone hợp lệ. Metadata series/tập được giữ để tham khảo."
        )
    elif section == "Công cụ":
        _render_technical(reports)
    elif section == "Nội dung":
        render_empty_state(
            "Chưa có story.json",
            "Nhập manuscript hoặc transcript để tạo draft trong session. Package nguồn sẽ không bị ghi đè.",
            icon="✎",
        )
        source_identity = _render_story_ingestion_panel(st, directory)
        if (
            st.session_state.get("story_studio_editor_open")
            and st.session_state.get("story_studio_editor_source") == source_identity
        ):
            with st.expander("Biên tập draft mới", expanded=True):
                provenance = st.session_state.get("story_studio_import_provenance")
                if isinstance(provenance, Mapping):
                    st.caption(
                        f"Nguồn: {provenance.get('name')} · "
                        f"{provenance.get('extraction_method')} · "
                        f"{provenance.get('block_count')} khối · "
                        f"SHA-256 {provenance.get('sha256')}"
                    )
                render_story_editor(directory)
                _render_story_structured_editor(st)
                _render_story_source_sidecar(st)
                _render_story_draft_projection(st)
                changed_domains = st.session_state.get(
                    "story_studio_changed_domains",
                    ["meta", "character", "outline", "script"],
                )
                render_dependency_notice(
                    st,
                    story_affected_artifacts(changed_domains),
                    prefix="Draft chưa có package lineage; cần tạo",
                )
    else:
        key = {"Nội dung": "story", "Kiểm định": "validation", "Series": "anchor"}[
            section
        ]
        filename, label, _validator = REPORT_SPECS[key]
        _render_missing(label, filename, statuses.get(key, "Thiếu"))


__all__ = [
    "REPORT_SPECS",
    "STORY_STUDIO_SECTION_ANCHORS",
    "STORY_STUDIO_GROUPS",
    "STORY_STUDIO_SECTION_INTROS",
    "STORY_STUDIO_SECTIONS",
    "load_story_package",
    "render_story_studio_navigation",
    "render_story_studio_workspace",
]
