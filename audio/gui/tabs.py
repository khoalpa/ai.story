from __future__ import annotations

from pathlib import Path

import streamlit as st

from audio.gui.diagnostics_blocks import render_runtime_diagnostics_block
from audio.gui.service import (
    _resolve_vieneu_device_for_runtime,
    describe_vieneu_cuda_turbo_path,
    resolve_vieneu_runtime_mode,
)
from audio.render_job_repository import JobRepository
from audio.runtime_checks import (
    collect_runtime_diagnostics_for_settings,
    runtime_diagnostics_to_lines,
)

from .batch import render_batch_tab as _render_batch_tab
from .constants import DEFAULT_STORE_PATH
from .history import render_run_history
from .run_panel import render_input_tab as _render_input_tab
from .run_panel import render_preview_tab
from .run_panel import render_run_tab as _render_run_tab
from .run_panel import render_test_tts_tab as _render_test_tts_tab


def _build_repository(settings: dict) -> JobRepository:
    store_path = Path(str(settings.get("store_path") or DEFAULT_STORE_PATH))
    store_path.parent.mkdir(parents=True, exist_ok=True)
    return JobRepository(str(store_path))


def render_input_tab(settings: dict) -> None:
    del settings
    st.subheader("Đầu vào")
    st.caption("Chuẩn bị và kiểm tra kịch bản trước khi chọn giọng đọc và tạo âm thanh.")
    _render_input_tab()


def render_run_tab(settings: dict) -> None:
    st.subheader("Kết xuất")
    st.caption("Xác thực cấu hình, kiểm tra kịch bản và tạo âm thanh cùng phụ đề.")
    repository = _build_repository(settings)
    _render_run_tab(settings, repository)


def render_test_tts_tab(settings: dict) -> None:
    st.subheader("Nghe thử")
    st.caption("Nghe thử nhà cung cấp và giọng đọc trước khi tạo toàn bộ âm thanh.")
    _render_test_tts_tab(settings)


def render_preview_logs_tab(settings: dict) -> None:
    del settings
    st.subheader("Kết quả & nhật ký")
    st.caption("Nghe đầu ra gần nhất; nhật ký kỹ thuật được thu gọn ở cuối trang.")
    render_preview_tab()


def render_batch_tab(settings: dict) -> None:
    st.subheader("Hàng loạt")
    st.caption("Chạy nhiều tác vụ từ danh sách và thử lại các tác vụ đủ điều kiện.")
    repository = _build_repository(settings)
    _render_batch_tab(settings, repository)


def render_history_tab(settings: dict) -> None:
    st.subheader("Lịch sử")
    st.caption("Xem các tác vụ âm thanh đã hoàn tất hoặc thất bại.")
    render_run_history(_build_repository(settings), show_heading=False)


def _doctor_asset_rows(settings: dict) -> list[dict[str, str]]:
    profile_root = Path(str(settings.get("profile_root") or "")).expanduser()
    asset_profile = str(settings.get("asset_profile") or "").strip()
    profile_dir = profile_root / asset_profile if profile_root and asset_profile else None
    demo_manifest = profile_dir / "manifest.json" if profile_dir is not None else None
    bgm_dir = Path(str(settings.get("bgmdir") or "")).expanduser() if str(settings.get("bgmdir") or "").strip() else None
    abbr_map = Path(str(settings.get("abbr_map") or "")).expanduser() if str(settings.get("abbr_map") or "").strip() else None
    bgm_config = Path(str(settings.get("bgm_config") or "")).expanduser() if str(settings.get("bgm_config") or "").strip() else None

    rows = [
        {"check": "Thư mục hồ sơ", "path": str(profile_root), "status": "OK" if profile_root.is_dir() else "missing"},
        {"check": "Hồ sơ tài nguyên", "path": str(profile_dir or ""), "status": "OK" if profile_dir is not None and profile_dir.is_dir() else ("not set" if not asset_profile else "missing")},
        {"check": "Danh mục hồ sơ", "path": str(demo_manifest or ""), "status": "OK" if demo_manifest is not None and demo_manifest.is_file() else ("not set" if demo_manifest is None else "missing")},
        {"check": "Thư mục nhạc nền", "path": str(bgm_dir or ""), "status": "OK" if bgm_dir is not None and bgm_dir.is_dir() else ("not set" if bgm_dir is None else "missing")},
        {"check": "Bảng từ viết tắt", "path": str(abbr_map or ""), "status": "OK" if abbr_map is not None and abbr_map.is_file() else ("not set" if abbr_map is None else "missing")},
        {"check": "Cấu hình nhạc nền", "path": str(bgm_config or ""), "status": "OK" if bgm_config is not None and bgm_config.is_file() else ("not set" if bgm_config is None else "missing")},
    ]
    return rows


