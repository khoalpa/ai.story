"""Story Studio views for unified Story and Summary packages."""
from studio.overview_package import load_package_overview, render_package_overview


def _render_scene_plan(st, documents, section, image_paths):
    scenes = documents.get("visual_plan.json", {}).get("scenes", [])
    if not scenes:
        st.info("Gói chưa có kế hoạch cảnh.")
        return
    by_id = {scene["scene_id"]: scene for scene in scenes}
    scene_id = st.selectbox(
        "Cảnh", list(by_id),
        format_func=lambda key: f"{key} · {by_id[key].get('label') or key}",
        key=f"unified_scene_{section}",
    )
    scene = by_id[scene_id]
    if section == "Visual Bible":
        for key, label in (
            ("visual_fact", "Nội dung hình ảnh"), ("action", "Hành động"),
            ("characters", "Nhân vật"), ("time_lock", "Thời gian"),
            ("prop_lock", "Đạo cụ"), ("style_lock", "Phong cách"),
            ("must_show", "Chi tiết bắt buộc"), ("must_avoid", "Chi tiết cần tránh"),
        ):
            if scene.get(key):
                st.markdown(f"**{label}**")
                st.write(scene[key])
    elif section == "Kế hoạch ảnh":
        prompts = {
            row["asset_id"]: row
            for row in documents.get("image_prompts.json", {}).get("assets", [])
        }
        assets = [
            row for row in documents.get("render_plan.json", {}).get("assets", [])
            if row["scene_id"] == scene_id
        ]
        if not assets:
            st.info("Cảnh này chưa có ảnh trong kế hoạch render.")
        for asset in assets:
            path = asset["output_path"]
            orientation = {"landscape": "Ảnh ngang", "portrait": "Ảnh dọc"}.get(
                asset.get("orientation"), asset.get("orientation", "")
            )
            st.markdown(f"**{orientation}**")
            status = "Có trong gói" if path in image_paths else "Chưa có trong gói"
            st.caption(f"{path} · {status}")
            prompt = prompts.get(asset["asset_id"], {})
            for key in ("prompt", "negative_prompt"):
                if prompt.get(key):
                    st.code(prompt[key], language=None, wrap_lines=True)
    else:
        items = documents.get("video_prompts.json", {}).get("items", [])
        matches = [item for item in items if item.get("scene_id") == scene_id]
        if not matches:
            st.info("Cảnh này chưa có prompt video.")
        for item in matches:
            if all(key in item for key in ("start_seconds", "end_seconds", "duration_seconds")):
                st.caption(
                    f"{item['start_seconds']}–{item['end_seconds']} giây"
                    f" · Thời lượng {item['duration_seconds']} giây"
                )
            if item.get("prompt"):
                st.code(item["prompt"], language=None, wrap_lines=True)


def render_story_package(st, directory, section, *, summary_workspace=False):
    if section == "Trạng thái gói":
        render_package_overview(st, directory)
        return

    try:
        model = load_package_overview(directory, include_documents=True)
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        st.error(f"Không đọc được gói dự án: {exc}")
        return

    package = model["package"]
    if summary_workspace and package.get("package_type") == "STORY":
        st.info("Gói STORY đang mở ở chế độ tham khảo.")
    documents = model["documents"]
    content = model["content"]
    st.caption(
        f"{package.get('package_type', '—')} · Giai đoạn {package.get('stage', '—')} "
        f"· {package.get('status', '—')}"
    )
    for issue in model["issues"]:
        st.error(issue)

    if section == "Nguồn & dẫn chứng" and summary_workspace:
        from studio.summary_package_views import render_summary_sources

        if package.get("package_type") == "SUMMARY":
            render_summary_sources(st, documents.get("source_map.json", {}))
        else:
            st.info("Mục này hiển thị hồ sơ nguồn của gói SUMMARY.")
    elif section == "Nội dung":
        st.subheader(content.get("title") or model["anchor"].get("episode_title") or directory.name)
        if description := content.get("logline") or content.get("summary"):
            st.write(description)
        if package.get("package_type") == "SUMMARY":
            if coverage := content.get("source_coverage_status"):
                st.caption(f"Độ bao phủ nguồn · {coverage}")
            for key, label in (
                ("sections", "Các phần tóm tắt"),
                ("key_findings", "Phát hiện chính"),
                ("uncertainties", "Điểm chưa chắc chắn"),
            ):
                if content.get(key):
                    with st.expander(label, expanded=key == "sections"):
                        st.json(content[key])
        if model["narration"]:
            st.text_area("Lời kể", value=model["narration"], height=360, disabled=True)
            if not model["issues"]:
                st.download_button(
                    "Tải lời kể", model["narration"].encode("utf-8"),
                    file_name="narration.txt", mime="text/plain",
                )
    elif section in {"Visual Bible", "Kế hoạch ảnh", "Kế hoạch video"} and not model["issues"]:
        _render_scene_plan(st, documents, section, model["image_paths"])
    elif section in {"Tài nguyên", "Bộ ảnh nhân vật"}:
        paths = model["image_paths"]
        if section == "Bộ ảnh nhân vật":
            paths = [path for path in paths if path.startswith("characters/")]
        if not paths:
            st.info("Chưa có ảnh đã đối chiếu với danh mục tệp.")
        else:
            selected = st.selectbox("Ảnh trong gói", paths, key=f"unified_image_{section}")
            if selected in model["approved_fronts"]:
                st.caption("Ảnh FRONT đã được phê duyệt.")
            if model["identity"] == "NOT_INDEPENDENTLY_VERIFIED":
                st.caption("Tính nhất quán nhân vật trong ảnh cảnh chưa được xác minh độc lập.")
            st.image(str(directory / selected), caption=selected)

    files_by_section = {
        "Nội dung": ("content.json", "source_map.json"),
        "Nguồn & dẫn chứng": ("source_map.json",),
        "Kế hoạch ảnh": ("render_plan.json", "image_prompts.json"),
        "Visual Bible": ("visual_plan.json",),
        "Kế hoạch video": ("video_prompts.json",),
        "Kiểm định": ("validation_report.json", "amended_validation_report.json", "amended_stage3_validation_report.json"),
        "Chất lượng": ("media_review.json", "validation_report.json"),
        "Series": ("series_anchor.json",),
        "Gói & quy trình": ("package.json", "manifest.json", "amended_release.json", "amended_stage3_release.json"),
        "Công cụ": ("manifest.json",),
    }
    for name in files_by_section.get(section, ()):
        if name in documents:
            with st.expander(name, expanded=section in {"Series", "Kiểm định"}):
                st.json(documents[name], expanded=False)
        elif name in {"media_review.json", "series_anchor.json"}:
            st.info(f"Chưa có {name} trong gói.")
