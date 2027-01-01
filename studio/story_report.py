"""Friendly Streamlit viewer for canonical story.json files."""
from __future__ import annotations

import json
from collections import Counter
from html import escape
from pathlib import Path
from typing import Any, BinaryIO, Mapping

from studio.package_quality_report import _items, _object, _read_report, _short_digest
from studio.project_assets import file_facts, project_asset_path
from studio.report_semantics import display_score
from studio.story_images import (
    ASPECTS,
    apply_visual_plan_zone_aliases,
    discover_story_images,
    image_assets_for_context,
    render_image_thumbnail,
)
from studio.story_repetition import render_repetition_report

ZONE_ORDER = (
    "GREETING",
    "OPENING",
    "INTRODUCTION",
    "DEVELOPMENT",
    "CLIMAX",
    "FALLING",
    "ENDING",
    "FAREWELL",
)

ZONE_LABELS = {
    "GREETING": "Lời chào",
    "OPENING": "Mở đầu",
    "INTRODUCTION": "Giới thiệu",
    "DEVELOPMENT": "Phát triển",
    "CLIMAX": "Cao trào",
    "FALLING": "Hạ nhiệt",
    "ENDING": "Kết thúc",
    "FAREWELL": "Tạm biệt",
}

VOICE_LABELS = {
    "NARRATOR": "Người kể",
    "FEMALE": "Giọng nữ",
    "MALE": "Giọng nam",
}


def _validate_story(report: Mapping[str, Any]) -> None:
    required = {"meta", "characters", "outline", "script"}
    missing = sorted(required.difference(report))
    if missing:
        raise ValueError("Tệp không đúng định dạng story.json; thiếu: " + ", ".join(missing))
    for field in ("characters", "outline", "script"):
        if not isinstance(report.get(field), list):
            raise ValueError(f"Trường {field} phải là một danh sách theo schema v4.1.6.")


