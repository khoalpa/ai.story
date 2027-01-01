"""Streamlit views for read-only workflow packages and video prompt plans."""
from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any, Mapping, MutableMapping

from studio.package_migration import (
    TARGET_VERSION,
    migrate_extracted_package,
    migration_eligibility,
    publish_migrated_package,
)
from studio.package_quality_report import _object
from studio.project_review import (
    DIRECTORY_SOURCE,
    LOCAL_ZIP_SOURCE,
    UPLOADED_ZIP_SOURCE,
    VERIFICATION_ROOT_KEY,
    VERIFICATION_SOURCE_KEY,
    VERIFICATION_SOURCE_LABELS,
    VERIFICATION_UPLOAD_BYTES_KEY,
    inspect_selected_workflow,
)
from studio.prompt_contract import is_v5_prompt_version
from studio.workflow_builder import (
    complete_stage_atomic,
    plan_directory_integrity_repair,
    plan_stage_completion,
    repair_directory_integrity,
    resolve_remaining_work_atomic,
    restore_integrity_backup,
)
from studio.workflow_package import (
    STAGES,
    read_archive,
    read_json,
)
from studio.workflow_plan_views import (
    finite_number as finite_number,
)
from studio.workflow_plan_views import (
    render_video_plan,
    render_visual_bible,
)
from studio.workflow_plan_views import (
    video_plan_error_rows as video_plan_error_rows,
)
from studio.workflow_plan_views import (
    video_plan_model as video_plan_model,
)
from studio.workflow_plan_views import (
    video_source_checks as video_source_checks,
)
from studio.workflow_plan_views import (
    visual_bible_summary as visual_bible_summary,
)

STAGE_LABELS = ("Truyện & nhân vật", "Landscape", "Portrait & gói audio", "Prompt video")


def image_prompt_schema_repair_candidate(result: Mapping[str, Any]) -> bool:
    """Return whether the package has only the guarded image-prompts failure."""
    failed = {
        str(row.get("check")) for row in result.get("checks", [])
        if isinstance(row, Mapping) and row.get("status") == "FAIL"
    }
    return not result.get("archive") and failed == {"image_prompts"}


def _image_prompt_change_rows(root: Path, migrated: Mapping[str, bytes]) -> list[dict[str, str]]:
    before = read_json((root / "image_prompts.json").read_bytes())
    after = read_json(migrated["image_prompts.json"])
    keys = sorted(set(before) | set(after))
    rows: list[dict[str, str]] = []
    for key in keys:
        if key not in before:
            change = "Thêm"
        elif key not in after:
            change = "Xóa trường ngoài schema"
        elif before[key] != after[key]:
            change = "Chuẩn hóa"
        else:
            continue
        rows.append({"trường": key, "thay đổi": change})
    return rows


def render_image_prompt_schema_repair(
    root: Path, result: Mapping[str, Any], state: MutableMapping[str, Any],
) -> None:
    """Offer an immutable v5.2 repair next to an image-prompts-only failure."""
    if not image_prompt_schema_repair_candidate(result):
        return
    import streamlit as st

    key_prefix = f"image_prompt_schema_repair_{root.resolve()}"
    result_key = f"{key_prefix}_result"
    st.subheader("Sửa schema image_prompts")
    st.warning(
        "Có thể tạo một gói REPAIR an toàn: chuẩn hóa image_prompts.json sang v5.2.2 "
        "mà không sửa story hoặc ảnh. Gói nguồn sẽ không bị ghi đè."
    )
    if st.button("Phân tích phương án sửa", type="primary", key=f"{key_prefix}_build"):
        try:
            state[result_key] = migrate_extracted_package(root)
        except (OSError, ValueError, KeyError) as exc:
            state.pop(result_key, None)
            st.error(f"Không thể tạo phương án sửa: {exc}")
    migration = state.get(result_key)
    if migration is None:
        return
    try:
        changes = _image_prompt_change_rows(root, migration.members)
    except (OSError, ValueError, KeyError) as exc:
        st.error(f"Không thể tạo bản xem trước: {exc}")
        return
    with st.expander("Xem trước thay đổi", expanded=True):
        st.dataframe(changes, hide_index=True, width="stretch")
        st.caption(
            "Phiên bản đích: image_prompt_version 1.1 · prompt_version hiện hành · "
            "prompt_encoding UNRESTRICTED · source_story SHA-256 được đồng bộ."
        )
        st.warning(
            "Snapshot sau sửa có trạng thái PARTIAL; các gate v5.2.2 chuyển thành "
            "NOT_CHECKED và phải được kiểm định lại trước khi publish."
        )
    st.download_button(
        "Tải ZIP REPAIR", data=migration.archive_bytes,
        file_name=migration.archive_name, mime="application/zip",
        key=f"{key_prefix}_download",
    )
    default_destination = root.parent / f"{root.name}_image_prompts_repaired"
    destination = Path(st.text_input(
        "Thư mục đích mới", value=str(default_destination),
        key=f"{key_prefix}_destination",
        help="Chỉ ghi vào thư mục mới hoặc thư mục đang trống; không ghi đè nguồn.",
    )).expanduser()
    if st.button("Ghi gói REPAIR vào thư mục mới", key=f"{key_prefix}_publish"):
        try:
            written = publish_migrated_package(migration, destination)
        except (OSError, ValueError) as exc:
            st.error(f"Không thể ghi gói REPAIR: {exc}")
        else:
            st.success(f"Đã ghi gói, ZIP và migration_report.json tại {written}")


