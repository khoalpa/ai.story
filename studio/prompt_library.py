"""Read supported prompt contracts and their reference packages."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from studio.prompt_contract import (
    PROJECT_ROOT,
    discover_canonical_prompts,
    load_prompt_contract,
)
from studio.reference_samples import (
    REFERENCE_PACKAGE_DIRECTORY,
    REFERENCE_PACKAGE_NAMES,
    ReferenceDataset,
    delete_reference_sidecar,
    get_reference_dataset,
    load_dataset_package,
    load_reference_package,
    suggest_reference_metadata,
    write_reference_sidecar,
)
from studio.summary_prompt_contract import (
    current_summary_prompt_path,
    discover_summary_prompts,
    load_summary_prompt_contract,
)
from studio.ui_components import (
    render_empty_state,
    render_summary_card,
    render_workspace_header,
)
from studio.workflow_package import inspect_directory

MAX_PROMPT_BYTES = 5 * 1024 * 1024
PAGE_SIZE = 200
SECTION_HEADING = re.compile(r"^(M\d{2})\s+[-\u2014]\s+(.+?)\s*$")


@dataclass(frozen=True)
class PromptModule:
    """A numbered section in the prompt contract."""

    name: str
    start_line: int
    end_line: int
    title: str = ""

    @property
    def line_count(self) -> int:
        return self.end_line - self.start_line + 1

    @property
    def label(self) -> str:
        return f"{self.name} {self.title}".strip()


@dataclass(frozen=True)
class PromptDocument:
    path: Path
    version: tuple[int, int, int]
    text: str
    lines: tuple[str, ...]
    modules: tuple[PromptModule, ...]

    @property
    def version_label(self) -> str:
        return "v" + ".".join(str(value) for value in self.version)


def discover_prompt_files(directory: Path) -> list[Path]:
    """Return supported prompt contracts in version order."""
    return discover_canonical_prompts(directory)


def _parse_modules(lines: tuple[str, ...]) -> tuple[PromptModule, ...]:
    headings: list[tuple[str, str, int]] = []
    for line_number, line in enumerate(lines, start=1):
        match = SECTION_HEADING.match(line.strip())
        # Contract headings are uppercase.
        if match and match.group(2) == match.group(2).upper():
            headings.append((match.group(1), match.group(2), line_number))
    if not headings:
        return (PromptModule("DOCUMENT", 1, len(lines), "Toàn bộ hợp đồng"),) if lines else ()
    modules: list[PromptModule] = []
    for index, (number, title, start_line) in enumerate(headings):
        end_line = headings[index + 1][2] - 1 if index + 1 < len(headings) else len(lines)
        modules.append(PromptModule(number, start_line, end_line, title))
    return tuple(modules)


def load_prompt(path: Path) -> PromptDocument:
    """Load an exact supported canonical prompt."""
    if not path.is_file():
        raise ValueError("Không tìm thấy tệp prompt được hỗ trợ.")
    if path.stat().st_size > MAX_PROMPT_BYTES:
        raise ValueError("Tệp prompt lớn hơn giới hạn 5 MB.")
    version = load_prompt_contract(path).version
    text = path.read_text(encoding="utf-8-sig")
    lines = tuple(text.splitlines())
    return PromptDocument(path, version, text, lines, _parse_modules(lines))


def discover_summary_prompt_files(directory: Path) -> list[Path]:
    """Return supported summary prompts in version order."""
    return discover_summary_prompts(directory)


def load_summary_prompt(path: Path) -> PromptDocument:
    """Load and parse a supported summary prompt."""
    contract = load_summary_prompt_contract(path)
    text = path.read_text(encoding="utf-8-sig")
    lines = tuple(text.splitlines())
    return PromptDocument(path, contract.version, text, lines, _parse_modules(lines))


def search_prompt(document: PromptDocument, query: str, *, limit: int = 200) -> list[dict[str, str | int]]:
    needle = query.casefold().strip()
    if not needle:
        return []
    results: list[dict[str, str | int]] = []
    module_index = 0
    for line_number, line in enumerate(document.lines, start=1):
        while (
            module_index + 1 < len(document.modules)
            and line_number > document.modules[module_index].end_line
        ):
            module_index += 1
        if needle in line.casefold():
            module = document.modules[module_index].label if document.modules else "DOCUMENT"
            results.append({"Dòng": line_number, "Mục": module, "Nội dung": line.strip()})
            if len(results) >= limit:
                break
    return results


def _module_text(document: PromptDocument, module: PromptModule) -> tuple[str, ...]:
    return document.lines[module.start_line - 1 : module.end_line]


def _select_prompt_page(st: Any, *, page_count: int, version: str, module: str) -> int:
    if page_count <= 1:
        return 1
    return int(
        st.select_slider(
            "Trang",
            options=list(range(1, page_count + 1)),
            value=1,
            format_func=lambda value: f"{value}/{page_count}",
            key=f"prompt_page_{version}_{module}",
        )
    )


def _first_failure(result: Mapping[str, Any]) -> str:
    for row in result.get("checks", []):
        if row.get("status") != "PASS":
            return str(row.get("detail") or row.get("check") or "Kiểm tra thất bại")
    return ""


def inspect_reference_packages(
    templates_directory: Path = REFERENCE_PACKAGE_DIRECTORY,
    dataset: ReferenceDataset | None = None,
) -> list[dict[str, str | int]]:
    """Inspect a selected dataset, retaining the legacy directory argument."""
    rows: list[dict[str, str | int]] = []
    packages = (
        tuple(dataset.packages.items())
        if dataset is not None
        else tuple((stage, name) for name, stage in zip(REFERENCE_PACKAGE_NAMES, ("STAGE1", "STAGE2", "STAGE3", "STAGE4")))
    )
    for stage, package_name in packages:
        try:
            members, result = (
                load_dataset_package(dataset, stage)
                if dataset is not None
                else load_reference_package(package_name, templates_directory)
            )
            failed = sum(row.get("status") != "PASS" for row in result.get("checks", []))
            rows.append(
                {
                    "Gói": package_name,
                    "Giai đoạn": result.get("stage") or "—",
                    "Trạng thái": result.get("status", "FAIL"),
                    "Tương thích": result.get("compatibility", "UNSUPPORTED"),
                    "Số tệp": len(members),
                    "Kiểm tra lỗi": failed,
                    "Chi tiết": "" if result.get("status") == "PASS" else _first_failure(result),
                }
            )
        except (OSError, ValueError) as exc:
            rows.append(
                {
                    "Gói": package_name,
                    "Giai đoạn": "—",
                    "Trạng thái": "FAIL",
                    "Tương thích": "UNSUPPORTED",
                    "Số tệp": 0,
                    "Kiểm tra lỗi": 1,
                    "Chi tiết": str(exc),
                }
            )
    if dataset is not None and dataset.project_directory is not None:
        result = inspect_directory(dataset.directory / dataset.project_directory)
        rows.append(
            {
                "Gói": "Project đã giải nén",
                "Giai đoạn": result.get("stage") or "—",
                "Trạng thái": result.get("status", "FAIL"),
                "Tương thích": result.get("compatibility", "UNSUPPORTED"),
                "Số tệp": len(result.get("files", [])),
                "Kiểm tra lỗi": sum(row.get("status") != "PASS" for row in result.get("checks", [])),
                "Chi tiết": "" if result.get("status") == "PASS" else _first_failure(result),
            }
        )
    return rows


def _render_document(document: PromptDocument) -> None:
    import streamlit as st

    module_key = f"prompt_module_{document.version_label}"
    page_key = f"prompt_reader_page_{document.version_label}"
    labels = [module.label for module in document.modules]
    if st.session_state.get(module_key) not in labels:
        st.session_state[module_key] = labels[0]

    navigation, reader = st.container(), st.container()
    with navigation:
        st.markdown("#### Mục lục")
        selected_label = st.selectbox(
            "Chọn mục",
            labels,
            key=module_key,
            label_visibility="collapsed",
        )
        st.caption(f"{len(document.modules)} mục · {len(document.lines):,} dòng")
        show_line_numbers = st.toggle(
            "Hiện số dòng", value=True, key=f"prompt_line_numbers_{document.version_label}"
        )

    module = next(item for item in document.modules if item.label == selected_label)
    module_lines = _module_text(document, module)
    page_count = max(1, (len(module_lines) + PAGE_SIZE - 1) // PAGE_SIZE)
    current_page = int(st.session_state.get(page_key, 1))
    current_page = max(1, min(page_count, current_page))
    st.session_state[page_key] = current_page

    with reader:
        query = st.text_input(
            f"Tìm trong bộ câu lệnh {document.version_label}",
            key="prompt_library_search",
            placeholder="Nhập quy tắc, điều kiện kiểm tra hoặc từ khóa…",
        )
        if query.strip():
            results = search_prompt(document, query)
            st.caption(
                f"{len(results)} kết quả đầu tiên"
                + (" (giới hạn 200)" if len(results) == 200 else "")
            )
            if not results:
                render_empty_state(
                    "Không tìm thấy kết quả",
                    "Thử một từ khóa ngắn hơn hoặc kiểm tra lại cách viết.",
                    icon="⌕",
                )
                return

            def open_search_result(result_module: str, line_number: int) -> None:
                target = next(item for item in document.modules if item.label == result_module)
                st.session_state[module_key] = result_module
                st.session_state[page_key] = max(
                    1, (line_number - target.start_line) // PAGE_SIZE + 1
                )
                st.session_state["prompt_library_search"] = ""

            for index, result in enumerate(results[:30]):
                result_module = str(result["Mục"])
                line_number = int(result["Dòng"])
                with st.container(border=True):
                    meta, action = st.columns([5, 1])
                    meta.caption(f"{result_module} · dòng {line_number:,}")
                    meta.write(str(result["Nội dung"]) or "—")
                    action.button(
                        "Đi đến",
                        key=f"prompt_search_go_{index}_{line_number}",
                        width="stretch",
                        on_click=open_search_result,
                        args=(result_module, line_number),
                    )
            if len(results) > 30:
                st.caption(f"Còn {len(results) - 30} kết quả; hãy thu hẹp từ khóa để xem chính xác hơn.")
            return

        st.markdown(f"#### {module.label}")
        start = (current_page - 1) * PAGE_SIZE
        visible = module_lines[start : start + PAGE_SIZE]
        first_line = module.start_line + start
        last_line = first_line + len(visible) - 1
        st.caption(f"Dòng {first_line:,}–{last_line:,} · mục có {module.line_count:,} dòng")
        if show_line_numbers:
            visible_text = "\n".join(
                f"{line_number:>5}  {line}"
                for line_number, line in enumerate(visible, start=first_line)
            )
        else:
            visible_text = "\n".join(visible)
        st.code(visible_text, language=None, line_numbers=False)

        if page_count > 1:
            previous, page_status, following = st.columns([1, 2, 1])
            if previous.button(
                "← Trang trước",
                disabled=current_page <= 1,
                key=f"prompt_previous_{document.version_label}_{module.name}",
                width="stretch",
            ):
                st.session_state[page_key] = current_page - 1
                st.rerun()
            page_status.markdown(
                f"<div style='text-align:center;padding:.55rem'>Trang {current_page}/{page_count}</div>",
                unsafe_allow_html=True,
            )
            if following.button(
                "Trang sau →",
                disabled=current_page >= page_count,
                key=f"prompt_next_{document.version_label}_{module.name}",
                width="stretch",
            ):
                st.session_state[page_key] = current_page + 1
                st.rerun()


def _render_structure(document: PromptDocument) -> None:
    import streamlit as st

    contract = load_prompt_contract(document.path)
    columns = st.columns(4)
    with columns[0]:
        render_summary_card("Phiên bản prompt", document.version_label, detail="Hợp đồng sáng tác")
    with columns[1]:
        render_summary_card("Schema dữ liệu", contract.story_schema_version or "—", detail="Cấu trúc package")
    with columns[2]:
        render_summary_card("Số mục", len(document.modules), detail="Mục được đánh số")
    with columns[3]:
        render_summary_card("Tổng số dòng", f"{len(document.lines):,}", detail="Tài liệu UTF-8")
    cip = " · Character Image Pack 1.0" if contract.supports_character_image_pack else ""
    st.info(
        "Phiên bản prompt mô tả quy trình sáng tác; phiên bản schema mô tả cấu trúc dữ liệu. "
        f"Hai phiên bản này không nhất thiết giống nhau{cip}."
    )
    st.markdown("#### Cấu trúc tài liệu")
    st.dataframe(
        [
            {
                "Mục": module.name,
                "Tiêu đề": module.title,
                "Dòng bắt đầu": module.start_line,
                "Dòng kết thúc": module.end_line,
                "Số dòng": module.line_count,
            }
            for module in document.modules
        ],
        hide_index=True,
        width="stretch",
    )


def _render_summary_structure(document: PromptDocument) -> None:
    import streamlit as st

    contract = load_summary_prompt_contract(document.path)
    columns = st.columns(4)
    with columns[0]:
        render_summary_card("Phiên bản prompt", document.version_label, detail="Summary contract")
    with columns[1]:
        render_summary_card("Schema Summary", contract.summary_schema_version, detail="Canonical summary.json")
    with columns[2]:
        render_summary_card("Projection Story", contract.story_projection_schema_version, detail="Audio/Video adapter")
    with columns[3]:
        render_summary_card("Image mode", contract.default_image_mode, detail="Mặc định hình ảnh")
    st.info(
        "Summary dùng artifact summary_* riêng; story.json, story.txt và visual_plan.json "
        "chỉ được tạo qua projection đã validate."
    )
    st.dataframe(
        [
            {
                "Mục": module.name,
                "Tiêu đề": module.title,
                "Dòng bắt đầu": module.start_line,
                "Dòng kết thúc": module.end_line,
                "Số dòng": module.line_count,
            }
            for module in document.modules
        ],
        hide_index=True,
        width="stretch",
    )


def _render_reference_packages(dataset: ReferenceDataset) -> None:
    import streamlit as st

    st.caption(f"Đang kiểm tra bộ `{dataset.set_id}` dành cho prompt {dataset.prompt_version}.")
    rows = inspect_reference_packages(dataset=dataset)
    passed = sum(row["Trạng thái"] == "PASS" for row in rows)
    compatible = sum(row["Tương thích"] == "NATIVE_CURRENT" for row in rows)
    summary = st.columns(3)
    summary[0].metric("Gói hợp lệ", f"{passed}/{len(rows)}")
    summary[1].metric("Đúng phiên bản", f"{compatible}/{len(rows)}")
    summary[2].metric("Lỗi phát hiện", sum(int(row["Kiểm tra lỗi"]) for row in rows))
    all_valid = bool(rows) and all(
        row["Trạng thái"] == "PASS" and row["Tương thích"] == "NATIVE_CURRENT"
        for row in rows
    )
    if all_valid:
        st.success(f"✓ Bộ dữ liệu tham chiếu đạt kiểm tra prompt {dataset.prompt_version}.")
    else:
        st.error("× Có package thiếu, hỏng hoặc không đúng hợp đồng của bộ mẫu.")
    for row in rows:
        valid = row["Trạng thái"] == "PASS"
        title = f"{'✓' if valid else '×'} {row['Giai đoạn']} · {row['Gói']}"
        with st.expander(title, expanded=not valid):
            left, middle, right = st.columns(3)
            left.metric("Trạng thái", "Hợp lệ" if valid else "Không đạt")
            middle.metric(
                "Tương thích",
                "Đúng phiên bản" if row["Tương thích"] == "NATIVE_CURRENT" else "Không được hỗ trợ",
            )
            right.metric("Số tệp", row["Số tệp"])
            if row["Chi tiết"]:
                st.error(str(row["Chi tiết"]))
            st.caption("Chi tiết kiểm tra")
            st.json(row, expanded=False)


def _render_reference_story(
    output_directory: Path | None = None, dataset: ReferenceDataset | None = None,
) -> None:
    import streamlit as st

    if output_directory is None:
        try:
            selected = dataset
            if selected is None:
                try:
                    selected = get_reference_dataset()
                except ValueError as exc:
                    if "registry không cấu hình default_set" not in str(exc):
                        raise
                    st.info("Chọn một bộ tham chiếu để xem truyện mẫu.")
                    return
            if selected is not None and selected.project_directory is not None:
                result = inspect_directory(selected.directory / selected.project_directory)
            elif selected is not None:
                _members, result = load_dataset_package(selected, max(selected.packages))
        except (OSError, ValueError) as exc:
            st.error(str(exc))
            return
        if selected is not None:
            st.caption(f"Truyện tham khảo được đọc từ bộ `{selected.set_id}`.")
    else:
        result = inspect_directory(output_directory)
    columns = st.columns(4)
    columns[0].metric("Giai đoạn", result.get("stage") or "—")
    columns[1].metric("Trạng thái", result.get("status") or "FAIL")
    columns[2].metric("Tệp payload", len(result.get("files", [])))
    columns[3].metric("Khả năng xuất bản", result.get("publish_status") or "FAIL")
    if result.get("compatibility") != "NATIVE_CURRENT":
        st.error("× Thư mục không đúng phiên bản prompt hiện tại; chỉ có thể xem ở chế độ tương thích.")
    elif result.get("status") == "PASS":
        st.success("✓ Gói truyện mẫu khớp hợp đồng prompt và manifest.")
    elif result.get("integrity_status") == "PASS":
        st.warning("Gói truyện mẫu đạt kiểm tra toàn vẹn. Kết quả kiểm định sản xuất chưa được xác minh.")
    else:
        st.error(_first_failure(result) or "Gói truyện mẫu không đạt kiểm tra.")
    st.dataframe(result.get("checks", []), hide_index=True, width="stretch")
    with st.expander("Manifest mẫu"):
        st.json(result.get("manifest", {}), expanded=False)


def _render_reference_metadata_controls(dataset: ReferenceDataset) -> None:
    import streamlit as st

    if dataset.project_directory is None:
        return
    sidecar = dataset.directory / "reference-set.json"
    exists = sidecar.is_file()
    try:
        metadata = suggest_reference_metadata(dataset.directory)
    except (OSError, ValueError) as exc:
        st.warning(f"Không thể chuẩn bị metadata bộ mẫu: {exc}")
        return

    label = "Chỉnh sửa metadata bộ mẫu" if exists else "Tạo metadata bộ mẫu"
    with st.expander(label, expanded=False):
        if not exists:
            st.info(
                "Project đang dùng metadata tạm từ manifest.json. File reference-set.json "
                "sẽ nằm ngoài manifest và các ZIP canonical."
            )
        form_key = f"reference_metadata_{dataset.directory.resolve()}"
        with st.form(form_key):
            set_id = st.text_input("Mã bộ", value=str(metadata.get("set_id") or dataset.set_id))
            title = st.text_input("Tiêu đề", value=str(metadata.get("title") or dataset.title))
            prompt_version = st.text_input(
                "Phiên bản prompt", value=str(metadata.get("prompt_version") or dataset.prompt_version)
            )
            raw_tags = metadata.get("tags") or []
            tags = st.text_input("Thẻ", value=", ".join(str(tag) for tag in raw_tags))
            submitted = st.form_submit_button(
                "Lưu reference-set.json", type="primary", width="stretch"
            )
        if submitted:
            candidate = dict(metadata)
            candidate.update(
                {
                    "schema_version": 1,
                    "set_id": set_id,
                    "title": title,
                    "prompt_version": prompt_version,
                    "tags": [tag.strip() for tag in tags.split(",") if tag.strip()],
                }
            )
            try:
                write_reference_sidecar(dataset.directory, candidate, overwrite=exists)
            except (OSError, ValueError) as exc:
                st.error(f"Không thể lưu metadata: {exc}")
            else:
                st.success("Đã lưu reference-set.json; file không được thêm vào manifest hoặc ZIP.")
                st.rerun()

        if exists:
            confirm = st.checkbox(
                "Tôi xác nhận chỉ xóa metadata, không xóa project",
                key=f"confirm_delete_reference_metadata_{dataset.set_id}",
            )
            if st.button(
                "Xóa metadata",
                key=f"delete_reference_metadata_{dataset.set_id}",
                disabled=not confirm,
                width="stretch",
            ):
                try:
                    delete_reference_sidecar(dataset.directory)
                except (OSError, ValueError) as exc:
                    st.error(f"Không thể xóa metadata: {exc}")
                else:
                    st.success("Đã xóa reference-set.json; project và các ZIP được giữ nguyên.")
                    st.rerun()


def render_prompt_library_workspace(*, embedded: bool = False) -> None:
    import streamlit as st

    if not embedded:
        st.set_page_config(page_title="Thông tin prompt", page_icon=":material/code_blocks:", layout="wide")
    prompt_family = st.radio(
        "Loại câu lệnh",
        ("Story", "Summary"),
        horizontal=True,
        key="prompt_library_family",
        format_func={"Story": "Truyện", "Summary": "Tóm tắt"}.__getitem__,
    )
    from studio.overview_package import render_package_overview
    from studio.prompt_contract import canonical_prompt_path
    from studio.unified_package import schema_registry

    sources = {}
    for column, family in zip(st.columns(2), ("Story", "Summary")):
        try:
            source = canonical_prompt_path() if family == "Story" else current_summary_prompt_path()
            contract = load_prompt_contract(source) if family == "Story" else load_summary_prompt_contract(source)
        except (OSError, ValueError, KeyError) as exc:
            column.error(f"Không nạp được hợp đồng {family}: {exc}")
            continue
        sources[family] = (source, contract.sha256)
        version = ".".join(map(str, contract.version))
        family_label = "Truyện" if family == "Story" else "Tóm tắt"
        column.markdown(f"**{family_label} · v{version}**  \n`{source.name}`")

    if prompt_family not in sources:
        return
    path, digest = sources[prompt_family]
    try:
        document = load_summary_prompt(path) if prompt_family == "Summary" else load_prompt(path)
        schemas = schema_registry(path.read_bytes())
        package_fields = schemas["package.json"]["properties"]
    except (OSError, ValueError, KeyError) as exc:
        st.error(f"Không nạp được hợp đồng {prompt_family}: {exc}")
        return

    render_workspace_header(
        "Câu lệnh biên tập truyện" if prompt_family == "Story" else "Câu lệnh tóm tắt",
        "Tra cứu quy tắc và cấu trúc của gói.",
        eyebrow="Thư viện câu lệnh",
        status=f"Đang dùng · {document.version_label}",
        status_tone="success",
    )
    for column, (label, key) in zip(st.columns(3), (
        ("Phiên bản dữ liệu", "prompt_version"),
        ("Cấu trúc", "schema_version"),
        ("Quy ước", "contract_version"),
    )):
        column.metric(label, package_fields[key]["const"])
    with st.expander("Tệp nguồn"):
        st.code(str(path), language=None)
        st.caption(f"SHA-256 · {digest}")
        st.download_button(
            "Tải prompt", path.read_bytes(), file_name=path.name, mime="text/plain",
            key=f"prompt_download_{prompt_family}",
        )

    reader, structure, reference = st.tabs(
        ["Tra cứu", "Hợp đồng gói", "Gói tham chiếu"]
    )
    with reader:
        _render_document(document)
    with structure:
        st.table([
            {"Stage": 1, "Phạm vi": "Nội dung, lời kể và kế hoạch cảnh"},
            {"Stage": 2, "Phạm vi": "Sản xuất ảnh ngang"},
            {"Stage": 3, "Phạm vi": "Sản xuất ảnh dọc và đối chiếu hai hướng ảnh"},
        ])
        content_schema = f"content_{prompt_family.upper()}.json"
        artifacts = [name for name in schemas if not name.startswith("content_") or name == content_schema]
        artifact = st.selectbox(
            "Schema theo tệp", artifacts,
            format_func=lambda name: "content.json" if name == content_schema else name,
            key=f"prompt_schema_{prompt_family}",
        )
        required = schemas[artifact].get("required", [])
        if required:
            st.caption("Trường bắt buộc · " + ", ".join(required))
        st.json(schemas[artifact], expanded=False)
    with reference:
        sample_root = PROJECT_ROOT / "samples"
        if prompt_family == "Story":
            samples = sorted(
                path for path in sample_root.glob("[[]ST01-0101] *")
                if (path / "package.json").is_file()
            )
        else:
            samples = []
            for candidate in sorted(sample_root.rglob("package.json")):
                try:
                    package = json.loads(candidate.read_bytes())
                except (OSError, ValueError):
                    continue
                if isinstance(package, dict) and package.get("package_type") == "SUMMARY":
                    samples.append(candidate.parent)
        if samples:
            selected = st.selectbox(
                "Gói tham chiếu", samples,
                format_func=lambda folder: folder.relative_to(sample_root).as_posix(),
                key=f"prompt_reference_{prompt_family}",
            )
            render_package_overview(st, selected)
        else:
            st.info(f"Chưa tìm thấy gói {prompt_family} tham chiếu.")


__all__ = [
    "PromptDocument",
    "PromptModule",
    "REFERENCE_PACKAGE_NAMES",
    "_select_prompt_page",
    "discover_summary_prompt_files",
    "discover_prompt_files",
    "inspect_reference_packages",
    "load_prompt",
    "load_summary_prompt",
    "render_prompt_library_workspace",
    "search_prompt",
]
