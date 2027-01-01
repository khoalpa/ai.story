from __future__ import annotations

import tempfile
from dataclasses import asdict
from pathlib import Path

import streamlit as st

from audio.gui.user_messages import (
    UserMessage,
    render_user_message,
    show_empty_result,
    show_missing_input,
)
from audio.render_batch_manifest import BatchManifestError, load_batch_manifest
from audio.render_batch_runner import RenderBatchRunner
from audio.render_job_repository import JobRepository

from .helpers import make_request, save_uploaded_text


def _guess_manifest_suffix(text: str) -> str:
    stripped = (text or "").lstrip()
    if (
        stripped.startswith("defaults:")
        or stripped.startswith("jobs:")
        or "\n-" in stripped
        or stripped.startswith("-")
    ):
        return ".yaml"
    return ".json"


def _build_temp_manifest(text: str) -> tuple[tempfile.TemporaryDirectory[str], Path]:
    tmp = tempfile.TemporaryDirectory(prefix="render_audio_manifest_")
    path = Path(tmp.name) / f"manifest{_guess_manifest_suffix(text)}"
    path.write_text(text, encoding="utf-8")
    return tmp, path


def _build_current_settings_template(settings: dict):
    output_dir = Path(str(settings.get("output_dir") or "__batch_out__"))
    return make_request(input_path=Path("__batch__.txt"), output_dir=output_dir, settings=settings)


def render_batch_tab(settings: dict, repository: JobRepository) -> None:
    batch_tab1, batch_tab2 = st.tabs(["Chạy danh sách", "Lịch sử thử lại"])

    with batch_tab1:
        uploaded_manifest = st.file_uploader(
            "Tải lên danh sách tác vụ (.json/.yml/.yaml)",
            type=["json", "yml", "yaml"],
            key="batch_manifest_upload",
        )

        uploaded_text = ""
        if uploaded_manifest is not None:
            uploaded_text = save_uploaded_text(uploaded_manifest)

        current_text = st.session_state.get("batch_manifest_text", "")
        if uploaded_text and uploaded_text != current_text:
            st.session_state["batch_manifest_text"] = uploaded_text
            current_text = uploaded_text

        manifest_text = st.text_area(
            "Danh sách tác vụ",
            value=current_text,
            height=260,
            key="batch_manifest_editor",
            help="Dán danh sách tác vụ JSON hoặc YAML vào đây hoặc tải tệp lên.",
        )

        if manifest_text != st.session_state.get("batch_manifest_text", ""):
            st.session_state["batch_manifest_text"] = manifest_text

        continue_on_error = st.checkbox(
            "Tiếp tục khi một tác vụ gặp lỗi",
            value=True,
            key="batch_continue_on_error",
            help="Tiếp tục xử lý các tác vụ sau nếu một tác vụ gặp lỗi.",
        )
        use_current_settings_template = st.checkbox(
            "Dùng cài đặt ở thanh bên làm mặc định",
            value=True,
            key="batch_use_current_settings_template",
            help="Áp dụng dịch vụ, giọng đọc, nhạc nền, định dạng và tùy chọn hiện tại nếu danh sách không ghi đè.",
        )

        col1, col2 = st.columns(2)

        with col1:
            analyze_clicked = st.button("Kiểm tra danh sách", width="stretch")

        with col2:
            run_clicked = st.button("Chạy hàng loạt", type="primary", width="stretch")

        if analyze_clicked:
            text = (st.session_state.get("batch_manifest_text") or "").strip()
            if not text:
                show_missing_input(
                    "batch manifest",
                    hint="Paste JSON/YAML content or upload a manifest file before analyzing.",
                    actions=["Check the Batch manifest area above.", "Try Analyze manifest again after content is available."],
                )
            else:
                tmp_dir = None
                try:
                    tmp_dir, path = _build_temp_manifest(text)
                    manifest = load_batch_manifest(path)
                    st.success("Danh sách tác vụ hợp lệ.")
                    st.json(asdict(manifest))
                    if use_current_settings_template:
                        template = _build_current_settings_template(settings)
                        st.caption("Các tác vụ sẽ dùng cài đặt hiện tại ở thanh bên.")
                        st.json(template.to_payload(serialize_paths=True))
                except BatchManifestError as exc:
                    render_user_message(
                        UserMessage(
                            level="error",
                            title="Danh sách tác vụ không hợp lệ",
                            body="Không đọc được danh sách tác vụ. Mở phần chi tiết để kiểm tra cú pháp và cấu trúc.",
                            technical_details=str(exc),
                        ),
                        show_details=True,
                    )
                except Exception as exc:
                    render_user_message(
                        UserMessage(
                            level="error",
                            title="Không phân tích được danh sách tác vụ",
                            body="Đã xảy ra lỗi khi đọc danh sách tác vụ.",
                            technical_details=str(exc),
                        ),
                        show_details=True,
                    )
                finally:
                    if tmp_dir is not None:
                        tmp_dir.cleanup()

        if run_clicked:
            text = (st.session_state.get("batch_manifest_text") or "").strip()
            if not text:
                show_missing_input(
                    "batch manifest",
                    hint="Prepare a valid manifest before running the batch job.",
                    actions=["Analyze the manifest first to inspect it again.", "Run the batch again after the manifest is valid."],
                )
            else:
                tmp_dir = None
                try:
                    tmp_dir, path = _build_temp_manifest(text)
                    runner = RenderBatchRunner(repository=repository)
                    template = _build_current_settings_template(settings) if use_current_settings_template else None
                    result = runner.run_manifest(
                        path,
                        ffmpeg_exe=str(settings.get("ffmpeg_exe") or ""),
                        ffprobe_exe=str(settings.get("ffprobe_exe") or ""),
                        template=template,
                        continue_on_error=bool(continue_on_error),
                    )
                    st.success(
                        f"Processed batch: total={result.total}, "
                        f"success={result.succeeded}, failed={result.failed}"
                    )
                except BatchManifestError as exc:
                    render_user_message(
                        UserMessage(
                            level="error",
                            title="Danh sách tác vụ không hợp lệ",
                            body="Không đọc được danh sách tác vụ. Mở phần chi tiết để kiểm tra cú pháp và cấu trúc.",
                            technical_details=str(exc),
                        ),
                        show_details=True,
                    )
                except Exception as exc:
                    render_user_message(
                        UserMessage(
                            level="error",
                            title="Chạy hàng loạt thất bại",
                            body="Không hoàn tất được các tác vụ đã yêu cầu.",
                            technical_details=str(exc),
                        ),
                        show_details=True,
                    )
                finally:
                    if tmp_dir is not None:
                        tmp_dir.cleanup()

    with batch_tab2:
        st.caption("Lịch sử thử lại")
        try:
            history = repository.list_jobs(limit=50)
        except Exception as exc:
            render_user_message(
                UserMessage(
                    level="error",
                    title="Không tải được lịch sử tác vụ",
                    body="Không đọc được lịch sử thử lại trong kho tác vụ hiện tại.",
                    technical_details=str(exc),
                ),
                show_details=True,
            )
            history = []

        if not history:
            show_empty_result(
                "lịch sử thử lại theo lô",
                actions=["Chạy ít nhất một lô tác vụ để tạo lịch sử.", "Quay lại đây khi có tác vụ mới."],
            )
        else:
            for job in history:
                with st.expander(f"{getattr(job, 'job_id', 'unknown')}"):
                    try:
                        st.json(asdict(job))
                    except Exception:
                        st.write(job)
