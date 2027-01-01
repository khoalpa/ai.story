"""Project-level dashboard for the unified Studio workspace."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from studio.navigation import navigate_to
from studio.overview_model import (
    IMAGE_SUFFIXES as IMAGE_SUFFIXES,
)
from studio.overview_model import (
    assemble_overview_model,
)
from studio.overview_model import (
    workflow_verdict as workflow_verdict,
)
from studio.overview_package import render_package_overview
from studio.package_snapshot import render_package_snapshot_dry_run
from studio.project_context import (
    OVERVIEW_DIRECTORY_KEY,
    PROJECT_DIRECTORY_KEY,
    apply_project_directory,
    choose_project_directory,
    initialize_project_directory,
    project_directory_has_files,
)
from studio.project_review import review_package
from studio.recent_projects import recent_projects
from studio.story_images import (
    render_aspect_cover_gallery,
    stage_applicable_aspects,
)
from studio.story_studio import (
    load_effective_package,
    render_source_provenance,
)
from studio.ui_components import render_empty_state, render_workspace_header
from studio.workflow_builder import (
    complete_stage_atomic,
    plan_stage_completion,
    restore_integrity_backup,
)
from studio.workflow_views import render_workflow_summary


def build_overview_model(
    reports: Mapping[str, Mapping[str, Any]],
    statuses: Mapping[str, str],
    state: Mapping[str, Any],
    *,
    output_dir: Path,
) -> dict[str, Any]:
    """Collect project evidence and assemble dashboard data."""
    return assemble_overview_model(
        reports, statuses, state, output_dir=output_dir,
        review=review_package(output_dir, reports, statuses, state),
    )


def render_overview() -> None:
    import streamlit as st

    initialize_project_directory(st.session_state)
    if OVERVIEW_DIRECTORY_KEY not in st.session_state:
        st.session_state[OVERVIEW_DIRECTORY_KEY] = st.session_state[PROJECT_DIRECTORY_KEY]

    def select_directory(path: Path | None = None) -> None:
        try:
            apply_project_directory(
                st.session_state, path or st.session_state[OVERVIEW_DIRECTORY_KEY], remember=True
            )
        except (ValueError, OSError, RuntimeError) as exc:
            st.session_state[OVERVIEW_DIRECTORY_KEY] = st.session_state[PROJECT_DIRECTORY_KEY]
            st.session_state["studio_project_directory_error"] = str(exc)

    with st.expander("Đổi dự án", expanded=False):
        directory_col, picker_col = st.columns([6, 1])
        output_text = directory_col.text_input(
            "Thư mục dữ liệu dự án",
            key=OVERVIEW_DIRECTORY_KEY,
            help="Đọc tự động dữ liệu dự án và cập nhật đường dẫn mặc định của Story, Audio và Video Studio.",
            on_change=select_directory,
        )
        picker_col.markdown(
            "<div style='height:1.75rem'></div>", unsafe_allow_html=True
        )
        picker_col.button(
            "Chọn thư mục",
            key="studio_choose_project_directory",
            width="stretch",
            on_click=choose_project_directory,
            args=(st.session_state,),
        )
        if st.session_state.get("studio_project_directory_error"):
            st.error(st.session_state["studio_project_directory_error"])
        else:
            st.caption(
                "Story Studio, Audio Studio và Video Studio dùng chung thư mục này."
            )
        if st.session_state.get("studio_history_warning"):
            st.warning(st.session_state["studio_history_warning"])
        history = recent_projects()
        if history:
            st.markdown("**Dự án gần đây**")
            for path in history:
                name, action = st.columns([6, 1])
                name.text(path.name or str(path), help=str(path))
                if path == Path(st.session_state[PROJECT_DIRECTORY_KEY]):
                    action.caption("🟢 Đang sử dụng")
                else:
                    action.button(
                        "Mở", key=f"studio_recent_{path}", help=str(path),
                        on_click=select_directory, args=(path,), width="stretch",
                    )
    output_dir = Path(output_text.strip()).expanduser()
    if output_dir.is_dir() and not project_directory_has_files(output_dir):
        st.caption("TỔNG QUAN DỰ ÁN")
        render_empty_state(
            "Thư mục dự án đang trống",
            "Chưa có dữ liệu dự án trong thư mục này. Hãy chọn thư mục đã chứa dữ liệu hoặc tạo nội dung trong Story Studio để bắt đầu.",
            icon="○",
        )
        return
    if (output_dir / "package.json").is_file():
        render_package_overview(st, output_dir)
        return
    reports, statuses = load_effective_package(output_dir, st.session_state)
    model = build_overview_model(
        reports, statuses, st.session_state, output_dir=output_dir
    )

    stage = model["workflow"].get("stage")
    updated_label = f"Cập nhật {model['updated']}" if model["updated"] != "—" else ""
    subtitle = " · ".join(part for part in (model["series"], updated_label) if part)
    status_label = " · ".join(
        part
        for part in (
            str(stage).replace("STAGE", "Stage ") if stage else "",
            str(model["workflow"].get("package_completion_status") or ""),
        )
        if part
    )
    render_workspace_header(
        model["project_label"],
        subtitle or "Theo dõi tiến độ, vấn đề ưu tiên và đầu ra của dự án.",
        eyebrow="Tổng quan dự án",
        status=status_label or None,
        status_tone="success"
        if model["verdict_kind"] == "success"
        else "warning"
        if model["verdict_kind"] in {"warning", "info"}
        else "error",
    )
    version_labels = {
        "prompt_version": "Prompt",
        "schema_version": "Schema",
        "image_prompt_version": "Image Prompt",
    }
    version_summary = " · ".join(
        f"{version_labels.get(name, name)} {value}"
        for name, value in model["package_versions"]
    )
    st.caption(version_summary)
    with st.container(border=True):
        st.markdown(f"### {model['verdict']}")
        st.caption(model["gate_summary"])
    st.subheader("Việc cần làm tiếp theo")

    completion_backup_key = f"overview_completion_backup_{output_dir.resolve()}"
    completion_feedback_key = f"overview_completion_feedback_{output_dir.resolve()}"
    if feedback := st.session_state.pop(completion_feedback_key, None):
        (st.success if feedback[0] == "success" else st.error)(feedback[1])
    if backup_value := st.session_state.get(completion_backup_key):
        st.success(
            "Stage đã được hoàn tất và hậu kiểm thành công. Bản sao lưu vẫn còn để hoàn tác."
        )
        if st.button(
            "Hoàn tác hoàn tất Stage",
            key=f"overview_completion_undo_{output_dir.resolve()}",
        ):
            try:
                restore_integrity_backup(output_dir, Path(str(backup_value)))
            except (OSError, ValueError) as exc:
                st.session_state[completion_feedback_key] = (
                    "error",
                    f"Hoàn tác thất bại: {exc}",
                )
            else:
                st.session_state.pop(completion_backup_key, None)
                st.session_state[completion_feedback_key] = (
                    "success",
                    "Đã khôi phục trạng thái PARTIAL trước đó.",
                )
            st.rerun()

    completion_plan = None
    if (
        model["workflow"].get("integrity_status") == "PASS"
        and model["workflow"].get("stage_gate_status") == "PASS"
        and model["workflow"].get("package_completion_status") != "COMPLETE"
    ):
        try:
            completion_plan = plan_stage_completion(output_dir)
        except (OSError, KeyError, TypeError, ValueError) as exc:
            st.error(f"Không thể phân tích bước hoàn tất Stage: {exc}")
    if completion_plan is not None:
        st.info(
            "Gói đã đủ bằng chứng để đóng Stage. Thao tác sẽ cập nhật report, manifest và ZIP checkpoint theo giao dịch nguyên tử."
        )
        with st.expander("Xem trước hoàn tất Stage", expanded=True):
            for change in completion_plan.get("changes", []):
                st.markdown(f"- {change}")
            for blocker in completion_plan.get("blockers", []):
                st.error(blocker)
        if st.button(
            f"Xác minh và hoàn tất {model['workflow'].get('stage', 'Stage')}",
            type="primary",
            disabled=not completion_plan.get("can_complete"),
            key=f"overview_complete_stage_{output_dir.resolve()}",
        ):
            try:
                inspection, backup = complete_stage_atomic(output_dir)
                if inspection.get("publish_status") != "PASS":
                    raise ValueError("Hậu kiểm cuối chưa đạt publish PASS")
            except (OSError, KeyError, TypeError, ValueError) as exc:
                st.session_state[completion_feedback_key] = (
                    "error",
                    f"Không thể hoàn tất Stage: {exc}",
                )
            else:
                st.session_state[completion_backup_key] = str(backup)
                st.session_state[completion_feedback_key] = (
                    "success",
                    "Stage đã COMPLETE; manifest, report và checkpoint đã được hậu kiểm.",
                )
            st.rerun()

    def open_workspace(workspace: str, story_section: str | None = None) -> None:
        navigate_to(st.session_state, workspace, story_section=story_section)

    visible_actions = [
        action
        for action in model["actions"]
        if not (
            str(action.get("text", "")).startswith("Hoàn tất Stage hiện tại:")
            and completion_plan is not None
        )
    ]
    for index, action in enumerate(visible_actions[:3]):
        text_col, button_col = st.columns([8, 1], vertical_alignment="center")
        text_col.markdown(f"**{index + 1}.** {action['text']}")
        if action["workspace"] != "Overview":
            story_section = action.get("section")
            if action["workspace"] == "Story Studio" and not story_section:
                if "Bổ sung dữ liệu" in action["text"]:
                    story_section = "Trạng thái gói"
                elif "Video đầu ra" in action["text"]:
                    story_section = "Video đầu ra"
                elif "Lặp câu" in action["text"]:
                    story_section = "Nội dung"
                elif "Âm thanh & phụ đề" in action["text"]:
                    story_section = "Âm thanh & phụ đề"
            button_col.button(
                "Mở",
                key=f"overview_action_{index}",
                on_click=open_workspace,
                args=(action["workspace"], story_section),
                width="stretch",
            )
    if len(visible_actions) > 3:
        with st.expander(f"Xem thêm {len(visible_actions) - 3} việc"):
            for action in visible_actions[3:]:
                st.markdown(f"- {action['text']}")

    st.markdown("**Sức khỏe dự án**")
    health_columns = st.columns(4)
    for column, (label, value) in zip(
        health_columns,
        (
            ("Kiểm định", model["metrics"][3][1]),
            ("Vấn đề", model["metrics"][6][1]),
            ("Câu lặp", model["metrics"][7][1]),
            ("Cập nhật", model["updated"]),
        ),
    ):
        column.metric(label, value)

    st.subheader("Tiến độ sản xuất")
    progress_states = model["progress_states"]
    pipeline_columns = st.columns(len(progress_states))
    progress_icons = {"success": "✓", "warning": "!", "error": "✕", "neutral": "○"}
    for index, (column, progress) in enumerate(
        zip(pipeline_columns, progress_states), start=1
    ):
        icon = progress_icons[progress["tone"]]
        column.markdown(
            f"**{index}. {progress['label']}**  \n{icon} {progress['status']}"
        )
        if progress["reason"]:
            column.caption(progress["reason"])

    video_failure_details = model["video_failure_details"]
    if video_failure_details:
        with st.expander(
            f"Xem chi tiết lý do Video chưa đạt ({len(video_failure_details)})"
        ):
            for detail in video_failure_details:
                st.markdown(f"**{detail['label']}**")
                for reason in detail["reasons"]:
                    st.markdown(f"- {reason}")

    st.subheader("Đầu ra gần nhất")
    delivery = model["audio_delivery"]
    video_deliveries = model["video_deliveries"]
    applicable_aspects = stage_applicable_aspects(model["workflow"]["stage"])
    asset_rows = [
        row
        for row in model["review"]["assets"]
        if row["group"] in applicable_aspects or row["group"] == "characters"
    ]
    valid_assets = sum(bool(row["sha256"]) and not row["issues"] for row in asset_rows)
    output_columns = st.columns(3)
    with output_columns[0]:
        st.markdown("**Audio & phụ đề**")
        st.metric(
            "Trạng thái",
            "Đạt"
            if delivery["passed"]
            else ("Cần kiểm tra" if model["has_audio_quality"] else "Chưa kiểm định"),
        )
        st.caption(
            f"{delivery['duration']} · {delivery['cue_count']:,} câu phụ đề"
            if delivery["cue_count"]
            else "Chưa có phụ đề"
        )
        st.button(
            "Mở âm thanh",
            on_click=open_workspace,
            args=("Audio Studio", None),
            width="stretch",
        )
    with output_columns[1]:
        st.markdown("**Hình ảnh**")
        st.metric(
            "Tài nguyên hợp lệ",
            f"{valid_assets}/{len(asset_rows)}" if asset_rows else "Chưa có",
        )
        st.caption("Ảnh nhân vật và ảnh cảnh áp dụng cho Stage hiện tại")
        st.button(
            "Mở tài nguyên",
            on_click=open_workspace,
            args=("Story Studio", "Tài nguyên"),
            width="stretch",
        )
    with output_columns[2]:
        st.markdown("**Video**")
        ready_video_count = sum(item["ready"] for item in video_deliveries)
        st.metric(
            "Trạng thái",
            f"{ready_video_count}/{len(video_deliveries)} đạt"
            if video_deliveries
            else "Chưa render",
        )
        st.caption(
            " · ".join(item["label"] for item in video_deliveries)
            if video_deliveries
            else "Chưa có MP4 được kiểm định"
        )
        st.button(
            "Mở Video Studio",
            on_click=open_workspace,
            args=("Video Studio", None),
            width="stretch",
        )
    if delivery["issues"]:
        st.warning("Audio: " + " · ".join(delivery["issues"]))

    with st.expander("Chỉ số bổ sung"):
        metric_columns = st.columns(4)
        for column, (label, value) in zip(metric_columns, model["metrics"][:4]):
            column.metric(label, value)
        st.caption(
            model["gate_summary"]
            + " · Số cảnh lấy từ outline; không phải số ảnh sản xuất."
        )

    with st.expander("Quy trình và bằng chứng kiểm định", expanded=False):
        render_workflow_summary(model["workflow"])
        package_type = "SUMMARY" if (output_dir / "summary_manifest.json").is_file() else "STORY"
        manifest_name = "summary_manifest.json" if package_type == "SUMMARY" else "manifest.json"
        if (output_dir / manifest_name).is_file():
            render_package_snapshot_dry_run(
                st,
                output_dir,
                package_type,
                st.session_state,
                key="overview_package_snapshot",
            )
        source_comparison = model["workflow"].get("source_comparison")
        if source_comparison:
            (st.success if source_comparison["status"] == "PASS" else st.error)(
                source_comparison["detail"]
            )
        render_source_provenance(output_dir, reports, statuses)
        render_aspect_cover_gallery(
            output_dir, key_prefix="overview_cover", stage=model["workflow"]["stage"]
        )

    with st.expander("Thông số sản xuất", expanded=False):
        audio_col, video_col = st.columns(2)
        for column, heading, values in (
            (audio_col, "Audio", model["audio"]),
            (video_col, "Video", model["video"]),
        ):
            with column:
                st.markdown(f"**{heading}**")
                st.table(
                    [
                        {"Thông số": key, "Giá trị": value}
                        for key, value in values.items()
                    ]
                )

    with st.expander("Tài nguyên, đường dẫn và trạng thái kỹ thuật", expanded=False):
        st.caption("PHIÊN BẢN GÓI TRUYỆN")
        for column, (label, value) in zip(st.columns(3), model["package_versions"]):
            column.metric(label, value)
        st.dataframe(
            [
                {
                    "Thành phần": name,
                    "Trạng thái": status,
                    "Thông tin": info,
                    "Đường dẫn": path,
                }
                for name, status, info, path in model["resources"]
            ],
            width="stretch",
            hide_index=True,
        )


__all__ = ["build_overview_model", "render_overview"]
