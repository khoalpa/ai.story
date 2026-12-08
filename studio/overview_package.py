"""Overview for projects using the unified package layout."""
from __future__ import annotations

import hashlib
from pathlib import Path
from zipfile import BadZipFile

from studio.artifact_validation import strict_json_bytes
from studio.navigation import navigate_to
from studio.package_repack import (
    create_repacked_zip,
    mark_repack_partial,
    prepare_repack,
    unpack_repacked_project,
    verify_repack,
)
from studio.project_context import apply_project_directory
from studio.prompt_contract import canonical_prompt_path
from studio.summary_prompt_contract import current_summary_prompt_path
from studio.unified_package import inspect_unified, lineage_errors, manifest_errors
from studio.workflow_package import MAX_PACKAGE_BYTES, read_archive, safe_name


def load_package_overview(directory: Path, *, include_documents: bool = False) -> dict:
    """Read manifest-listed files and report evidence available locally."""
    root = directory.resolve()

    def read(name: str) -> bytes:
        if not safe_name(name):
            raise ValueError(f"Invalid package path: {name}")
        path = (root / name).resolve()
        if not path.is_relative_to(root):
            raise ValueError(f"Path outside package directory: {name}")
        return path.read_bytes()

    def document(raw: bytes) -> dict:
        value = strict_json_bytes(raw)
        if not isinstance(value, dict):
            raise ValueError("Expected a JSON object")
        return value

    manifest_raw = read("manifest.json")
    manifest = document(manifest_raw)
    members = {}
    issues = []
    lineage_details = []
    entries = manifest.get("entries")
    for row in (entries if isinstance(entries, list) else []):
        name = row.get("path") if isinstance(row, dict) else None
        if isinstance(name, str):
            try:
                if name not in members:
                    members[name] = read(name)
            except (OSError, ValueError) as exc:
                issues.append(str(exc))
    for name in ("package.json", "content.json"):
        if name not in members and (root / name).is_file():
            members[name] = read(name)
    issues.extend(manifest_errors(members, manifest))

    def get(name: str) -> dict:
        if name in members:
            try:
                return document(members[name])
            except ValueError as exc:
                issue = f"{name}: {exc}"
                if issue not in issues:
                    issues.append(issue)
        return {}

    package = get("package.json")
    kind = package.get("package_type")
    policy = package.get("release_policy")
    amended = (
        kind == "STORY" and policy == manifest.get("release_policy") == "1.0.3"
        and package.get("status") == "RELEASED_UNDER_AMENDED_POLICY"
        and package.get("stage") == manifest.get("stage") in (2, 3)
        and package.get("schema_version") == manifest.get("schema_version") == "1.0.0"
        and package.get("prompt_version") == "1.0.0"
    )
    if kind not in ("STORY", "SUMMARY"):
        issues.append("package.json: expected STORY or SUMMARY")
    elif not amended and not issues:
        child = {**members, "manifest.json": manifest_raw}
        _, issues = inspect_unified(child, kind)
        if not issues and package["stage"] > 1:
            for stage in range(package["stage"] - 1, 0, -1):
                parent_path = root / f"stage{stage}.zip"
                if not parent_path.is_file():
                    issues.append(f"Thiếu ZIP cha: {parent_path.name}")
                    break
                try:
                    if not parent_path.resolve().is_relative_to(root):
                        raise ValueError("Parent archive is outside the package directory")
                    with parent_path.open("rb") as archive:
                        parent = archive.read(MAX_PACKAGE_BYTES + 1)
                    errors = lineage_errors(child, kind, parent)
                    issues.extend(f"Stage {stage} ZIP: {error}" for error in errors)
                    if errors:
                        expected = document(child["package.json"])["parent_package_sha256"]
                        actual = hashlib.sha256(parent).hexdigest()
                        lineage_details.append(
                            f"Stage {stage} → Stage {stage + 1} · SHA-256 ZIP cha "
                            f"kỳ vọng `{expected}` · thực tế `{actual}`"
                        )
                        if any(error.startswith("Inherited bytes differ:") or
                               error.startswith("Parent archive SHA-256") for error in errors):
                            previous = read_archive(parent)
                            before, after = previous.get("content.json"), child.get("content.json")
                            comparison = "thiếu tệp ở ZIP cha hoặc gói con"
                            if before is not None and after is not None:
                                comparison = "trùng từng byte"
                                if before != after:
                                    try:
                                        same = strict_json_bytes(before) == strict_json_bytes(after)
                                        comparison = "khác byte, cùng dữ liệu JSON" if same else "khác dữ liệu JSON"
                                    except ValueError:
                                        comparison = "khác byte, có JSON không hợp lệ"
                            lineage_details.append(f"`content.json` · {comparison}")
                    if stage == 1:
                        break
                    previous = read_archive(parent)
                    parent_metadata, parent_issues = inspect_unified(previous, kind)
                    if parent_issues or parent_metadata["stage"] != stage:
                        break
                    child = previous
                except (OSError, ValueError, BadZipFile) as exc:
                    issues.append(f"{parent_path.name}: {exc}")
                    break
    release = get(
        "amended_stage3_release.json" if package.get("stage") == 3 else "amended_release.json"
    ) if amended else {}
    if amended:
        for name in ("content.json", "narration.txt", "visual_plan.json", "render_plan.json",
                     "series_anchor.json", "validation_report.json", "media_review.json"):
            if name not in members:
                issues.append(f"Thiếu tệp {name} trong manifest")
        if (
            release.get("status") != package["status"]
            or release.get("stage") != package["stage"]
            or release.get("policy_version") != policy
        ):
            issues.append("Biên bản phát hành bổ sung không khớp với package.json")
    approval = get("character_front_approval.json") if amended else {}
    approved = approval.get("approved_assets", {})
    approved_fronts = [
        name for name, record in approved.items()
        if name in members and hashlib.sha256(members[name]).hexdigest() == record.get("sha256")
    ] if not issues and approval.get("status") == "APPROVED" else []
    scene_counts = []
    assets = get("render_plan.json").get("assets", [])
    for orientation in ("landscape", "portrait"):
        planned = {
            row["output_path"] for row in (assets if isinstance(assets, list) else [])
            if isinstance(row, dict) and row.get("orientation") == orientation and isinstance(row.get("output_path"), str)
        }
        scene_counts.append((orientation, len(planned & members.keys()), len(planned)))
    details = {}
    if include_documents:
        try:
            narration = members.get("narration.txt", b"").decode("utf-8")
        except UnicodeError:
            issues.append("narration.txt: cần văn bản UTF-8")
            narration = ""
        details = {
            "documents": {
                "manifest.json": manifest,
                **{name: get(name) for name in members if name.endswith(".json")},
            },
            "narration": narration,
            "image_paths": sorted(
                name for name in members
                if name.endswith(".png") and name.startswith(("landscape/", "portrait/", "characters/"))
            ),
        }
    return {
        **details,
        "package": package,
        "content": get("content.json"),
        "anchor": get("series_anchor.json"),
        "scene_count": len(scenes) if isinstance(scenes := get("visual_plan.json").get("scenes"), list) else 0,
        "scene_counts": scene_counts,
        "validation": get("validation_report.json"),
        "amended": amended,
        "release": release,
        "has_narration": bool(members.get("narration.txt", b"").strip()),
        "approved_fronts": approved_fronts,
        "identity": approval.get("identity_consistency_with_18_scene_images"),
        "issues": issues,
        "lineage_details": lineage_details,
        "repack_members": {**members, "manifest.json": manifest_raw} if not amended else {},
    }


