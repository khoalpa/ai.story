"""Overview for projects using the unified package layout."""
from __future__ import annotations

import difflib
import hashlib
from pathlib import Path
from zipfile import BadZipFile

from studio.artifact_validation import strict_json_bytes
from studio.navigation import navigate_to
from studio.package_repack import (
    create_repacked_zip,
    mark_repack_partial,
    prepare_repack,
    rebuild_chain,
    unpack_repacked_project,
)
from studio.package_sync import (
    install_sync,
    preview_final_repair,
    preview_parent_repair,
    preview_sync,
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
    lineage_failed = False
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
            lineage_failed = bool(issues)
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
        "lineage_failed": lineage_failed,
        "repack_members": {**members, "manifest.json": manifest_raw} if not amended else {},
    }


def _parent_repair(st, directory, package):
    st.subheader("Sửa lỗi ZIP cha")
    if package["package_type"] == "SUMMARY":
        st.caption("Dùng package.zip cuối để dựng lại các Stage trước và cập nhật SHA-256 "
                   "trong gói cuối. Studio sao lưu bản gốc, giữ nguyên lời kể và hình ảnh.")
        if st.button("Sửa từ package.zip cuối", key=f"final_repair_{directory.resolve()}"):
            try:
                with st.spinner("Đang dựng lại và kiểm định chuỗi ZIP…"):
                    plan = preview_final_repair(directory)
                    backup = install_sync(plan, confirmed=True)
                st.session_state.pop("overview_repacked_zip", None)
                st.session_state[f"sync_done_{plan.root}"] = str(backup)
                st.rerun()
            except (OSError, ValueError, TypeError, KeyError, AttributeError, BadZipFile, RuntimeError) as exc:
                st.error(f"Chưa thể dựng lại chuỗi ZIP · {exc}")
        st.markdown("**Hoặc khôi phục từ ZIP cha gốc**")
    st.caption("Chọn các ZIP gốc cùng phiên bản với gói hiện tại. Studio nhận diện theo "
               "SHA-256, giữ lại ZIP đã đúng và sao lưu ZIP cần thay thế. "
               "Nội dung, hình ảnh, audio và video được giữ nguyên.")
    uploads = st.file_uploader(
        "Chọn ZIP Stage 1 và Stage 2" if package["stage"] == 3 else "Chọn ZIP Stage 1",
        type="zip", accept_multiple_files=True,
        key=f"parents_{directory.resolve()}_{package['parent_package_sha256']}",
    )
    if not uploads:
        return
    try:
        plan = preview_parent_repair(directory, (item.getvalue() for item in uploads))
        if not plan.changes:
            st.info("Chuỗi ZIP đã khớp.")
            return
        st.success("Đã kiểm định toàn bộ chuỗi. Tệp cần cập nhật · " + ", ".join(plan.changes))
        if st.button("Sao lưu và sửa lỗi ZIP cha", key=f"repair_{plan.token}"):
            backup = install_sync(plan)
            st.session_state.pop("overview_repacked_zip", None)
            st.session_state[f"sync_done_{plan.root}"] = str(backup)
            st.rerun()
    except (OSError, ValueError, TypeError, KeyError, AttributeError, BadZipFile, RuntimeError) as exc:
        st.error(f"Chưa thể sửa ZIP cha · {exc}")


def _sync_controls(st, directory, chain=None):
    local = chain is None
    try:
        plan = preview_sync(directory, chain)
        if not plan.changes:
            if not local:
                st.info("Thư mục hiện tại đã khớp với gói mới.")
            return
        key = ("local_" if local else "new_") + plan.token
        if local:
            st.warning(f"Dự án khác package.zip ở {len(plan.changes)} tệp. "
                       "Chuỗi ZIP đã đạt COMPLETE. Nếu muốn giữ chỉnh sửa, hãy đóng gói lại bên dưới.")
        with st.expander("Xem khác biệt" if local else "Xem thay đổi khi cập nhật"):
            for name in plan.changes:
                st.write(name)
                if name in plan.conflicts and name.endswith((".json", ".txt", ".md")):
                    old = (plan.root / name).read_bytes()
                    diff = difflib.unified_diff(
                        old.decode(errors="replace").splitlines(),
                        plan.target[name].decode(errors="replace").splitlines(),
                        fromfile="Hiện tại", tofile="ZIP", lineterm="",
                    )
                    st.code("\n".join(diff)[:16000], language="diff")
        st.caption("Sao lưu các tệp bị thay thế trước khi ghi. Giữ nguyên audio, video và tệp ngoài gói.")
        if "narration.txt" in plan.changes:
            st.warning("Lời kể sẽ thay đổi. Cần tạo lại audio, phụ đề và timeline.")
        confirmed = not plan.conflicts or st.checkbox(
            "Tôi đồng ý thay thế các tệp khác nội dung sau khi sao lưu · " + ", ".join(plan.conflicts),
            key=f"overwrite_{key}",
        )
        if st.button("Đồng bộ từ ZIP" if local else "Cập nhật dự án hiện tại",
                     key=f"sync_{key}", disabled=not confirmed):
            with st.spinner("Đang sao lưu và kiểm định dữ liệu…"):
                backup = install_sync(plan, confirmed=confirmed)
            st.session_state.pop("overview_repacked_zip", None)
            st.session_state[f"sync_done_{plan.root}"] = str(backup)
            for field in ("audio_project_narration", "audio_canonical_project_source",
                          "video_visual_plan_input", "video_story_package_status"):
                st.session_state.pop(field, None)
            st.rerun()
    except (OSError, ValueError, TypeError, KeyError, AttributeError, BadZipFile, RuntimeError) as exc:
        st.error(f"Không thể đồng bộ · {exc}")