def render_doctor_tab(settings: dict) -> None:
    st.subheader("Kiểm tra hệ thống")
    st.caption("Kiểm tra môi trường, dịch vụ, tài nguyên và cấu hình trước khi kết xuất.")
    diagnostics = collect_runtime_diagnostics_for_settings(
        str(settings.get("ffmpeg_exe") or ""),
        str(settings.get("ffprobe_exe") or ""),
        tts_provider=str(settings.get("tts_provider") or "edge"),
        vieneu_mode=str(settings.get("vieneu_mode") or "standard"),
    )

    runtime_lines = runtime_diagnostics_to_lines(diagnostics)
    checks = (*diagnostics.tools, *diagnostics.dependencies)
    issue_count = sum(not check.available for check in checks)
    col1, col2, col3 = st.columns(3)
    col1.metric("Dịch vụ tổng hợp giọng nói", str(settings.get("tts_provider") or "-"))
    col2.metric("Kiểm tra môi trường", len(runtime_lines))
    col3.metric("Vấn đề", max(issue_count, 0))

    render_device = str(settings.get("vieneu_device") or "auto").strip().lower() or "auto"
    effective_mode = resolve_vieneu_runtime_mode(
        settings.get("vieneu_core"),
        settings.get("vieneu_mode"),
        render_device,
        settings.get("vieneu_model_name"),
    )
    runtime_device = _resolve_vieneu_device_for_runtime(render_device)
    is_vieneu = str(settings.get("tts_provider") or "edge").strip().lower() == "vieneu"
    if render_device == "auto":
        badge_label = f"Thiết bị tạo âm thanh tự động → {runtime_device}"
    else:
        badge_label = f"Thiết bị tạo âm thanh {render_device}"
    badge_color = "#dbeafe" if runtime_device == "cuda" else "#e2e8f0"
    badge_text = "#1d4ed8" if runtime_device == "cuda" else "#334155"

    st.markdown(
        f"<span style='display:inline-block;padding:0.18rem 0.55rem;border-radius:999px;"
        f"background:{badge_color};color:{badge_text};font-size:0.78rem;font-weight:700;"
        f"line-height:1.1'>{badge_label}</span>",
        unsafe_allow_html=True,
    )

    effective_mode_label = str(effective_mode or settings.get("vieneu_mode") or "standard")
    st.caption(
        "Chế độ VieNeu · "
        f"{effective_mode_label} · Thiết bị {render_device} (đang dùng {runtime_device}) · "
        f"Mô hình {str(settings.get('vieneu_model_name') or '-').strip() or '-'}"
    )

    if is_vieneu and runtime_device == "cuda":
        cuda_notice = describe_vieneu_cuda_turbo_path(
            core=settings.get("vieneu_core"),
            mode=settings.get("vieneu_mode"),
            device=render_device,
        )
        if cuda_notice:
            st.warning(cuda_notice)

    for check, line in zip(checks, runtime_lines, strict=True):
        if not check.available:
            st.error(line)
        else:
            st.success(line)

    st.markdown("#### Tình trạng tài nguyên và cấu hình")
    st.dataframe(
        [{"Hạng mục": row["check"], "Đường dẫn": row["path"],
          "Trạng thái": {"OK": "Đạt", "missing": "Thiếu", "not set": "Chưa đặt"}[row["status"]]}
         for row in _doctor_asset_rows(settings)],
        width="stretch", height=245,
    )

    summary = {
        "profile_root": str(settings.get("profile_root") or ""),
        "asset_profile": str(settings.get("asset_profile") or ""),
        "tts_provider": str(settings.get("tts_provider") or ""),
        "vieneu_core": str(settings.get("vieneu_core") or ""),
        "vieneu_mode": str(settings.get("vieneu_mode") or ""),
        "vieneu_api_base": str(settings.get("vieneu_api_base") or ""),
        "vieneu_model_name": str(settings.get("vieneu_model_name") or ""),
        "vieneu_device": str(settings.get("vieneu_device") or ""),
        "ffmpeg_exe": str(settings.get("ffmpeg_exe") or ""),
        "ffprobe_exe": str(settings.get("ffprobe_exe") or ""),
        "output_dir": str(settings.get("output_dir") or ""),
        "audio_format": str(settings.get("audio_format") or ""),
    }
    render_runtime_diagnostics_block(summary, label="Cài đặt âm thanh hiện tại", expanded=False)
    render_runtime_diagnostics_block(diagnostics, label="Dữ liệu chẩn đoán gốc", expanded=False, serializer=lambda info: info.as_dict())