def render_package_migration(root: Path, state: MutableMapping[str, Any]) -> None:
    """Render a guided, immutable migration flow for an extracted package."""
    import streamlit as st

    key_prefix = f"package_migration_{root.resolve()}"
    manifest_path = root / "manifest.json"
    if not manifest_path.is_file():
        st.info(
            "Không tìm thấy manifest.json. Hãy chọn thư mục của một gói đã giải nén "
            "để kiểm tra khả năng nâng cấp."
        )
        return

    try:
        manifest = read_json(manifest_path.read_bytes())
        source_version = manifest.get("prompt_version")
        source_stage = manifest.get("stage")
    except (OSError, ValueError) as exc:
        st.error(f"Không thể đọc manifest.json: {exc}")
        return

    # A healthy current package needs no migration. Contextual v5.2 schema repair is
    # offered later, next to its verification failure.
    if source_version == TARGET_VERSION:
        return

    st.subheader(f"Nâng cấp gói lên v{TARGET_VERSION}")
    st.caption("Gói gốc sẽ không bị thay đổi. Bản nâng cấp được tạo thành một gói mới.")
    eligibility = migration_eligibility(manifest)
    supported = bool(eligibility["supported"])
    target_stage = eligibility["target_stage"]
    summary_columns = st.columns(4)
    summary_columns[0].metric("Phiên bản nguồn", f"v{source_version}" if source_version else "Không rõ")
    summary_columns[1].metric("Phiên bản đích", f"v{TARGET_VERSION}")
    summary_columns[2].metric("Giai đoạn", f"{source_stage} → {target_stage}" if source_stage else "Không rõ")
    summary_columns[3].metric(
        "Khả năng nâng cấp", "Sẵn sàng" if supported else "Cần xử lý",
    )
    st.markdown("**1. Kiểm tra nguồn  →  2. Xem thay đổi  →  3. Xuất gói**")

    if not supported:
        st.error("Gói này chưa thể nâng cấp trực tiếp.")
        st.dataframe([
            {"Mã lỗi": row["code"], "Trạng thái": row["status"], "Cần xử lý": row["message"]}
            for row in eligibility["diagnostics"]
        ], hide_index=True, width="stretch")
        return

    result_key = f"{key_prefix}_result"
    error_key = f"{key_prefix}_error"
    if st.button(
        "Kiểm tra và xem thay đổi", type="primary", key=f"{key_prefix}_build",
        help="Kiểm tra tính toàn vẹn rồi tạo bản nâng cấp trong bộ nhớ.",
    ):
        state.pop(error_key, None)
        try:
            with st.spinner("Đang kiểm tra và tạo bản nâng cấp…"):
                state[result_key] = migrate_extracted_package(root)
        except (OSError, ValueError, KeyError) as exc:
            state.pop(result_key, None)
            state[error_key] = str(exc)

    if state.get(error_key):
        message = str(state[error_key])
        if message.startswith("SOURCE_INVALID:"):
            message = "Gói nguồn không vượt qua kiểm tra tính toàn vẹn. " + message.removeprefix("SOURCE_INVALID:").strip()
        st.error(message)
        st.caption("Hãy khôi phục các file gốc theo manifest rồi kiểm tra lại.")

    result = state.get(result_key)
    if result is None:
        return

    transformed = list(result.report.get("transformed_files", []))
    preserved = list(result.report.get("preserved_files", []))
    st.success(
        f"Đã kiểm tra và tạo bản nâng cấp v{result.source_version} → "
        f"v{result.target_version}. Gói gốc được giữ nguyên."
    )
    st.markdown("#### 2. Xem thay đổi")
    st.dataframe([
        {"Nội dung": "Phiên bản", "Kết quả": f"v{result.source_version} → v{result.target_version}"},
        {"Nội dung": "Stage", "Kết quả": f"Stage {result.report.get('source_stage')} → Stage {result.report.get('target_stage')}"},
        {"Nội dung": "File được cập nhật", "Kết quả": len(transformed)},
        {"Nội dung": "File được giữ nguyên", "Kết quả": len(preserved)},
        {"Nội dung": "Trạng thái kiểm định", "Kết quả": "Cần chạy lại các kiểm định bắt buộc"},
        {"Nội dung": "Gói nguồn", "Kết quả": "Không thay đổi"},
    ], hide_index=True, width="stretch")
    if transformed:
        st.markdown("**Đã thực hiện:** " + ", ".join(f"`{name}`" for name in transformed))
    st.warning("Việc cần làm tiếp: chạy lại toàn bộ kiểm định bắt buộc của v5.2.2.")
    with st.expander("Chi tiết kỹ thuật", expanded=False):
        st.json(result.report)

    st.markdown("#### 3. Xuất gói")
    export_mode = st.radio(
        "Cách xuất", ("Lưu thành thư mục mới", "Tải file ZIP"), horizontal=True,
        key=f"{key_prefix}_export_mode",
        help="Lưu thành thư mục để tiếp tục làm việc trong Studio; tải ZIP để gửi hoặc lưu trữ.",
    )
    if export_mode == "Tải file ZIP":
        st.download_button(
            f"Tải gói v{TARGET_VERSION}", data=result.archive_bytes,
            file_name=result.archive_name, mime="application/zip", type="primary",
            key=f"{key_prefix}_download",
        )
        return

    default_destination = root.parent / f"{root.name}_v{TARGET_VERSION.replace('.', '_')}"
    destination = Path(st.text_input(
        "Thư mục đích mới", value=str(default_destination),
        key=f"{key_prefix}_destination",
        help="Chỉ ghi vào thư mục mới hoặc thư mục đang trống.",
    )).expanduser()
    if st.button(f"Lưu gói v{TARGET_VERSION}", type="primary", key=f"{key_prefix}_publish"):
        try:
            written = publish_migrated_package(result, destination)
            state[f"{key_prefix}_written"] = str(written)
        except (OSError, ValueError) as exc:
            st.error(f"Không thể lưu gói: {exc}")
    if state.get(f"{key_prefix}_written"):
        st.success(f"Đã lưu gói và migration_report.json tại {state[f'{key_prefix}_written']}")


