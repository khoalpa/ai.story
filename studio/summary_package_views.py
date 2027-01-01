"""Summary package validation, asset, and delivery views."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping

from studio.artifact_validation import strict_json_bytes
from studio.studio_core import render_asset_browser, render_gate_viewer
from studio.summary_media_review import summary_media_review
from studio.summary_status import summary_asset_inventory, summary_delivery_audit_status
from studio.ui_components import render_empty_state


def render_summary_sources(st: Any, source_map: Mapping[str, Any]) -> None:
    """Expose the coverage and claim attribution recorded in source_map.json."""
    if not source_map:
        st.info("Gói chưa có hồ sơ nguồn.")
        return
    st.subheader("Độ bao phủ nguồn khai báo")
    coverage = source_map.get("coverage", {})
    if isinstance(coverage, Mapping):
        for column, (key, label) in zip(
            st.columns(3),
            (("requested", "Yêu cầu"), ("processed", "Đã xử lý"),
             ("unavailable", "Không có dữ liệu")),
        ):
            entries = coverage.get(key)
            column.metric(label, len(entries) if isinstance(entries, list) else "—")
            if isinstance(entries, list) and entries:
                with column.expander(f"Chi tiết · {label}"):
                    st.write(entries)

    for key, title, fields in (
        ("sources", "Danh mục nguồn", (
            ("source_id", "Mã nguồn"), ("title", "Tên nguồn"), ("kind", "Loại"),
            ("locator", "Vị trí"), ("rights", "Quyền sử dụng"),
        )),
        ("claims", "Dẫn chứng", (
            ("claim_id", "Mã"), ("statement", "Nhận định"), ("attribution", "Phân loại"),
            ("source_ids", "Mã nguồn"), ("locator", "Vị trí dẫn chứng"),
        )),
    ):
        rows = source_map.get(key)
        with st.expander(title, expanded=key == "claims"):
            if not isinstance(rows, list) or not rows:
                st.info("Gói chưa ghi nhận dữ liệu cho mục này.")
                continue
            st.dataframe(
                [{label: row.get(field) for field, label in fields}
                 for row in rows if isinstance(row, Mapping)],
                hide_index=True,
                width="stretch",
            )


def render_summary_validation_and_assets(st: Any, root: Path) -> None:
    validation_tab, assets_tab, delivery_tab = st.tabs(
        ["Kiểm định & chất lượng", "Tài nguyên", "Audio · phụ đề · video"]
    )
    with validation_tab:
        report_path = root / "summary_validation_report.json"
        if not report_path.is_file():
            render_empty_state(
                "Chưa có báo cáo kiểm định",
                "Build package hoặc cung cấp summary_validation_report.json để xem gate và bằng chứng.",
                icon="○",
            )
        else:
            try:
                report = strict_json_bytes(report_path.read_bytes())
            except (OSError, UnicodeError, ValueError, json.JSONDecodeError) as exc:
                st.error(f"Báo cáo kiểm định không hợp lệ: {exc}")
            else:
                checks = [row for row in report.get("checks", []) if isinstance(row, Mapping)]
                render_gate_viewer(
                    st,
                    checks,
                    limitations=report.get("limitations", []),
                )
    with assets_tab:
        try:
            assets = summary_asset_inventory(root)
        except (OSError, UnicodeError, ValueError, json.JSONDecodeError) as exc:
            st.error(f"Không thể đọc tài nguyên: {exc}")
            return
        if not assets:
            render_empty_state(
                "Chưa có render plan",
                "Tạo summary_render_plan.json để duyệt ảnh và binding theo cảnh.",
                icon="□",
            )
            return
        visible = render_asset_browser(st, assets, key="summary_asset")
        st.dataframe(
            [
                {
                    "Asset": row["asset_id"],
                    "Scene": row["scene_id"],
                    "Tỷ lệ": row["orientation"],
                    "Bắt buộc": row["required"],
                    "Trạng thái": row["status"],
                    "Review": row["review_status"],
                    "Kích thước": f"{row['width']}×{row['height']}" if row["width"] else "—",
                    "Dung lượng": row["size_bytes"],
                    "SHA-256": row["sha256"],
                    "Đường dẫn": row["path"],
                }
                for row in visible
            ],
            hide_index=True,
            width="stretch",
        )
    with delivery_tab:
        try:
            review = summary_media_review(root)
            deliveries = review["assets"]
            delivery_audit = summary_delivery_audit_status(root)
        except (OSError, UnicodeError, ValueError, json.JSONDecodeError) as exc:
            st.error(f"Không thể đọc media đầu ra: {exc}")
            return
        if not deliveries:
            render_empty_state(
                "Chưa có media giao nhận",
                "Đặt WAV/MP3, SRT/VTT hoặc MP4/WebM trong thư mục dự án để rà soát tại đây.",
                icon="▷",
            )
            return
        st.caption(
            "Thông số được đọc trực tiếp bằng media probe. Mỗi tệp chỉ PASS giao nhận khi "
            "manifest, audit package và dòng audit có SHA-256 chính xác đều khớp."
        )
        if delivery_audit["status"] == "PASS":
            st.success(f"Delivery audit khớp exact manifest · {delivery_audit['path']}")
        elif delivery_audit["status"] == "FAIL":
            st.error("Delivery audit không hợp lệ: " + "; ".join(delivery_audit["issues"]))
        else:
            st.info("Chưa có delivery audit liên kết với exact manifest hiện tại.")
        st.dataframe(
            [
                {
                    "Tệp": row["path"],
                    "Loại": row["kind"],
                    "Trạng thái": row["status"],
                    "Thời lượng": (
                        f"{row['duration_seconds']:.2f}s"
                        if row["duration_seconds"] is not None
                        else "—"
                    ),
                    "Codec video": row["video_codec"] or "—",
                    "Codec audio": row["audio_codec"] or "—",
                    "Resolution": row["resolution"] or "—",
                    "Frame rate": (
                        f"{row['frame_rate']:.3f} fps" if row["frame_rate"] is not None else "—"
                    ),
                    "Channel": (
                        f"{row['channels']} ({row['channel_layout'] or '—'})"
                        if row["channels"] is not None else "—"
                    ),
                    "Sample rate": (
                        f"{row['sample_rate']} Hz" if row["sample_rate"] is not None else "—"
                    ),
                    "Probe": row["technical_status"],
                    "Số cue": row["cue_count"] if row["cue_count"] is not None else "—",
                    "Dung lượng": row["size_bytes"],
                    "SHA-256": row["sha256"],
                    "Manifest": "MATCH" if row["manifest_match"] else "UNBOUND",
                    "Delivery audit": row["delivery_audit"],
                    "Lỗi": ", ".join(row["issues"] + ([row["probe_error"]] if row["probe_error"] else [])) or "—",
                }
                for row in deliveries
            ],
            hide_index=True,
            width="stretch",
        )
        st.markdown("##### Đối chiếu thời lượng")
        if review["parity"]:
            st.dataframe(
                [
                    {
                        "Media A": row["left"],
                        "Media B": row["right"],
                        "Trạng thái": row["status"],
                        "Chênh lệch": (
                            f"{row['delta_seconds']:.3f}s" if row["delta_seconds"] is not None else "—"
                        ),
                        "Ngưỡng": (
                            f"{row['tolerance_seconds']:.3f}s" if row["tolerance_seconds"] is not None else "—"
                        ),
                    }
                    for row in review["parity"]
                ],
                hide_index=True,
                width="stretch",
            )
            failed_pairs = [row for row in review["parity"] if row["status"] == "FAIL"]
            if failed_pairs:
                st.error(f"Có {len(failed_pairs)} cặp narration/subtitle/video lệch thời lượng.")
            elif all(row["status"] == "PASS" for row in review["parity"]):
                st.success("Thời lượng narration, subtitle và video nằm trong ngưỡng parity.")
        else:
            st.info("Cần ít nhất hai loại narration, subtitle hoặc video để kiểm duration parity.")
        selected = st.selectbox(
            "Xem trước media",
            [row["path"] for row in deliveries if row["kind"] in {"AUDIO", "VIDEO"}],
            index=None,
            placeholder="Chọn audio hoặc video",
            key="summary_delivery_preview",
        )
        if selected:
            row = next(item for item in deliveries if item["path"] == selected)
            path = root / selected
            (st.audio if row["kind"] == "AUDIO" else st.video)(str(path))



__all__ = ["render_summary_validation_and_assets"]

