"""Present image readiness findings in Video Studio."""
from typing import Any

import streamlit as st

from video.validation import ImageReadinessReport


def _image_readiness_rows(report: ImageReadinessReport) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for asset in report.assets:
        factor = 1.0
        if asset.width and asset.height:
            factor = min(report.expected_width / asset.width, report.expected_height / asset.height)
        rows.append(
            {
                "role": asset.role,
                "status": asset.level,
                "file": asset.path.name,
                "path": str(asset.path),
                "zone": asset.zone or "",
                "size": f"{asset.width}x{asset.height}" if asset.width and asset.height else "",
                "Phóng ảnh": f"{factor:.3g}×".replace(".", ",") if factor > 1 else "",
                "detail": asset.message,
            }
        )
    return rows


def _image_readiness_summary(report: ImageReadinessReport) -> dict[str, Any]:
    return {
        "ready": report.ready,
        "expected_resolution": f"{report.expected_width}x{report.expected_height}",
        "scene_count": report.scene_count,
        "mapped_zones": list(report.mapped_zones),
        "missing_zones": list(report.missing_zones),
        "unmatched_files": [path.name for path in report.unmatched_files],
        "errors": report.errors,
        "warnings": report.warnings,
    }


def _render_image_readiness_report(report: ImageReadinessReport) -> None:
    width, height = report.expected_width, report.expected_height
    upscale_groups: dict[tuple[int, int], int] = {}
    for asset in report.assets:
        if asset.level == "error" or not asset.width or not asset.height:
            continue
        if min(width / asset.width, height / asset.height) > 1:
            size = (asset.width, asset.height)
            upscale_groups[size] = upscale_groups.get(size, 0) + 1

    rows = []
    for label, role, prefixes, fallback, action in (
        ("Ảnh mở đầu", "opening cover", ("Cover-first is enabled", "Opening cover was not found"),
         "Thiếu ảnh mở đầu. Dùng cảnh đầu tiên.", "Chọn ảnh mở đầu tại Đầu vào."),
        ("Ảnh kết thúc", "end screen", ("End screen is enabled",),
         "Thiếu outro.png. Giữ cảnh cuối.", "Đặt outro.png trong thư mục ảnh cảnh."),
    ):
        boundary_asset = next((item for item in report.assets if item.role == role), None)
        if boundary_asset is not None:
            status = f"Không đọc được {boundary_asset.path.name}." if boundary_asset.level == "error" else boundary_asset.path.name
            rows.append({"Hạng mục": label, "Trạng thái": status, "Thao tác": action if boundary_asset.level == "error" else ""})
        elif any(message.startswith(prefixes) for message in report.warnings):
            rows.append({"Hạng mục": label, "Trạng thái": fallback, "Thao tác": action})
    for (source_width, source_height), count in upscale_groups.items():
        factor = min(width / source_width, height / source_height)
        scale = f"{factor:.2f}".rstrip("0").rstrip(".").replace(".", ",")
        rows.append({
            "Hạng mục": "Độ phân giải",
            "Trạng thái": f"{count} ảnh · {source_width} × {source_height} px · phóng {scale}×",
            "Thao tác": "Xem tệp trong Chi tiết kỹ thuật.",
        })

    scenes_ready = sum(asset.role == "scene" and asset.level != "error" for asset in report.assets)
    with st.container(border=True):
        if not report.ready:
            st.error("Chưa thể render")
            for error in dict.fromkeys(report.errors):
                st.write(error)
            st.caption("Kiểm tra lại tệp hoặc thư mục ảnh tại Đầu vào.")
        elif report.warnings or upscale_groups:
            st.warning("Có thể render · Có lưu ý")
        else:
            st.success("Sẵn sàng")
        aspect = "16:9" if width > height else "9:16"
        scene_count_label = f"{scenes_ready}/{report.scene_count} ảnh cảnh · " if report.scene_count else ""
        st.caption(f"{scene_count_label}{aspect} · Đầu ra {width} × {height} px")
        if rows:
            st.dataframe(rows, hide_index=True, width="stretch")
        with st.expander("Chi tiết kỹ thuật"):
            if report.assets:
                st.dataframe(_image_readiness_rows(report), hide_index=True, width="stretch")
            for warning in dict.fromkeys(report.warnings):
                st.write(warning)