def workflow_stage_caption(name: str, current_stage: Any, status: str) -> str:
    """Describe package progress while reserving validation status for the current stage."""
    if name != current_stage:
        if name in STAGES and current_stage in STAGES:
            if STAGES.index(name) < STAGES.index(current_stage):
                return "Đã hoàn thành · dữ liệu có trong gói hiện tại"
            return "Chưa thực hiện"
        return "Chưa xác định tiến độ"
    return {
        "PASS": "Stage hiện tại · đạt các phép kiểm tra đã chạy",
        "PARTIAL": "Stage hiện tại · kiểm định đạt, chưa hoàn tất",
        "FAIL": "Stage hiện tại · có lỗi",
        "NOT_VERIFIED": "Stage hiện tại · chưa xác minh đầy đủ",
    }.get(status, "Stage hiện tại · chưa xác định trạng thái")


def render_workflow_summary(result: Mapping[str, Any]) -> None:
    import streamlit as st

    manifest = _object(result.get("manifest"))
    stage = result.get("stage")
    is_summary = result.get("package_kind") == "SUMMARY"
    st.subheader("Quy trình gói tóm tắt" if is_summary else "Quy trình gói truyện")
    st.caption(" · ".join(str(v) for v in (stage or "Chưa xác định stage", result.get("purpose"),
               manifest.get("active_profile"), f"Prompt {manifest.get('created_by_prompt_version', '—')}") if v))
    integrity_status = str(result.get("integrity_status") or "NOT_VERIFIED")
    gate_status = str(result.get("stage_gate_status") or "NOT_VERIFIED")
    publish_status = str(result.get("publish_status") or "NOT_VERIFIED")
    completion_status = str(
        result.get("package_completion_status")
        or manifest.get("status")
        or "UNKNOWN"
    )
    status = str(result.get("overall_status") or (
        "FAIL" if integrity_status == "FAIL" or gate_status == "FAIL"
        else "PASS" if integrity_status == gate_status == publish_status == "PASS"
        else "NOT_VERIFIED"
    ))
    image_count = sum(
        1 for row in result.get("files", [])
        if isinstance(row, Mapping) and str(row.get("path", "")).startswith("landscape/")
    )
    is_v5 = is_v5_prompt_version(manifest.get("prompt_version"))
    active_stages = STAGES[:3] if is_summary or is_v5 else STAGES
    labels = (
        ["Nội dung canonical", "Ảnh landscape", "Ảnh portrait & gói cuối"]
        if is_summary else list(STAGE_LABELS[:3] if is_v5 else STAGE_LABELS)
    )
    if image_count:
        labels[1] = f"{image_count} landscape"
        labels[2] = f"{image_count} portrait & gói audio"
    for column, name, label in zip(st.columns(len(active_stages)), active_stages, labels):
        column.markdown(f"**{name} · {label}**")
        column.caption(workflow_stage_caption(name, stage, status))
    if status == "PASS" and publish_status == "PASS":
        message = "Gói đã được xác minh và đủ điều kiện publish"
    elif status == "FAIL":
        message = "Gói có lỗi cần xử lý"
    elif integrity_status == "PASS" and completion_status != "COMPLETE":
        message = f"Gói hợp lệ về cấu trúc nhưng đang ở trạng thái {completion_status}; chưa đủ điều kiện publish"
    elif integrity_status == "PASS":
        message = "Gói hợp lệ về cấu trúc nhưng chưa đủ bằng chứng xác minh; chưa đủ điều kiện publish"
    else:
        message = "Chưa đủ bằng chứng xác minh toàn bộ gói"
    (st.error if status == "FAIL" else st.success if status == "PASS" else st.warning)(message)
    if status == "FAIL":
        failures = [str(item.get("detail")) for item in result.get("checks", [])
                    if isinstance(item, Mapping) and item.get("status") == "FAIL" and item.get("detail")]
        if failures:
            st.caption("Nguyên nhân xác định: " + failures[0])
    blockers = []
    if integrity_status != "PASS":
        blockers.append("toàn vẹn gói chưa đạt")
    if completion_status != "COMPLETE":
        blockers.append(f"manifest đang là {completion_status}")
    if gate_status != "PASS":
        blockers.append(f"gate của stage là {gate_status}")
    if publish_status != "PASS" and blockers:
        st.caption("Nguyên nhân chưa thể publish: " + "; ".join(blockers) + ".")
    st.caption(f"Toàn vẹn & parent trực tiếp: {integrity_status} · Trạng thái manifest: {completion_status} · "
               f"Toàn bộ gate của stage: {gate_status} · Đủ điều kiện publish: {publish_status}")
    if is_summary:
        st.caption("Summary kết thúc ở Stage 3. Hoàn tất hoặc sửa package trong Tóm tắt; màn Truyện chỉ hiển thị projection ở chế độ đọc.")
    else:
        st.caption("Chuyển stage thủ công. V5 kết thúc ở Stage 3; audio/video render nằm ngoài package stage. Báo cáo tự khai PASS không thay detector.")
    if result.get("next_stage"):
        st.caption(f"Bước kế tiếp theo manifest: {result['next_stage']} · chỉ thực hiện khi toàn bộ gate đầu vào đạt.")
    if result.get("expected_count") is not None:
        st.caption(f"File trong phạm vi gói: {result['actual_count']}/{result['expected_count']} · không đếm file audio/video sản xuất ngoài gói.")


