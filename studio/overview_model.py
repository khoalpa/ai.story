"""Project dashboard data and readiness assessment."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Mapping

from studio.audio_delivery_report import format_duration, inspect_audio_delivery
from studio.overview_reports import (
    _existing_path,
    _package_versions,
    _persisted_audio_summary,
    _persisted_video_summary,
    _story_word_count,
    _validation_counts,
    _video_aspect_name,
)
from studio.package_quality_report import _items, _object
from studio.project_review import required_report_keys
from studio.story_images import (
    inspect_story_images,
    visual_plan_image_stems,
)
from studio.story_package_source import (
    REPORT_SPECS,
)
from studio.story_repetition import analyze_story_repetition
from studio.video_delivery_report import (
    build_video_delivery_summary,
    quality_failure_reasons,
)

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}


def workflow_verdict(status: str) -> tuple[str, str]:
    """Map a verified workflow status to its overview message and Streamlit call."""
    return {
        "PASS": ("Gói đạt các phép kiểm tra đã chạy", "success"),
        "PARTIAL": ("Gói đã kiểm định nhưng chưa hoàn tất", "warning"),
        "FAIL": ("Gói có lỗi cần xử lý", "error"),
        "NOT_VERIFIED": ("Gói chưa được xác minh đầy đủ", "warning"),
    }.get(status, ("Gói chưa được xác minh đầy đủ", "warning"))


def assemble_overview_model(
    reports: Mapping[str, Mapping[str, Any]],
    statuses: Mapping[str, str],
    state: Mapping[str, Any],
    *,
    output_dir: Path,
    review: Mapping[str, Any],
) -> dict[str, Any]:
    """Build a presentation-neutral overview from reports and current session state."""
    story = _object(reports.get("story"))
    validation = _object(reports.get("validation"))
    anchor = _object(reports.get("anchor"))
    meta = _object(story.get("meta"))
    continuity = _object(anchor.get("continuity"))
    passed_checks, failed_checks, total_checks = _validation_counts(validation)
    limitations = _items(validation.get("limitations"))
    remaining_work = _items(validation.get("remaining_work"))
    repetition = analyze_story_repetition(story) if story else {"summary": {}}
    repetition_summary = _object(repetition.get("summary"))
    repetition_pairs = int(repetition_summary.get("pair_count") or 0)
    repeated_sentences = int(repetition_summary.get("affected_sentence_count") or 0)
    image_assets = inspect_story_images(output_dir)

    # The settings snapshots make this section useful before a render and keep
    # it populated when Streamlit stops rendering the workspace-owned widgets.
    # A completed run remains authoritative for fields captured at render time.
    audio_summary = {
        **_persisted_audio_summary(reports),
        **_object(state.get("audio_production_settings")),
        **_object(state.get("last_result_summary")),
    }
    video_variants = reports.get("video_deliveries")
    video_summary = {
        **_persisted_video_summary(
            video_variants,
            _object(state.get("video_production_settings")).get("aspect")
            or state.get("video_aspect"),
        ),
        **_object(state.get("video_production_settings")),
        **_object(state.get("video_last_summary")),
    }
    root = Path.cwd()
    audio_path = _existing_path(
        audio_summary.get("out_file") or state.get("audio_last_output"), root=root
    )
    subtitle_path = _existing_path(
        audio_summary.get("srt_path") or state.get("audio_last_srt_output"), root=root
    )
    delivery = inspect_audio_delivery(reports, output_dir)
    handoff_audio = next(
        (
            row["path"]
            for row in delivery["artifacts"]
            if row["key"] == "audio" and row["exists"]
        ),
        None,
    )
    handoff_subtitle = next(
        (
            row["path"]
            for row in delivery["artifacts"]
            if row["key"] == "subtitle" and row["exists"]
        ),
        None,
    )
    audio_path = audio_path or handoff_audio
    subtitle_path = subtitle_path or handoff_subtitle
    video_path = _existing_path(
        state.get("video_last_output") or video_summary.get("output"), root=root
    )
    video_deliveries = build_video_delivery_summary(
        video_variants if isinstance(video_variants, Mapping) else {}, output_dir
    )
    manifest_video = next(
        (item["video_path"] for item in video_deliveries if item["video_path"]), None
    )
    video_path = video_path or manifest_video
    for item in video_deliveries:
        item["ready"] = item["ready"] and not item["failed_checks"]
    ready_videos = sum(item["ready"] for item in video_deliveries)
    failed_video_deliveries = [item for item in video_deliveries if not item["ready"]]
    failed_video_labels = ", ".join(item["label"] for item in failed_video_deliveries)
    video_failure_details = [
        {
            "label": item["label"],
            "reasons": (
                quality_failure_reasons(item)
                + [
                    issue
                    for issue in item["issues"]
                    if "phép kiểm tra chất lượng chưa đạt" not in issue
                ]
                if item["failed_checks"] or item["issues"]
                else ["Video chưa đáp ứng đầy đủ điều kiện bàn giao."]
            ),
        }
        for item in failed_video_deliveries
    ]
    outline = story.get("outline")
    expected_scenes = len(outline) if isinstance(outline, (list, dict)) else 0

    workflow = review["workflow"]
    stage = workflow["stage"]
    if workflow.get("package_kind") == "SUMMARY":
        manifest_files = _items(_object(workflow.get("manifest")).get("files"))
        for aspect, item in image_assets.items():
            declared_names = {
                Path(str(row.get("path"))).name
                for row in manifest_files
                if str(row.get("path") or "").startswith(f"{aspect}/")
                and Path(str(row.get("path"))).suffix.lower() in IMAGE_SUFFIXES
            }
            declared_stems = {Path(name).stem.casefold() for name in declared_names}
            images = item["images"]
            item["count"] = sum(stem in images for stem in declared_stems)
            item["expected"] = len(declared_stems)
            item["missing"] = sorted(
                name
                for name in declared_names
                if Path(name).stem.casefold() not in images
            )
            item["noncanonical"] = [
                name for name in item["noncanonical"] if name in declared_names
            ]
            item["wrong_size"] = [
                detail
                for detail in item["wrong_size"]
                if detail.split(" (", 1)[0] in declared_names
            ]
            item["prompt_conformant"] = bool(declared_stems) and not any(
                item[key] for key in ("missing", "noncanonical", "wrong_size")
            )
    selected_aspect = _video_aspect_name(
        video_summary.get("aspect") or state.get("video_aspect")
    )
    selected_images = image_assets[selected_aspect]
    scenes_dir = _existing_path(
        video_summary.get("scenes_dir")
        or state.get("video_input_scenes_dir")
        or state.get("video_scenes_input"),
        root=root,
    ) or Path(selected_images["directory"])
    # Resolve video readiness only after Summary assets have been normalized
    # from the canonical manifest. Otherwise the projected Story visual plan
    # can make an eight-scene Summary appear to require cover/greeting/
    # farewell/outro and incorrectly report 8/12.
    if scenes_dir.resolve() == Path(selected_images["directory"]).resolve():
        scene_count = int(selected_images["count"])
        required_scene_images = int(selected_images["expected"])
    else:
        available_stems = (
            {
                path.stem.casefold()
                for path in scenes_dir.iterdir()
                if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES
            }
            if scenes_dir.is_dir()
            else set()
        )
        active_stems = visual_plan_image_stems(output_dir)
        scene_count = sum(stem in available_stems for stem in active_stems)
        required_scene_images = len(active_stems)
    production_ready = review["story_ready"]
    completed = bool(
        delivery["ready"]
        and delivery["passed"]
        and video_deliveries
        and ready_videos == len(video_deliveries)
    )
    workflow_status = workflow.get(
        "overall_status", workflow.get("status", "NOT_VERIFIED")
    )
    if not story and not validation and not reports.get("workflow"):
        verdict = "Chưa đủ dữ liệu"
        verdict_kind = "warning"
    elif workflow_status == "FAIL":
        verdict, verdict_kind = workflow_verdict(workflow_status)
    elif stage and workflow_status in {"PASS", "PARTIAL", "NOT_VERIFIED"}:
        verdict, verdict_kind = workflow_verdict(workflow_status)
    elif (
        failed_checks
        or remaining_work
        or review["issues"]
        or (validation and not production_ready)
    ):
        verdict = "Cần xử lý"
        verdict_kind = "error"
    elif completed:
        verdict = "Media đạt kiểm định · gói truyện chưa xác minh"
        verdict_kind = "info"
    elif production_ready:
        verdict = "Sẵn sàng sản xuất"
        verdict_kind = "info"
    else:
        verdict = "Chưa đủ dữ liệu"
        verdict_kind = "warning"

    title = str(meta.get("title") or "Dự án chưa đặt tên")
    episode = meta.get("episode") or continuity.get("latest_episode")
    series = str(meta.get("series") or _object(anchor.get("series")).get("title") or "")
    project_label = title + (f" · Tập {episode}" if episode not in {None, ""} else "")
    missing = [
        label
        for key, (_filename, label, _validator) in REPORT_SPECS.items()
        if statuses.get(key) == "Thiếu" and key in required_report_keys(reports)
    ]
    if (
        workflow.get("package_kind") == "SUMMARY"
        and (output_dir / "summary_validation_report.json").is_file()
    ):
        missing = [label for label in missing if label != REPORT_SPECS["validation"][1]]

    failed_workflow_checks = [
        row for row in _items(workflow.get("checks")) if row.get("status") == "FAIL"
    ]
    workflow_issue_texts = {
        f"{row.get('check')}: {row.get('detail')}" for row in failed_workflow_checks
    }
    actions: list[dict[str, str]] = [
        {
            "workspace": "Story Studio",
            "section": issue["section"],
            "text": issue["text"],
        }
        for issue in review["issues"]
        if not str(issue.get("text", "")).startswith("stage_gates:")
        and str(issue.get("text", "")) not in workflow_issue_texts
    ]
    integrity_status = workflow.get("integrity_status", "NOT_VERIFIED")
    completion_status = workflow.get("package_completion_status") or _object(
        workflow.get("manifest")
    ).get("status")
    stage_gate_status = workflow.get("stage_gate_status", "NOT_VERIFIED")
    workflow_blockers: list[dict[str, str]] = []
    if stage and integrity_status == "FAIL":
        failure_details = "; ".join(
            str(row.get("detail"))
            for row in failed_workflow_checks
            if row.get("detail")
        )
        detail_label = f" Nguyên nhân: {failure_details}" if failure_details else ""
        workflow_blockers.append(
            {
                "workspace": "Story Studio",
                "section": "Gói & quy trình",
                "text": "Manifest hoặc file trong gói không còn đồng bộ. "
                "Mở Gói & quy trình, xem trước thay đổi, tạo bản sao lưu "
                f"và sửa tính toàn vẹn trước khi tiếp tục.{detail_label}",
            }
        )
    if (
        stage
        and completion_status
        and completion_status != "COMPLETE"
        and stage_gate_status == "PASS"
    ):
        workflow_blockers.append(
            {
                "workspace": "Story Studio",
                "section": "Gói & quy trình",
                "text": f"Hoàn tất Stage hiện tại: manifest đang ở trạng thái {completion_status}.",
            }
        )
    if stage and stage_gate_status != "PASS" and integrity_status != "FAIL":
        unresolved_gates = [
            str(row.get("id") or "UNKNOWN")
            for row in _items(validation.get("checks"))
            if row.get("required") is True
            and row.get("status") not in {"PASS", "NOT_APPLICABLE"}
        ]
        gate_label = (
            ", ".join(unresolved_gates) if unresolved_gates else stage_gate_status
        )
        remaining_label = (
            f" · {len(remaining_work)} đầu việc còn lại" if remaining_work else ""
        )
        workflow_blockers.append(
            {
                "workspace": "Story Studio",
                "section": "Kiểm định",
                "text": f"Hoàn tất kiểm định {stage}: {gate_label}{remaining_label}.",
            }
        )
    actions = workflow_blockers + actions
    if story and not stage:
        actions.insert(
            0,
            {
                "workspace": "Story Studio",
                "section": "Gói & quy trình",
                "text": "Mở story.zip để kiểm tra manifest; không suy stage từ thư mục hoặc tên file.",
            },
        )
    asset_problems = review["asset_issues"] if story else []
    if asset_problems:
        examples = "; ".join(
            f"{row['name']}: {row['status']}" for row in asset_problems[:3]
        )
        actions.append(
            {
                "workspace": "Story Studio",
                "section": "Tài nguyên",
                "text": f"{len(asset_problems)} ảnh cần kiểm tra · {examples}",
            }
        )
    if missing:
        actions.append(
            {
                "workspace": "Story Studio",
                "text": "Bổ sung dữ liệu: " + ", ".join(missing) + ".",
            }
        )
    if failed_checks and (not stage or stage_gate_status == "PASS"):
        actions.append(
            {
                "workspace": "Story Studio",
                "section": "Kiểm định",
                "text": f"Xử lý {failed_checks} phép kiểm tra chưa đạt.",
            }
        )
    if remaining_work and (not stage or stage_gate_status == "PASS"):
        actions.append(
            {
                "workspace": "Story Studio",
                "section": "Kiểm định",
                "text": f"Hoàn tất {len(remaining_work)} đầu việc còn lại trong validation_report.json.",
            }
        )
    if repetition_pairs:
        actions.append(
            {
                "workspace": "Story Studio",
                "text": f"Xem lại {repetition_pairs} cặp câu lặp hoặc gần trùng trong Nội dung → Lặp câu.",
            }
        )
    package_blocked = bool(workflow_blockers)
    if stage in {"STAGE1", "STAGE2"}:
        actions.append(
            {
                "workspace": "Story Studio",
                "section": "Gói & quy trình",
                "text": "Hoàn tất kiểm định gói hiện tại trước khi chuyển stage thủ công; chưa yêu cầu render audio/video.",
            }
        )
    elif package_blocked:
        pass
    elif not audio_path:
        actions.append(
            {"workspace": "Audio Studio", "text": "Render audio và phụ đề từ kịch bản."}
        )
    elif reports.get("audio_quality") and not delivery["passed"]:
        actions.append(
            {
                "workspace": "Story Studio",
                "text": "Mở Âm thanh & phụ đề và xử lý các phép kiểm tra audio chưa đạt.",
            }
        )
    elif delivery["issues"]:
        actions.append({"workspace": "Story Studio", "text": delivery["issues"][0]})
    elif video_deliveries and ready_videos < len(video_deliveries):
        actions.append(
            {
                "workspace": "Story Studio",
                "section": "Video đầu ra",
                "text": f"Video chưa đạt: {failed_video_labels}. Mở kết quả để xem lý do và kiểm tra lại.",
            }
        )
    elif not video_path:
        asset_note = ""
        if required_scene_images and scene_count < required_scene_images:
            asset_note = (
                f"; hiện có {scene_count}/{required_scene_images} ảnh {selected_aspect}"
            )
        actions.append(
            {
                "workspace": "Video Studio",
                "text": "Chuẩn bị asset và render video" + asset_note + ".",
            }
        )
    if not actions:
        actions.append(
            {
                "workspace": "Overview",
                "text": "Không có hành động bắt buộc; dự án đã sẵn sàng.",
            }
        )

    for index, action in enumerate(actions):
        action["severity"] = (
            "blocking"
            if index < len(workflow_blockers)
            else "warning"
            if action.get("workspace") != "Overview"
            else "info"
        )

    candidates = [
        path
        for path in (
            output_dir / name for name, _label, _validator in REPORT_SPECS.values()
        )
        if path.exists()
    ] + [path for path in (audio_path, subtitle_path, video_path) if path]
    candidates += (
        [path for path in output_dir.rglob("*") if path.is_file()]
        if output_dir.is_dir()
        else []
    )
    last_updated = max((path.stat().st_mtime for path in candidates), default=None)

    estimated_minutes = meta.get("estimated_minutes")
    duration_label = (
        f"{estimated_minutes:.1f} phút"
        if type(estimated_minutes) is int or type(estimated_minutes) is float
        else "—"
    )
    return {
        "review": review,
        "workflow": workflow,
        "gate_summary": (
            f"Báo cáo kiểm định: {passed_checks}/{total_checks} đạt hoặc không áp dụng"
            if total_checks
            else "Chưa có validation_report.json được hỗ trợ"
        ),
        "has_audio_quality": bool(reports.get("audio_quality")),
        "has_handoff": bool(reports.get("handoff")),
        "project_label": project_label,
        "series": series,
        "output_dir": str(output_dir.resolve()),
        "verdict": verdict,
        "verdict_kind": verdict_kind,
        "updated": datetime.fromtimestamp(last_updated).strftime("%d/%m/%Y %H:%M")
        if last_updated
        else "—",
        "package_versions": _package_versions(reports),
        "metrics": [
            ("Thời lượng dự kiến", duration_label),
            ("Số từ", f"{_story_word_count(story):,}" if story else "—"),
            ("Số cảnh", str(expected_scenes) if expected_scenes else "—"),
            ("Kiểm định", f"{passed_checks}/{total_checks}" if total_checks else "—"),
            ("Trạng thái báo cáo", str(validation.get("status") or "—")),
            ("Giới hạn đã ghi nhận", str(len(limitations))),
            (
                "Vấn đề cần xử lý",
                str(
                    failed_checks
                    + len(remaining_work)
                    + len(review["issues"])
                    + len(asset_problems)
                ),
            ),
            ("Câu lặp cần xem", str(repeated_sentences)),
        ],
        "pipeline": [
            (
                "Story",
                "Đạt"
                if production_ready
                else ("Cần xử lý" if validation else "Chưa có"),
            ),
            (
                "Audio",
                "Đạt"
                if delivery["passed"]
                else ("Đã render" if audio_path else "Chưa render"),
            ),
            (
                "Handoff",
                "Sẵn sàng"
                if delivery["ready"]
                else ("Cần xử lý" if reports.get("handoff") else "Chưa có"),
            ),
            (
                "Video",
                f"{ready_videos}/{len(video_deliveries)} đạt"
                if video_deliveries
                else (
                    "Đã render"
                    if video_path
                    else ("Chờ asset" if audio_path else "Chưa sẵn sàng")
                ),
            ),
            ("Media đầu ra", "Đạt kiểm định" if completed else "Chưa đủ kiểm định"),
        ],
        "progress_pipeline": [
            ("Nội dung", "Đạt" if story else "Chưa có"),
            (
                "Kiểm định",
                f"{passed_checks}/{total_checks} đạt"
                if total_checks and not failed_checks
                else (f"{failed_checks} lỗi" if failed_checks else "Chưa có"),
            ),
            (
                "Audio",
                "Đạt"
                if delivery["passed"]
                else ("Đã render" if audio_path else "Chưa render"),
            ),
            (
                "Hình ảnh",
                f"{scene_count}/{required_scene_images}"
                if required_scene_images
                else "Chưa áp dụng",
            ),
            (
                "Video",
                f"{ready_videos}/{len(video_deliveries)} đạt"
                if video_deliveries
                else (
                    "Đã render"
                    if video_path
                    else ("Chờ asset" if audio_path else "Chưa sẵn sàng")
                ),
            ),
        ],
        "progress_states": [
            {
                "label": "Nội dung",
                "status": "Đạt" if story else "Chưa có",
                "tone": "success" if story else "neutral",
                "reason": "" if story else "Chưa có nội dung truyện.",
            },
            {
                "label": "Kiểm định",
                "status": f"{passed_checks}/{total_checks} đạt"
                if total_checks and not failed_checks
                else (f"{failed_checks} lỗi" if failed_checks else "Chưa có"),
                "tone": "success"
                if total_checks and not failed_checks
                else ("error" if failed_checks else "neutral"),
                "reason": f"{failed_checks} phép kiểm tra chưa đạt."
                if failed_checks
                else ("Chưa có dữ liệu kiểm định." if not total_checks else ""),
            },
            {
                "label": "Audio",
                "status": "Đạt"
                if delivery["passed"]
                else ("Đã render" if audio_path else "Chưa render"),
                "tone": "success"
                if delivery["passed"]
                else ("warning" if audio_path else "neutral"),
                "reason": ""
                if delivery["passed"]
                else (
                    delivery["issues"][0]
                    if delivery["issues"]
                    else "Audio chưa được kiểm định."
                ),
            },
            {
                "label": "Hình ảnh",
                "status": f"{scene_count}/{required_scene_images}"
                if required_scene_images
                else "Chưa áp dụng",
                "tone": "success"
                if required_scene_images and scene_count >= required_scene_images
                else ("warning" if required_scene_images else "neutral"),
                "reason": (
                    f"Thiếu {required_scene_images - scene_count} ảnh {selected_aspect}."
                    if required_scene_images and scene_count < required_scene_images
                    else ""
                ),
            },
            {
                "label": "Video",
                "status": f"{ready_videos}/{len(video_deliveries)} đạt"
                if video_deliveries
                else (
                    "Đã render"
                    if video_path
                    else ("Chờ asset" if audio_path else "Chưa sẵn sàng")
                ),
                "tone": "success"
                if video_deliveries and ready_videos == len(video_deliveries)
                else ("warning" if video_deliveries or video_path else "neutral"),
                "reason": f"Chưa đạt: {failed_video_labels}."
                if failed_video_labels
                else (
                    "Chưa có video đầu ra để kiểm tra."
                    if not video_path
                    else "Video chưa có báo cáo kiểm định."
                ),
            },
        ],
        "video_failure_details": video_failure_details,
        "audio_delivery": {
            "ready": delivery["ready"],
            "passed": delivery["passed"],
            "cue_count": delivery["cue_count"],
            "segment_count": delivery["segment_count"],
            "duration": format_duration(delivery["duration_seconds"]),
            "checks": f"{delivery['checks_passed']}/{delivery['checks_total']}"
            if delivery["checks_total"]
            else "—",
            "artifacts": f"{sum(row['exists'] and row['size_matches'] for row in delivery['artifacts'])}/3",
            "issues": delivery["issues"],
        },
        "video_deliveries": video_deliveries,
        "image_assets": image_assets,
        "audio": {
            "TTS provider": audio_summary.get("tts_provider", "—"),
            "Định dạng": str(audio_summary.get("audio_format") or "—").upper(),
            "Pacing": audio_summary.get("pacing_preset", "—"),
            "Loudness": audio_summary.get("loudness_profile", "—"),
            "Nhạc nền": audio_summary.get("bgm", "—"),
            "Segments": audio_summary.get("segment_count", "—"),
        },
        "video": {
            "Chế độ": video_summary.get("mode", "—"),
            "Tỷ lệ": video_summary.get("aspect", "—"),
            "Encoding": video_summary.get("encoding_profile", "—"),
            "FPS": video_summary.get("video_fps", "—"),
            "Phụ đề": "Bật"
            if video_summary.get("show_subtitles")
            else ("Tắt" if video_summary else "—"),
            f"Ảnh · {selected_aspect.title()}": f"{scene_count}/{required_scene_images}",
        },
        "resources": [
            (
                "Kịch bản",
                "Có dữ liệu" if story else "Thiếu",
                f"{_story_word_count(story):,} từ" if story else "—",
                str(output_dir / "story.json") if story else "",
            ),
            (
                "Audio",
                "Đạt"
                if delivery["passed"]
                else ("Hoàn tất" if audio_path else "Chưa render"),
                format_duration(delivery["duration_seconds"])
                if delivery["duration_seconds"]
                else str(
                    audio_summary.get("estimated_duration")
                    or audio_summary.get("audio_format")
                    or "—"
                ),
                str(audio_path or ""),
            ),
            (
                "Phụ đề",
                "Hoàn tất" if subtitle_path else "Chưa có",
                f"{delivery['cue_count']:,} câu"
                if delivery["cue_count"]
                else str(audio_summary.get("segment_count") or "—"),
                str(subtitle_path or ""),
            ),
            (
                "Handoff",
                "Sẵn sàng"
                if delivery["ready"]
                else ("Cần kiểm tra" if reports.get("handoff") else "Chưa có"),
                f"{sum(row['exists'] and row['size_matches'] for row in delivery['artifacts'])}/3 tài nguyên",
                str(output_dir / "audio_video_handoff.json")
                if reports.get("handoff")
                else "",
            ),
            *[
                (
                    f"Ảnh · {aspect.title()}",
                    "Đủ file" if item["count"] == item["expected"] else "Thiếu",
                    f"{item['count']}/{item['expected']} ảnh",
                    str(item["directory"]),
                )
                for aspect, item in image_assets.items()
                if stage != "STAGE1"
                and not (stage == "STAGE2" and aspect == "portrait")
            ],
            *[
                (
                    f"Video · {item['label']}",
                    "Đạt" if item["ready"] else "Cần kiểm tra",
                    f"{item['resolution']} · {format_duration(item['duration'])}",
                    str(item["video_path"] or ""),
                )
                for item in video_deliveries
            ],
            *(
                []
                if video_deliveries
                else [
                    (
                        "Video",
                        "Hoàn tất" if video_path else "Chưa render",
                        str(video_summary.get("aspect") or "—"),
                        str(video_path or ""),
                    )
                ]
            ),
        ],
        "actions": actions,
        "primary_action": actions[0],
    }