def render_repack(st, directory: Path, package: dict, source: dict[str, bytes]) -> None:
    kind = package["package_type"]
    key = f"overview_repack_{directory.resolve()}"
    with st.expander("Đóng gói lại ZIP"):
        st.caption("Studio kiểm tra các tệp trong thư mục dự án đang mở.")
        original = st.file_uploader("ZIP gốc để đối chiếu (tùy chọn)", type="zip", key=f"{key}_source")
        parent_bytes = None
        if package.get("stage") in (2, 3):
            local_parent = directory / f"stage{package['stage'] - 1}.zip"
            parent = st.file_uploader("ZIP gốc của Stage liền trước", type="zip", key=f"{key}_parent")
            if parent is not None:
                parent_bytes = parent.getvalue()
            elif local_parent.is_file():
                try:
                    with local_parent.open("rb") as archive:
                        parent_bytes = archive.read(MAX_PACKAGE_BYTES + 1)
                except OSError as exc:
                    st.warning(str(exc))
                st.caption(f"ZIP cha đang dùng · {local_parent.name}")
            else:
                st.info("Chọn ZIP gốc của Stage liền trước để kiểm tra liên kết gói.")
        source = dict(source)
        editable = sorted((set(source) | {"content.json"}) - {"manifest.json", "package.json"})
        replacement_name = st.selectbox(
            "Tệp nội dung cần thay", editable, index=None, key=f"{key}_replacement_name",
        )
        if replacement_name:
            replacement = st.file_uploader("Tải tệp thay thế", key=f"{key}_replacement_{replacement_name}")
            if replacement is not None:
                source[replacement_name] = replacement.getvalue()
            elif replacement_name.endswith((".json", ".txt", ".md")):
                raw = source.get(replacement_name, b"")
                try:
                    original_text = raw.decode("utf-8")
                except UnicodeError:
                    st.warning("Tệp hiện tại cần được thay bằng văn bản UTF-8 để chỉnh sửa trực tiếp.")
                else:
                    source_digest = hashlib.sha256(raw).hexdigest()
                    edited_text = st.text_area(
                        "Nội dung tệp", value=original_text,
                        key=f"{key}_edit_{replacement_name}_{source_digest}",
                    )
                    if edited_text != original_text:
                        source[replacement_name] = edited_text.encode("utf-8")
        fingerprint = (
            key, tuple((name, hashlib.sha256(raw).digest()) for name, raw in sorted(source.items())),
            hashlib.sha256(parent_bytes).hexdigest() if parent_bytes is not None else None,
        )
        result_key = "overview_repacked_zip"
        try:
            members, changes = prepare_repack(source)
            if original is not None:
                try:
                    reference = read_archive(original.getvalue())
                    if reference.get("package.json") != source.get("package.json"):
                        st.warning("ZIP đối chiếu có package.json khác gói đang mở.")
                    for change in changes:
                        name = change["Tệp"]
                        change["So với ZIP đối chiếu"] = (
                            "Thiếu tệp" if name not in reference or name not in source else
                            "Trùng từng byte" if reference[name] == source[name] else "Khác nội dung"
                        )
                except (OSError, ValueError, BadZipFile, RuntimeError, NotImplementedError) as exc:
                    st.warning(f"ZIP đối chiếu: {exc}")
            if changes:
                st.dataframe(changes, hide_index=True, width="stretch")
            else:
                st.caption("Kích thước và SHA-256 trong manifest đã khớp với các tệp hiện tại.")
            for change in changes:
                name = change["Tệp"]
                if name in members and name.endswith(".json") and len(members[name]) <= 1024 * 1024:
                    st.download_button(
                        f"Xem tệp {name}", members[name], file_name=Path(name).name,
                        mime="application/json", key=f"{key}_review_{name}", on_click="ignore",
                    )
            needs_review = False
            try:
                verify_repack(members, changes, kind, parent_bytes)
            except (OSError, ValueError, BadZipFile, RuntimeError, NotImplementedError) as exc:
                needs_review = True
                st.warning(str(exc))
            if needs_review and package.get("status") == "COMPLETE":
                members = mark_repack_partial(members, package)
                st.warning("Đã chỉnh sửa · Cần kiểm định lại. ZIP mới mang trạng thái PARTIAL.")
            st.download_button(
                "Tạo và tải manifest.json", members["manifest.json"],
                file_name="manifest.json", mime="application/json",
                key=f"{key}_manifest", on_click="ignore",
            )
            if parent_bytes is not None and not needs_review:
                st.caption("Các tệp kế thừa đã được đối chiếu từng byte với ZIP cha.")
            if st.button("Tạo ZIP mới", key=f"{key}_create"):
                st.session_state[result_key] = (
                    fingerprint, create_repacked_zip(
                        members, kind, parent_bytes, allow_warnings=True,
                    ),
                )
        except (OSError, ValueError, BadZipFile, RuntimeError, NotImplementedError) as exc:
            st.error(str(exc))
            return
        result = st.session_state.get(result_key)
        if not result or result[0] != fingerprint:
            return
        payload = result[1]
        if needs_review:
            st.warning("Đã tạo ZIP mới. Các cảnh báo kiểm định vẫn áp dụng.")
        else:
            st.success("ZIP mới đã vượt qua kiểm định cục bộ và kiểm tra gói cha nếu áp dụng.")
        st.download_button(
            "Tải ZIP mới", payload, file_name=f"{directory.name}-repacked.zip",
            mime="application/zip", key=f"{key}_download", on_click="ignore",
        )
        st.caption("Dùng gói mới sẽ mở một thư mục dự án bên cạnh thư mục hiện tại.")

        def activate() -> None:
            try:
                target = unpack_repacked_project(payload, directory.resolve())
                apply_project_directory(st.session_state, target)
                st.session_state.pop(result_key, None)
            except (OSError, ValueError, BadZipFile, RuntimeError, NotImplementedError) as exc:
                st.session_state[f"{key}_activation_error"] = str(exc)

        st.button("Dùng gói mới cho dự án", key=f"{key}_activate", on_click=activate)
        if error := st.session_state.pop(f"{key}_activation_error", None):
            st.error(error)