def render_manifest_repair(root: Path, result: Mapping[str, Any]) -> None:
    """Preview and apply guarded integrity repairs for a directory package."""
    if result.get("package_kind") == "SUMMARY":
        return
    import streamlit as st

    failed_checks = {
        str(row.get("check")) for row in result.get("checks", [])
        if isinstance(row, Mapping) and row.get("status") == "FAIL"
    }
    backup_key = f"workflow_repair_backup_{root.resolve()}"
    backup_value = st.session_state.get(backup_key)
    if backup_value:
        st.success("Lần sửa gần nhất đã đạt kiểm định. Bản sao lưu vẫn được giữ để hoàn tác.")
        if st.button("Hoàn tác lần sửa gần nhất", key=f"workflow_repair_undo_{root.resolve()}"):
            try:
                restore_integrity_backup(root, Path(backup_value))
            except (OSError, ValueError) as exc:
                st.error(f"Hoàn tác thất bại: {exc}")
            else:
                st.session_state.pop(backup_key, None)
                st.success("Đã khôi phục các tệp từ bản sao lưu.")
                st.rerun()
    if result.get("integrity_status") == "PASS" and result.get("package_completion_status") != "COMPLETE":
        completion = plan_stage_completion(root)
        with st.expander("Hoàn tất Stage", expanded=bool(completion["can_complete"])):
            if completion["blockers"]:
                for blocker in completion["blockers"]:
                    st.warning(blocker)
                remaining_work = completion.get("remaining_work", [])
                if remaining_work:
                    st.caption("Chỉ đóng những đầu việc đã được kiểm tra thực tế; thao tác sẽ lưu bằng chứng và cập nhật hash/checkpoint.")
                    with st.form(f"workflow_resolve_work_{root.resolve()}"):
                        selected_work = st.multiselect(
                            "Đầu việc đã giải quyết", remaining_work,
                            placeholder="Chọn một hoặc nhiều đầu việc…",
                        )
                        resolver = st.text_input("Người xác nhận", placeholder="Tên hoặc định danh")
                        resolution_evidence = st.text_area(
                            "Bằng chứng đóng đầu việc",
                            placeholder="Nêu tài sản đã kiểm tra, tiêu chí và kết luận…",
                            help="Bắt buộc; tối thiểu 12 ký tự.",
                        )
                        resolve_submitted = st.form_submit_button("Lưu và đóng đầu việc", type="primary")
                    if resolve_submitted:
                        try:
                            _inspection, backup = resolve_remaining_work_atomic(
                                root, selected_work, resolution_evidence, reviewer=resolver,
                            )
                        except (OSError, KeyError, TypeError, ValueError) as exc:
                            st.error(f"Không thể đóng đầu việc: {exc}")
                        else:
                            st.session_state[backup_key] = str(backup)
                            st.success("Đã đóng đầu việc được chọn và đồng bộ report/manifest/checkpoint.")
                            st.rerun()
            else:
                st.caption(" · ".join(completion["changes"]))
                if st.button("Xác minh và hoàn tất Stage", key=f"workflow_complete_{root.resolve()}"):
                    try:
                        _inspection, backup = complete_stage_atomic(root)
                    except (OSError, ValueError) as exc:
                        st.error(f"Không thể hoàn tất Stage: {exc}")
                    else:
                        st.session_state[backup_key] = str(backup)
                        st.success("Stage đã COMPLETE; manifest/hash đã đồng bộ và post-write validation đạt.")
                        st.rerun()
    # image_files can be a downstream failure of an invalid visual basename;
    # the repair planner still has to prove that an extension-only fix is safe.
    repairable_checks = {"manifest_files", "file_set", "file_digest", "image_files", "image_prompts"}
    if result.get("archive") or not failed_checks or not failed_checks.issubset(repairable_checks):
        return
    try:
        plan = plan_directory_integrity_repair(root)
    except (OSError, ValueError, KeyError) as exc:
        st.error(f"Không thể phân tích phương án sửa: {exc}")
        return
    if not plan["actions"] and not plan["blockers"]:
        return
    st.subheader("Sửa tính toàn vẹn gói")
    decisions = plan.get("decision_requests", [])
    if decisions:
        st.warning(f"Phát hiện lỗi; cần giải quyết {len(decisions)} lựa chọn trước khi sửa.")
    else:
        st.warning(f"Phát hiện {len(failed_checks)} lỗi kiểm định có thể sửa an toàn tại máy.")
    resolutions: dict[str, Any] = {"exclude_paths": [], "asset_source_ids": {}}
    if decisions:
        st.markdown("**Lựa chọn của người dùng**")
        for decision in decisions:
            if decision["kind"] == "EXTRA_FILE":
                path = str(decision["path"])
                choice = st.radio(
                    f"Tệp ngoài contract: {path}",
                    ["Chưa quyết định", "Giữ trên đĩa, loại khỏi gói"],
                    key=f"workflow_extra_{root.resolve()}_{path}", horizontal=True,
                    help="Tệp không bị xóa; chỉ bị loại khỏi manifest và ZIP checkpoint.",
                )
                if choice == "Giữ trên đĩa, loại khỏi gói":
                    resolutions["exclude_paths"].append(path)
            elif decision["kind"] == "ASSET_SOURCE_IDS":
                index = int(decision["index"])
                role = decision.get("role") or "—"
                st.caption(
                    f"assets[{index}] · {decision.get('asset_id') or '—'} · {role} · "
                    f"{decision.get('brief') or 'Không có brief'}"
                )
                scripts = decision.get("scripts", [])
                options = [str(row["id"]) for row in scripts]
                text_by_id = {str(row["id"]): str(row.get("text") or "") for row in scripts}
                selected = st.multiselect(
                    f"Story ID cho assets[{index}]",
                    options,
                    key=f"workflow_asset_sources_{root.resolve()}_{index}",
                    format_func=lambda value, texts=text_by_id: f"{value} — {texts.get(value, '')[:100]}",
                    placeholder="Chọn một hoặc nhiều đoạn truyện…",
                )
                if selected:
                    resolutions["asset_source_ids"][str(index)] = selected
        try:
            resolved_plan = plan_directory_integrity_repair(root, resolutions=resolutions)
        except (OSError, ValueError, KeyError) as exc:
            st.error(f"Không thể kiểm tra lựa chọn: {exc}")
        else:
            plan = resolved_plan
    with st.expander("Xem trước thay đổi", expanded=True):
        for action in plan["actions"]:
            st.markdown(f"- {action['detail']}")
            paths = action.get("paths") or [row["path"] for row in action.get("links", [])]
            if paths:
                st.caption(" · ".join(paths))
            changes = action.get("changes", [])
            if changes:
                labels = []
                for row in changes:
                    location = f"assets[{row['index']}].{row['field']}: " if "index" in row else ""
                    labels.append(f"{location}{row.get('from', '—')} → {row.get('to', 'loại bản trùng')}")
                st.caption(" · ".join(labels))
        for blocker in plan["blockers"]:
            st.error(blocker)
    st.caption("Ứng dụng tạo bản sao lưu, sửa trên ứng viên, kiểm định toàn bộ rồi mới ghi manifest và ZIP checkpoint.")
    if st.button("Xem trước đã xác nhận · tạo bản sao lưu và sửa", type="primary", disabled=not plan["can_repair"], key=f"workflow_repair_integrity_{root.resolve()}"):
        try:
            repaired, backup = repair_directory_integrity(root, resolutions=resolutions)
        except (OSError, ValueError, KeyError) as exc:
            st.error(f"Sửa tính toàn vẹn thất bại: {exc}")
        else:
            if repaired.get("integrity_status") == "PASS":
                st.session_state[backup_key] = str(backup)
                st.success("Đã sửa tính toàn vẹn, tạo lại ZIP checkpoint và hậu kiểm thành công.")
                st.rerun()