def _script_items(report: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return _items(report.get("script"))


def _outline_items(report: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """Return outline scenes from the v4.1.6 story schema."""
    return _items(report.get("outline"))


def _character_reference(images_root: Path, character_id: str) -> tuple[Path | None, str, str]:
    """Resolve a v4.1.6 character reference through visual_plan.json."""
    try:
        plan = json.loads((images_root / "visual_plan.json").read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None, "UNKNOWN", ""
    rows = plan.get("characters") if isinstance(plan, dict) else None
    if not isinstance(rows, list):
        return None, "UNKNOWN", ""
    entry = next(
        (row for row in rows if isinstance(row, dict) and row.get("character_id") == character_id),
        None,
    )
    if entry is None:
        return None, "MISSING", ""
    status = str(entry.get("reference_status") or "UNKNOWN")
    relative = entry.get("reference_path")
    if status != "READY" or not isinstance(relative, str) or not relative:
        unlinked_relative = f"characters/{character_id}.png"
        unlinked_path = project_asset_path(images_root, unlinked_relative)
        if unlinked_path is not None and unlinked_path.is_file():
            return None, "UNLINKED_FILE", unlinked_relative
        return None, status, ""
    return project_asset_path(images_root, relative), status, relative


def _zones_in_story(script: list[Mapping[str, Any]]) -> list[str]:
    present = {str(item.get("zone") or "UNKNOWN") for item in script}
    ordered = [zone for zone in ZONE_ORDER if zone in present]
    return ordered + sorted(present.difference(ordered))


def _select_reader_page(st: Any, *, page_count: int, zone: str) -> int:
    """Render pagination only when the reader has multiple pages."""
    if page_count <= 1:
        return 1
    return int(st.select_slider(
        "Trang",
        options=list(range(1, page_count + 1)),
        value=1,
        format_func=lambda value: f"{value}/{page_count}",
        key=f"story_reader_page_{zone}",
    ))


def _render_header(report: Mapping[str, Any]) -> None:
    import streamlit as st

    meta = _object(report.get("meta"))
    title = escape(str(meta.get("title") or "Truyện chưa đặt tên"))
    series = escape(str(meta.get("series") or "—"))
    episode = escape(str(meta.get("episode") or "—"))
    author = escape(str(meta.get("author") or "—"))
    genre = escape(str(meta.get("genre") or "Chưa phân loại").replace("_", " ").title())
    channel = escape(str(meta.get("channel") or "—"))
    duration = meta.get("estimated_minutes")
    duration_text = f"{float(duration):.1f} phút" if isinstance(duration, (int, float)) else "Chưa ước tính"
    st.markdown(
        f"""
        <div class="story-heading">
          <div><div class="story-eyebrow">Nội dung / {series} / Tập {episode}</div><h2>{title}</h2>
          <div class="story-muted">{genre} · {author} · {channel}</div></div>
          <div class="story-duration">{duration_text}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _render_context_gallery(
    assets: tuple[dict[str, Any], ...], *, caption: str, key_prefix: str,
) -> None:
    """Render planned SCENE slots in story order, including missing slots."""
    import streamlit as st

    columns = st.columns(min(3, max(1, len(assets))))
    for ordinal, (column, asset) in enumerate(zip(columns * ((len(assets) + 2) // 3), assets), start=1):
        with column:
            span = ""
            if asset["start"] is not None:
                span = f" · Mục {asset['start'] + 1}–{asset['end'] + 1}"
            label = f"Cảnh {ordinal}{span}" if asset["scene"] else caption
            if asset["path"] is None:
                st.warning(f"Thiếu ảnh · {asset['basename']} · {label}")
            else:
                render_image_thumbnail(
                    asset["path"], caption=f"{caption} · {label}",
                    key=f"{key_prefix}_{ordinal}", frame_ratio=(16, 9),
                )


def _render_reader(
    report: Mapping[str, Any], *, image_catalog: Mapping[str, Mapping[str, Path]] | None = None,
    image_aspect: str = "landscape", images_root: Path | None = None,
    reading_mode: str = "Đọc",
) -> None:
    import streamlit as st

    script = _script_items(report)
    if not script:
        st.info("Truyện chưa có nội dung kịch bản.")
        return
    zones = _zones_in_story(script)
    zone_counts = Counter(str(item.get("zone") or "UNKNOWN") for item in script)
    focus_mode = reading_mode == "Tập trung"
    mode_class = {"Đọc": "read", "Kiểm tra": "inspect", "Tập trung": "focus"}.get(reading_mode, "read")
    navigation, content = (None, st.container()) if focus_mode else st.columns([1, 3], gap="large")
    if navigation is not None:
        with navigation:
            st.markdown('<div class="story-toc-title">Mục lục</div>', unsafe_allow_html=True)
            zone = st.radio(
                "Vùng truyện",
                zones,
                index=0,
                format_func=lambda value: (
                    f"{ZONE_LABELS.get(value, value.replace('_', ' ').title())} · {zone_counts[value]}"
                ),
                key="story_reader_zone",
                label_visibility="collapsed",
            )
            st.caption(f"{len(script):,} mục kịch bản · {len(zones)} vùng truyện")
    else:
        zone = st.selectbox(
            "Vùng truyện",
            zones,
            format_func=lambda value: ZONE_LABELS.get(value, value.replace("_", " ").title()),
            key="story_reader_zone_focus",
        )
    indexed = [(index, item) for index, item in enumerate(script) if item.get("zone") == zone]
    page_size = 25
    page_count = max(1, (len(indexed) + page_size - 1) // page_size)
    page = _select_reader_page(st, page_count=page_count, zone=zone)
    start = (page - 1) * page_size
    visible = indexed[start:start + page_size]
    with content:
        st.caption(
            f"{ZONE_LABELS.get(zone, zone)} · {len(indexed)} mục · "
            f"đang hiển thị {start + 1}–{min(start + page_size, len(indexed))}"
        )
        if image_catalog is not None and not focus_mode:
            assets = image_assets_for_context(image_catalog, images_root, aspect=image_aspect, zone=zone, item_indexes=[index for index, _item in visible])
            _left_space, image_column, _right_space = st.columns([1, 2, 1])
            with image_column:
                _render_context_gallery(assets, caption=f"{ZONE_LABELS.get(zone, zone)} · {image_aspect.title()}", key_prefix=f"story_reader_{image_aspect}_{zone}")

        previous_scene = object()
        for index, item in visible:
            scene_id = item.get("scene_id") or "Không xác định"
            if scene_id != previous_scene:
                st.markdown(
                    f'<div class="story-scene-heading"><span>Cảnh · {escape(str(scene_id))}</span>'
                    f'<span>{escape(ZONE_LABELS.get(zone, zone))}</span></div>',
                    unsafe_allow_html=True,
                )
                previous_scene = scene_id
            speaker = str(item.get("speaker") or "narrator")
            text = escape(str(item.get("text") or ""))
            ambience = escape(str(item.get("ambience") or "không ambience").replace("_", " "))
            voice_label = "Người kể" if speaker == "narrator" else speaker
            line_class = "story-dialogue" if speaker != "narrator" else "story-narration"
            cue = ""
            if reading_mode == "Kiểm tra":
                cue = (
                    f'<div class="story-cue">{ambience} · {escape(str(item.get("emotion") or "—"))}'
                    f' · tốc độ {escape(str(item.get("speed") or "—"))} · {escape(str(scene_id))}</div>'
                )
            st.markdown(
                f"""
                <div class="story-line {line_class} story-line--{mode_class}">
                  <div class="story-line-meta"><span>{index + 1}</span><strong>{escape(voice_label)}</strong></div>
                  <div><div class="story-text">{text}</div>{cue}</div>
                </div>
                """,
                unsafe_allow_html=True,
            )


def _render_outline(
    report: Mapping[str, Any], *, image_catalog: Mapping[str, Mapping[str, Path]] | None = None,
    image_aspect: str = "landscape", images_root: Path | None = None,
) -> None:
    import streamlit as st

    outline = _outline_items(report)
    if not outline:
        st.info("Truyện chưa có dàn ý.")
        return
    script = _script_items(report)
    for position, scene in enumerate(outline, start=1):
        scene_id = str(scene.get("scene_id") or f"Cảnh {position}")
        indexes = [index for index, item in enumerate(script) if item.get("scene_id") == scene_id]
        zones = [str(script[index].get("zone")) for index in indexes]
        zone = next((value for value in zones if value in ZONE_ORDER), "UNKNOWN")
        label = f"Cảnh {position} · {scene_id}"
        with st.expander(f"{label} · {str(scene.get('summary') or '—')}", expanded=position == 1):
            text_col, image_col = st.columns([2, 1]) if image_catalog is not None else (st.container(), st.container())
            with text_col:
                st.markdown("**Tóm tắt**")
                st.write(str(scene.get("summary") or "—"))
                st.caption(f"Thay đổi: {scene.get('change') or '—'}")
                if scene.get("setup_or_payoff") is not None:
                    st.caption(f"Thiết lập / hồi đáp: {scene['setup_or_payoff']}")
                if zones:
                    st.caption("Vùng truyện: " + ", ".join(dict.fromkeys(ZONE_LABELS.get(value, value) for value in zones)))
            if image_catalog is not None:
                with image_col:
                    assets = image_assets_for_context(
                        image_catalog, images_root, aspect=image_aspect, zone=zone,
                        item_indexes=indexes,
                    )
                    _render_context_gallery(
                        assets, caption=f"{label} · {image_aspect.title()}",
                        key_prefix=f"story_outline_{image_aspect}_{scene_id}",
                    )


def _render_characters(report: Mapping[str, Any], *, images_root: Path | None = None) -> None:
    import streamlit as st

    characters = _items(report.get("characters"))
    if not characters:
        st.info("Truyện chưa có hồ sơ nhân vật.")
        return
    names = {str(item.get("character_id")): str(item.get("name") or item.get("character_id")) for item in characters}
    selected_id = st.selectbox(
        "Chọn nhân vật",
        list(names),
        format_func=lambda item_id: names[item_id],
        key="story_character",
    )
    selected = next(item for item in characters if str(item.get("character_id")) == selected_id)
    cols = st.columns([2, 1, 1])
    role = escape(str(selected.get("role") or "—"))
    cols[0].markdown(
        f"""
        <div class="story-role-metric">
          <div class="story-role-label">Vai trò</div>
          <div class="story-role-value">{role}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    age = selected.get("age")
    cols[1].metric("Tuổi", age if age is not None else "—")
    cols[2].metric("Mã nhân vật", selected_id)
    if images_root is not None:
        path, reference_status, relative = _character_reference(images_root, selected_id)
        _space, preview, _space_right = st.columns([1, 2, 1])
        with preview:
            render_image_thumbnail(path, caption=str(selected.get("name") or selected_id), key="character_reference")
        if path is not None and path.is_file():
            try:
                digest, dimensions = file_facts(path)
                st.caption(f"{relative} · {dimensions} · SHA-256 {digest[:12]}… · {reference_status}")
            except (OSError, ValueError, SyntaxError):
                st.warning("Không đọc được ảnh tham chiếu.")
        elif reference_status == "UNLINKED_FILE":
            st.warning(
                f"Có ảnh `{relative}` nhưng ảnh chưa được liên kết trong visual_plan.json. "
                "Hãy chạy sửa tính toàn vẹn của gói."
            )
        elif reference_status == "NOT_APPLICABLE":
            st.info("Visual plan dùng DESCRIPTION_ONLY nên không có ảnh tham chiếu nhân vật.")

    detail_columns = st.columns(3)
    for column, label, field in zip(
        detail_columns,
        ("Ngoại hình", "Tính cách", "Ghi chú giọng đọc"),
        ("appearance", "personality", "voice_note"),
    ):
        with column:
            st.markdown(f"**{label}**")
            st.write(str(selected.get(field) or "—"))

    st.subheader("Danh sách nhân vật")
    st.dataframe(
        [{
            "Tên": item.get("name", "—"),
            "Vai trò": item.get("role", "—"),
            "Tuổi": item.get("age", "—"),
            "Mã": item.get("character_id", "—"),
        } for item in characters],
        hide_index=True,
        width="stretch",
    )


def _counter_rows(counter: Counter[str], total: int, label: str) -> list[dict[str, Any]]:
    return [
        {label: key.replace("_", " ").title(), "Số mục": count, "Tỷ lệ": f"{count / total:.1%}"}
        for key, count in counter.most_common()
    ]


def _render_statistics(report: Mapping[str, Any]) -> None:
    import streamlit as st

    meta = _object(report.get("meta"))
    commitment = _object(meta.get("story_quality_commitment"))
    metrics = _object(commitment.get("recomputable_metrics"))
    quality = _object(commitment.get("committed_quality_metrics"))
    script = _script_items(report)
    total = len(script) or 1
    cols = st.columns(6)
    cols[0].metric("Tổng số từ", f"{int(metrics.get('total_words') or 0):,}")
    cols[1].metric("Mục kịch bản", len(script))
    cols[2].metric("Nhân vật", len(_items(report.get("characters"))))
    cols[3].metric("Hội thoại", int(metrics.get("direct_dialogue_item_count") or 0))
    cols[4].metric("Tỷ lệ hội thoại", f"{float(metrics.get('direct_dialogue_ratio') or 0):.1%}")
    cols[5].metric("Chất lượng", display_score(quality.get("final_story_quality_score")))

    voice_counts = Counter(str(item.get("voice") or "UNKNOWN") for item in script)
    environment_counts = Counter(str(item.get("environment") or "none") for item in script)
    zone_counts = Counter(str(item.get("zone") or "UNKNOWN") for item in script)
    voice_tab, environment_tab, zone_tab = st.tabs(["Giọng đọc", "Môi trường", "Vùng truyện"])
    with voice_tab:
        st.dataframe(
            [{"Giọng": VOICE_LABELS.get(key, key.title()), "Số mục": count, "Tỷ lệ": f"{count / total:.1%}"}
             for key, count in voice_counts.most_common()],
            hide_index=True,
            width="stretch",
        )
    with environment_tab:
        st.dataframe(_counter_rows(environment_counts, total, "Môi trường"), hide_index=True, width="stretch")
    with zone_tab:
        st.dataframe(
            [{"Vùng": ZONE_LABELS.get(key, key.title()), "Số mục": count, "Tỷ lệ": f"{count / total:.1%}"}
             for key, count in zone_counts.most_common()],
            hide_index=True,
            width="stretch",
        )


def _render_technical(report: Mapping[str, Any]) -> None:
    import streamlit as st

    meta = _object(report.get("meta"))
    commitment = _object(meta.get("story_quality_commitment"))
    quality = _object(commitment.get("committed_quality_metrics"))
    rows = [
        {"Thuộc tính": "Schema", "Giá trị": report.get("schema_version", "—")},
        {"Thuộc tính": "Ngôn ngữ", "Giá trị": meta.get("language", "—")},
        {"Thuộc tính": "Thể loại", "Giá trị": meta.get("genre", "—")},
        {"Thuộc tính": "Thời lượng mục tiêu", "Giá trị": f"{meta.get('length_min', '—')}–{meta.get('length_max', '—')} phút"},
        {"Thuộc tính": "Chất lượng", "Giá trị": quality.get("final_story_quality_score", "—")},
        {"Thuộc tính": "Tiến triển", "Giá trị": quality.get("progression_score", "—")},
        {"Thuộc tính": "Cuốn hút", "Giá trị": quality.get("engagement_score", "—")},
        {"Thuộc tính": "Final script digest", "Giá trị": _short_digest(commitment.get("final_script_text_digest_sha256"))},
    ]
    st.dataframe(rows, hide_index=True, width="stretch")
    with st.expander("Xem JSON gốc"):
        st.json(report, expanded=False)


def render_story_report(
    report: Mapping[str, Any], *, include_technical: bool = True,
    images_root: Path | None = None,
) -> None:
    import streamlit as st

    _validate_story(report)
    _render_header(report)
    evidence = st.session_state.get("story_evidence_range")
    if evidence:
        start, end = evidence
        script = _script_items(report)
        st.subheader("Đoạn kịch bản từ bằng chứng kiểm định")
        if 0 <= start <= end < len(script):
            st.caption(f"Chỉ số JSON {start}–{end} · mục hiển thị {start + 1}–{end + 1}")
            with st.container(height=360):
                for index in range(start, end + 1):
                    st.write(f"{index + 1}. {script[index].get('text', '')}")
        else:
            st.warning("Vị trí bằng chứng nằm ngoài kịch bản hiện tại; kiểm tra lại nguồn báo cáo.")
        if st.button("Đóng đoạn bằng chứng"):
            st.session_state.pop("story_evidence_range", None)
            st.rerun()
    image_catalog = discover_story_images(images_root) if images_root is not None else None
    if image_catalog is not None and images_root is not None:
        apply_visual_plan_zone_aliases(image_catalog, images_root)
    image_aspect = "landscape"
    if image_catalog is not None:
        available = [aspect for aspect in ASPECTS if image_catalog.get(aspect)] or list(ASPECTS)
        image_aspect = st.segmented_control(
            "Tỷ lệ hình ảnh", available, default=available[0],
            format_func=str.title, key="story_content_image_aspect",
        ) or available[0]
    labels = ["Đọc truyện", "Dàn ý", "Nhân vật", "Phân tích"]
    if include_technical:
        labels.append("Kỹ thuật")
    tabs = st.tabs(labels)
    reader, outline, characters, analysis = tabs[:4]
    with reader:
        reading_mode = st.segmented_control(
            "Chế độ hiển thị", ("Đọc", "Kiểm tra", "Tập trung"), default="Đọc",
            key="story_reading_mode",
        ) or "Đọc"
        _render_reader(
            report, image_catalog=image_catalog, image_aspect=image_aspect,
            images_root=images_root, reading_mode=reading_mode,
        )
    with outline:
        _render_outline(report, image_catalog=image_catalog, image_aspect=image_aspect, images_root=images_root)
    with characters:
        _render_characters(report, images_root=images_root)
    with analysis:
        analysis_view = st.segmented_control(
            "Phân tích", ("Lặp câu", "Thống kê"), default="Lặp câu",
            key="story_analysis_view",
        ) or "Lặp câu"
        if analysis_view == "Lặp câu":
            render_repetition_report(report, image_catalog=image_catalog, image_aspect=image_aspect, images_root=images_root)
        else:
            _render_statistics(report)
    if include_technical:
        with tabs[4]:
            _render_technical(report)


def render_story_workspace(*, embedded: bool = False) -> None:
    import streamlit as st

    if not embedded:
        st.set_page_config(page_title="Story", page_icon=":material/menu_book:", layout="wide")
    st.header("Truyện")
    st.caption("Đọc story.json theo vùng truyện và tra cứu nhanh dàn ý, nhân vật, giọng đọc, môi trường.")
    st.html(
        """<style>
        .story-heading{display:flex;justify-content:space-between;align-items:flex-start;gap:1rem;padding:1.1rem 1.2rem;border:1px solid color-mix(in srgb,currentColor 14%,transparent);border-radius:.8rem;margin:.25rem 0 1rem}
        .story-heading h2{margin:.1rem 0 .2rem;font-size:1.55rem}.story-eyebrow{font-size:.75rem;opacity:.65;text-transform:uppercase;letter-spacing:.08em}.story-muted,.story-cue{font-size:.8rem;opacity:.68}.story-duration{white-space:nowrap;padding:.45rem .7rem;border-radius:999px;font-weight:600;color:#725024;background:rgba(180,130,60,.14)}
        .story-line{display:grid;grid-template-columns:7rem 1fr;gap:.8rem;padding:.7rem .2rem;border-bottom:1px solid color-mix(in srgb,currentColor 10%,transparent)}.story-line-meta{display:flex;gap:.5rem;align-items:flex-start;font-size:.75rem;opacity:.68}.story-line-meta strong{font-weight:600}.story-text{white-space:pre-wrap}.story-dialogue .story-text{padding:.65rem .8rem;border-radius:.65rem;background:rgba(180,130,60,.12)}.story-cue{margin-top:.3rem}
        .story-role-metric{padding:.25rem 0}.story-role-label{font-size:.875rem;line-height:1.25;opacity:.72;margin-bottom:.35rem}.story-role-value{font-size:clamp(1.65rem,2.2vw,2.35rem);line-height:1.15;white-space:normal;overflow-wrap:anywhere;word-break:normal}
        @media(max-width:640px){.story-heading{flex-direction:column}.story-line{grid-template-columns:1fr;gap:.25rem}}
        </style>"""
    )
    uploaded = st.file_uploader("Chọn story.json", type=["json"], key="story_upload")
    path_text = st.text_input(
        "Hoặc nhập đường dẫn tệp trên máy",
        placeholder=r"D:\project\output\story.json",
        key="story_path",
    )
    source: Path | BinaryIO | None = uploaded if uploaded is not None else (Path(path_text.strip()) if path_text.strip() else None)
    if source is None:
        st.info("Chọn một tệp JSON hoặc nhập đường dẫn để đọc truyện.")
        return
    try:
        report = _read_report(source)
        _validate_story(report)
    except (OSError, ValueError) as exc:
        st.error(str(exc))
        return
    images_root = source.parent if isinstance(source, Path) else None
    render_story_report(report, images_root=images_root)


__all__ = ["render_story_report", "render_story_workspace"]