def render_package_overview(st, directory: Path) -> None:
    from studio.ui_components import render_workspace_header

    try:
        model = load_package_overview(directory)
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        st.error(f"Không đọc được gói dự án: {exc}")
        return
    package = model["package"]
    content = model["content"]
    anchor = model["anchor"]
    subtitle = package.get("package_type") or ""
    if anchor.get("mode") == "SERIES":
        subtitle += f" · {anchor.get('series_title') or ''} · Tập {anchor.get('episode_number', '—')}"
    kind = package.get("package_type")
    prompt = "-"
    resolver = {"STORY": canonical_prompt_path, "SUMMARY": current_summary_prompt_path}.get(kind)
    if resolver is not None:
        try:
            prompt = resolver().stem
        except (OSError, ValueError):
            prompt = "Prompt không khả dụng"
    render_workspace_header(
        content.get("title") or content.get("source_title") or anchor.get("episode_title") or directory.name,
        subtitle,
        eyebrow="Tổng quan dự án",
        status=f"Stage {package.get('stage', '—')}",
        status_tone="error" if model["issues"] else
        "success" if package.get("status") == "COMPLETE" else "warning",
    )
    st.caption(
        f"Prompt hiện hành {prompt} · Prompt payload {package.get('prompt_version', '—')} "
        f"· Schema {package.get('schema_version', '—')} · Contract {package.get('contract_version', '—')}"
    )
    metadata = [
        f"{label} {package[key]}"
        for key, label in (("profile", "Profile"), ("scope", "Phạm vi"),
                           ("reference_mode", "Chế độ tham chiếu"))
        if package.get(key)
    ]
    if metadata:
        st.caption(" · ".join(metadata))
    for issue in model["issues"]:
        st.warning(issue)
    for detail in model.get("lineage_details", []):
        st.caption(detail)
    st.subheader("Trạng thái gói")
    status = package.get("status", "—")
    st.write(f"Trạng thái khai báo · {status}")
    if model["issues"]:
        st.warning("Kết quả kiểm định cục bộ · Cần kiểm tra")
    elif model["amended"]:
        st.write(f"Phát hành theo chính sách bổ sung {package['release_policy']} · {status}")
        st.caption("Đã đối chiếu kích thước và SHA-256 của các tệp kê trong manifest.")
    else:
        st.success("Kết quả kiểm định cục bộ · Đạt")
    if kind in {"STORY", "SUMMARY"} and not model["amended"]:
        render_repack(st, directory, package, model["repack_members"])
    report = model["validation"]
    if report:
        report_label = "Báo cáo kiểm định trước khi chỉnh sửa" if status == "PARTIAL" and report.get("status") == "COMPLETE" else "Báo cáo trong gói"
        st.caption(f"{report_label} Stage {report.get('stage', '-')} · {report.get('status', '-')}")
    if report or package.get("limitations"):
        with st.expander("Kiểm định và việc còn lại", expanded=status == "PARTIAL"):
            for key, label in (("remaining_work", "Việc còn lại"), ("limitations", "Giới hạn kiểm định")):
                values = report.get(key)
                if values:
                    st.markdown(f"**{label}**")
                    st.write(values)
            if package.get("limitations"):
                st.markdown("**Giới hạn của gói**")
                for limitation in package["limitations"]:
                    st.write(limitation)
            if report.get("checks"):
                st.markdown("**Kết quả từng phép kiểm**")
                st.dataframe(report["checks"], hide_index=True, width="stretch")
    if model["release"]:
        release = model["release"]
        for key, label in (
            ("content_acceptance", "Nghiệm thu nội dung"),
            ("native_provider_proof", "Xác minh nguồn tạo ảnh"),
            ("rights", "Quyền sử dụng"),
            ("semantic", "Kiểm định nội dung ảnh"),
        ):
            if key in release:
                st.caption(f"{label} · {release[key]}")
    st.subheader("Tiến độ hình ảnh")
    scenes, landscape, portrait = st.columns(3)
    scenes.metric("Số cảnh", model["scene_count"])
    for column, (orientation, found, planned) in zip((landscape, portrait), model["scene_counts"]):
        column.metric("Ảnh ngang" if orientation == "landscape" else "Ảnh dọc", f"{found}/{planned}")
    st.caption("Số ảnh đọc được từ các đường dẫn kê trong manifest so với kế hoạch render.")
    if model["approved_fronts"]:
        st.write(f"Ảnh FRONT đã phê duyệt · {len(model['approved_fronts'])}")
        for name in model["approved_fronts"]:
            st.caption(name)
        if model["identity"] == "NOT_INDEPENDENTLY_VERIFIED":
            st.caption("Tính nhất quán nhân vật trong ảnh cảnh chưa được xác minh độc lập.")

    if kind in {"STORY", "SUMMARY"}:
        st.subheader("Tiếp tục sản xuất")
        content_workspace = "Story Studio" if kind == "STORY" else "Summary Studio"
        for column, workspace in zip(
            st.columns(3),
            (content_workspace, "Audio Studio", "Video Studio"),
        ):
            column.button(
                f"Mở {workspace}",
                key=f"overview_open_{workspace}",
                on_click=navigate_to,
                args=(st.session_state, workspace),
                width="stretch",
            )