def render_workflow_workspace(root: Path, reports: Mapping[str, Any], state: MutableMapping[str, Any]) -> None:
    import streamlit as st

    if (root / "summary.json").is_file() and (root / "summary_manifest.json").is_file():
        result = inspect_selected_workflow(root, {})
        render_workflow_summary(result)
        st.info(
            "Đây là Summary package. Story Studio hiển thị projection ở chế độ chỉ đọc; "
            "hãy dùng Summary Studio để tạo repair snapshot mới."
        )
        st.dataframe(result.get("checks", []), hide_index=True, width="stretch")
        st.dataframe(result.get("files", []), hide_index=True, width="stretch")
        with st.expander("Summary manifest nguồn"):
            st.json(result.get("manifest", {}), expanded=False)
        return

    st.caption("ZIP được đọc trong bộ nhớ và phải đúng prompt v5 hoặc v4 legacy được hỗ trợ.")
    render_package_migration(root, state)
    resolved_root = str(root.resolve())
    if state.get(VERIFICATION_ROOT_KEY) != resolved_root:
        state[VERIFICATION_ROOT_KEY] = resolved_root
        state[VERIFICATION_SOURCE_KEY] = DIRECTORY_SOURCE
        state.pop(VERIFICATION_UPLOAD_BYTES_KEY, None)
    options = [DIRECTORY_SOURCE, LOCAL_ZIP_SOURCE, UPLOADED_ZIP_SOURCE]
    if state.get(VERIFICATION_SOURCE_KEY) not in options:
        state[VERIFICATION_SOURCE_KEY] = DIRECTORY_SOURCE
    source = st.radio(
        "Nguồn kiểm định", options, horizontal=True, key=VERIFICATION_SOURCE_KEY,
        format_func=lambda value: VERIFICATION_SOURCE_LABELS[value],
    )
    members = None
    parent = None
    try:
        parent_upload = st.file_uploader(
            "Gói cha trực tiếp (Stage trước hoặc cùng Stage khi REPAIR)",
            type=["zip"], key=f"workflow_parent_{root.resolve()}",
            help="Có thể cung cấp gói cha cả khi gói hiện tại là thư mục giải nén.",
        )
        if parent_upload:
            parent = read_archive(parent_upload.getvalue())
        if source == UPLOADED_ZIP_SOURCE:
            uploaded = st.file_uploader("Gói cần kiểm định", type=["zip"], key=f"workflow_zip_{root.resolve()}")
            if uploaded is None and not state.get(VERIFICATION_UPLOAD_BYTES_KEY):
                st.info("Chọn ZIP v5 Stage 1–3 hoặc ZIP legacy v4 Stage 1–4.")
                return
            if uploaded is not None:
                state[VERIFICATION_UPLOAD_BYTES_KEY] = uploaded.getvalue()
        overrides = state.get("story_overrides", {}) if state.get("story_override_root") == str(root.resolve()) else {}
        result = inspect_selected_workflow(
            root, state,
            overridden=any(key in {"story", "validation", "quality", "anchor"} for key in overrides),
            parent=parent,
        )
        if source != DIRECTORY_SOURCE:
            members = read_archive(root / "story.zip" if source == LOCAL_ZIP_SOURCE else state[VERIFICATION_UPLOAD_BYTES_KEY])
    except (OSError, ValueError, zipfile.BadZipFile, RuntimeError, NotImplementedError) as exc:
        st.error(f"Không đọc được gói: {exc}")
        return
    render_workflow_summary(result)
    comparison = result.get("source_comparison")
    if comparison:
        (st.success if comparison["status"] == "PASS" else st.error)(comparison["detail"])
    st.dataframe(result["checks"], hide_index=True, width="stretch")
    if source == DIRECTORY_SOURCE:
        render_image_prompt_schema_repair(root, result, state)
        st.caption(
            "Repair manifest tại chỗ đã được thay bằng Migration & repair snapshot "
            "để package nguồn luôn chỉ đọc."
        )
    st.caption("Phạm vi kiểm tra: schema manifest, allowlist, hash/size, ownership, CRC và parent trực tiếp khi được cung cấp. Không chứng nhận an toàn/nội dung/mỹ thuật chỉ từ metadata.")
    compatibility = result.get("compatibility")
    if compatibility is not None and compatibility != "NATIVE_CURRENT":
        st.error("UNSUPPORTED: gói không đúng prompt v5 hoặc v4 legacy được hỗ trợ.")
    st.dataframe(result["files"], hide_index=True, width="stretch")
    with st.expander("Manifest nguồn"):
        st.json(result["manifest"], expanded=False)
    if members:
        names = [name for name in members if name.endswith((".json", ".png"))]
        if names:
            selected = st.selectbox("Xem tệp trong ZIP", names, key=f"workflow_member_{root.resolve()}")
            raw = members[selected]
            try:
                if selected.endswith(".png"):
                    st.image(raw, caption=selected)
                    st.caption("Xem ảnh không chứng minh COMMITTED_ASSET. Cần provenance và gate evidence hợp lệ.")
                else:
                    doc = read_json(raw)
                    if selected == "video_prompts.json":
                        render_video_plan(doc, key_prefix="archive_video_plan", members=members)
                    elif selected == "visual_plan.json":
                        render_visual_bible(doc, root=root)
                    else:
                        st.json(doc, expanded=False)
            except (ValueError, OSError, RecursionError) as exc:
                st.error(f"Artifact không hợp lệ: {exc}")