def render_repack(st, directory: Path, package: dict, source: dict[str, bytes]) -> None:
    kind = package["package_type"]
    key = f"overview_repack_{directory.resolve()}"
    with st.expander("Đóng gói lại ZIP"):
        st.caption("Studio kiểm tra các tệp trong thư mục dự án đang mở.")
        original = st.file_uploader("ZIP gốc của Stage hiện tại (mặc định dùng bản trong thư mục)", type="zip", key=f"{key}_source")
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
        auto, restore, draft = "Tự động sửa và đóng gói", "Khôi phục từ ZIP gốc", "Xuất bản nháp"
        mode = st.radio("Chế độ", [auto, restore, draft], key=f"{key}_mode")
        stage = package["stage"]
        first = None
        if stage == 3:
            first = st.file_uploader("ZIP Stage 1 (ưu tiên tệp tải lên)", type="zip", key=f"{key}_first")

        def local(name):
            path = (directory / name).resolve()
            if not path.is_relative_to(directory.resolve()) or not path.is_file():
                return None
            with path.open("rb") as stream:
                data = stream.read(MAX_PACKAGE_BYTES + 1)
            if len(data) > MAX_PACKAGE_BYTES:
                raise ValueError(f"{name} vượt giới hạn ZIP.")
            return data

        result_key = "overview_repacked_zip"
        try:
            parents = []
            if stage == 3:
                parents.append(first.getvalue() if first else local("stage1.zip"))
            if stage > 1:
                parents.append(parent_bytes)
            baseline = original.getvalue() if original else local("package.zip")
            if baseline is None and not original:
                baseline = local(f"stage{stage}.zip")
            if baseline and not original:
                st.caption("Đang dùng ZIP gốc trong thư mục dự án.")
            fingerprint = hashlib.sha256(repr((
                key, mode, [(n, hashlib.sha256(v).digest()) for n, v in sorted(source.items())],
                [hashlib.sha256(v).digest() if v else None for v in [*parents, baseline]],
            )).encode()).hexdigest()
            members, changes = prepare_repack(source)
            if changes:
                st.dataframe(changes, hide_index=True, width="stretch")
            if mode == auto and not baseline and not changes and package["status"] == "COMPLETE":
                # A clean working copy can be archived without an external reference.
                baseline = create_repacked_zip(members, kind, parent_bytes)
            if mode != draft:
                if not baseline or not all(parents):
                    st.warning("Chọn ZIP gốc của Stage hiện tại và các ZIP cha còn thiếu.")
                    return
                reference = read_archive(baseline)
                differences = sorted(n for n in source.keys() | reference.keys()
                                     if source.get(n) != reference.get(n))
                st.write("Khác ZIP gốc · " + (", ".join(differences) or "Không có"))
                if mode == auto and {"content.json", "narration.txt"}.intersection(differences):
                    for name in ("narration.txt", "content.json"):
                        if name in differences:
                            diff = difflib.unified_diff(
                                reference[name].decode().splitlines(), source[name].decode().splitlines(),
                                fromfile=f"Gốc/{name}", tofile=f"Mới/{name}", lineterm="",
                            )
                            st.code("\n".join(diff)[:16000], language="diff")
                    st.warning("Lời kể hoặc nội dung đã đổi. Hãy render lại audio, phụ đề và timeline.")
                    st.caption("Studio sẽ đồng bộ lời kể, mốc cảnh, SHA-256 và tạo lại các ZIP cha.")
                if mode == restore:
                    st.info("Bản mới dùng nguyên chuỗi ZIP gốc, bỏ qua chỉnh sửa trong thư mục hiện tại.")
                confirmed = st.checkbox(
                    "Tôi đã kiểm tra thay đổi chỉ về câu chữ, các ý, cảnh và hình ảnh vẫn phù hợp."
                    if mode == auto else "Tôi đã chọn đúng bản gốc cần khôi phục.",
                    key=f"confirm_{fingerprint}",
                )
            else:
                confirmed = True
                st.warning("Bản nháp PARTIAL có thể còn lỗi và chưa đủ điều kiện bàn giao.")
                if package["status"] == "COMPLETE":
                    members = mark_repack_partial(members, package)
                st.download_button("Tải manifest bản nháp", members["manifest.json"],
                                   file_name="manifest.json", on_click="ignore")
            if not confirmed:
                return
            if st.button("Tạo ZIP mới" if mode == draft else "Kiểm định lại và tạo ZIP mới",
                         key=f"{key}_create"):
                st.session_state.pop(result_key, None)
                with st.spinner("Đang kiểm tra và đóng gói…"):
                    if mode == draft:
                        chain = [*parents, create_repacked_zip(members, kind, parent_bytes,
                                                               allow_warnings=True)]
                    else:
                        chain = rebuild_chain(source, kind, [*parents, baseline],
                                              restore=mode == restore, confirmed=confirmed)
                    st.session_state[result_key] = (fingerprint, chain)
        except (OSError, ValueError, TypeError, KeyError, AttributeError, BadZipFile,
                RuntimeError, NotImplementedError) as exc:
            st.error(f"Không thể tạo gói · {exc}")
            return
        result = st.session_state.get(result_key)
        if not result or result[0] != fingerprint:
            return
        chain = result[1]
        payload = chain[-1]
        if mode != draft:
            st.success(f"COMPLETE · Đã kiểm định {stage} Stage và liên kết ZIP cha.")
            st.download_button("Tải manifest đã kiểm định", read_archive(payload)["manifest.json"],
                               file_name="manifest.json", on_click="ignore")
        for i, data in enumerate(chain, 1):
            if data:
                name = "package.zip" if i == stage else f"stage{i}.zip"
                st.download_button(f"Tải {name}", data, file_name=name,
                                   mime="application/zip", key=f"{key}_download_{i}", on_click="ignore")
        st.caption("Chỉ tải ZIP bằng các nút trên nếu muốn giữ nguyên thư mục hiện tại.")
        if mode != draft:
            _sync_controls(st, directory, chain)
        st.caption("Tạo dự án mới sẽ mở một thư mục bên cạnh thư mục hiện tại.")

        def activate() -> None:
            try:
                target = unpack_repacked_project(payload, directory.resolve(), chain[:-1])
                apply_project_directory(st.session_state, target, remember=True)
                st.session_state.pop(result_key, None)
            except (OSError, ValueError, BadZipFile, RuntimeError, NotImplementedError) as exc:
                st.session_state[f"{key}_activation_error"] = str(exc)

        st.button("Tạo dự án mới", key=f"{key}_activate", on_click=activate)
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
        status=f"Giai đoạn {package.get('stage', '—')}",
        status_tone="error" if model["issues"] else
        "success" if package.get("status") == "COMPLETE" else "warning",
    )
    st.caption(
        f"Bộ câu lệnh {prompt} · Phiên bản dữ liệu {package.get('prompt_version', '—')} "
        f"· Cấu trúc {package.get('schema_version', '—')} · Quy ước {package.get('contract_version', '—')}"
    )
    metadata = [
        f"{label} {package[key]}"
        for key, label in (("profile", "Hồ sơ"), ("scope", "Phạm vi"),
                           ("reference_mode", "Chế độ tham chiếu"))
        if package.get(key)
    ]
    if metadata:
        st.caption(" · ".join(metadata))
    for issue in model["issues"]:
        st.warning(issue.replace(
            "Parent and child must use the same payload contract",
            "ZIP cha và gói con không cùng phiên bản cấu trúc dữ liệu.",
        ))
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
        if backup := st.session_state.pop(f"sync_done_{directory.resolve()}", None):
            st.success(f"Đã đồng bộ và kiểm định lại. Bản sao lưu · {backup}")
        archive = directory / "package.zip"
        if archive.is_file() and archive.resolve().is_relative_to(directory.resolve()):
            try:
                if (model.get("lineage_failed") and status == "COMPLETE"
                        and read_archive(archive) == model["repack_members"]):
                    _parent_repair(st, directory, package)
                elif model["issues"] or status != "COMPLETE" or read_archive(archive) != model["repack_members"]:
                    _sync_controls(st, directory)
            except (OSError, ValueError, BadZipFile, RuntimeError) as exc:
                st.error(f"Không đọc được package.zip · {exc}")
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
