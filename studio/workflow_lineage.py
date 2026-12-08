"""Shared visual lineage model for Story and Summary Studio."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from studio.studio_core import normalize_studio_status


def _time(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat().replace(
        "+00:00", "Z"
    )


def _digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _node(
    node_id: str,
    label: str,
    *,
    status: object,
    sha256: str | None = None,
    updated_at: str | None = None,
    artifact: str | None = None,
    target: str | None = None,
    issues: Iterable[object] = (),
) -> dict[str, Any]:
    return {
        "id": node_id,
        "label": label,
        "status": normalize_studio_status(status),
        "sha256": sha256,
        "updated_at": updated_at,
        "artifact": artifact,
        "target": target,
        "issues": [str(item) for item in issues if str(item).strip()],
    }


def _file_node(
    root: Path,
    node_id: str,
    label: str,
    filename: str,
    *,
    target: str,
    stale: bool = False,
) -> dict[str, Any]:
    path = root / filename
    if not path.is_file():
        return _node(
            node_id,
            label,
            status="PARTIAL",
            artifact=filename,
            target=target,
            issues=[f"Thiếu {filename}"],
        )
    raw = path.read_bytes()
    return _node(
        node_id,
        label,
        status="STALE" if stale else "PASS",
        sha256=_digest(raw),
        updated_at=_time(path),
        artifact=filename,
        target=target,
        issues=[f"{filename} đã stale"] if stale else (),
    )


def _aggregate_node(
    root: Path,
    node_id: str,
    label: str,
    paths: Sequence[str],
    *,
    target: str,
    stale: bool = False,
) -> dict[str, Any]:
    present = [(name, root / name) for name in paths if (root / name).is_file()]
    if not present:
        return _node(
            node_id,
            label,
            status="PARTIAL",
            target=target,
            issues=["Chưa có artifact"],
        )
    payload = "\n".join(
        f"{name}:{_digest(path.read_bytes())}" for name, path in present
    ).encode("utf-8")
    missing = [name for name in paths if not (root / name).is_file()]
    status = "STALE" if stale else "PARTIAL" if missing else "PASS"
    return _node(
        node_id,
        label,
        status=status,
        sha256=_digest(payload),
        updated_at=max(_time(path) for _name, path in present),
        artifact=", ".join(name for name, _path in present),
        target=target,
        issues=([f"Thiếu {name}" for name in missing] + (["Artifact đã stale"] if stale else [])),
    )


def build_story_lineage(
    root: Path, state: Mapping[str, Any]
) -> tuple[list[dict[str, Any]], list[tuple[str, str]]]:
    changed = set(state.get("story_studio_changed_domains", ()))
    source_record = state.get("story_studio_source_record")
    if isinstance(source_record, Mapping):
        raw = json.dumps(source_record, ensure_ascii=False, sort_keys=True).encode("utf-8")
        source = _node(
            "source", "Nguồn", status="PASS", sha256=_digest(raw),
            updated_at=str(state.get("story_studio_draft_updated_at") or "") or None,
            artifact="story_sources.json", target="Nội dung",
        )
    else:
        source = _file_node(
            root, "source", "Nguồn", "story_sources.json", target="Nội dung"
        )
    draft_text = str(state.get("canonical_editor") or "")
    draft = _node(
        "draft", "Draft",
        status="STALE" if draft_text and changed else "PASS" if draft_text else "PARTIAL",
        sha256=_digest(draft_text.encode("utf-8")) if draft_text else None,
        updated_at=str(state.get("story_studio_draft_updated_at") or "") or None,
        artifact="story.draft.json" if draft_text else None,
        target="Nội dung",
        issues=["Draft đã thay đổi; artifact dẫn xuất cần dựng lại"] if changed else (
            [] if draft_text else ["Chưa có draft trong session"]
        ),
    )
    story = _file_node(
        root, "story", "Story canonical", "story.json", target="Nội dung",
        stale=bool(changed),
    )
    image = _file_node(
        root, "image_plan", "Image plan", "image_prompts.json", target="Kế hoạch ảnh",
        stale=bool(changed & {"meta", "character", "outline", "script", "visual"}),
    )
    video = _file_node(
        root, "video_plan", "Video plan", "video_prompts.json", target="Kế hoạch video",
        stale=bool(changed),
    )
    media_paths = [
        path.relative_to(root).as_posix()
        for folder in ("landscape", "portrait")
        if (root / folder).is_dir()
        for path in (root / folder).glob("*.png")
    ]
    media = _aggregate_node(
        root, "media", "Media", media_paths, target="Tài nguyên", stale=bool(changed)
    )
    package = _file_node(
        root, "package", "Package", "workflow_manifest.json", target="Gói & quy trình",
        stale=bool(changed),
    )
    nodes = [source, draft, story, image, video, media, package]
    edges = [
        ("source", "draft"), ("draft", "story"),
        ("story", "image_plan"), ("story", "video_plan"),
        ("image_plan", "media"), ("video_plan", "media"), ("media", "package"),
    ]
    return nodes, edges


def build_summary_lineage(
    root: Path, state: Mapping[str, Any]
) -> tuple[list[dict[str, Any]], list[tuple[str, str]]]:
    invalidated = set(state.get("summary_invalidated_artifacts", ()))
    canonical_stale = bool(invalidated)
    summary_path = root / "summary.json"
    source_sha = None
    if summary_path.is_file():
        try:
            document = json.loads(summary_path.read_text(encoding="utf-8"))
            hashes = sorted(
                str(row.get("sha256")) for row in document.get("sources", [])
                if isinstance(row, Mapping) and row.get("sha256")
            )
            source_sha = _digest("\n".join(hashes).encode("utf-8")) if hashes else None
        except (OSError, UnicodeError, ValueError, json.JSONDecodeError):
            pass
    source = _node(
        "source", "Nguồn", status="PASS" if source_sha else "NOT_VERIFIED",
        sha256=source_sha,
        updated_at=_time(summary_path) if summary_path.is_file() else None,
        artifact="summary.json#sources", target="Nguồn",
        issues=[] if source_sha else ["Nguồn chưa có fingerprint"],
    )
    extracted = state.get("summary_extracted_sources")
    extraction = _node(
        "extraction", "Extraction",
        status="PASS" if isinstance(extracted, list) and extracted else "NOT_VERIFIED",
        sha256=_digest("\n".join(
            str(getattr(item, "sha256", "")) for item in extracted
        ).encode("utf-8")) if isinstance(extracted, list) and extracted else None,
        updated_at=str(state.get("summary_extraction_updated_at") or "") or None,
        target="Trích xuất",
        issues=[] if isinstance(extracted, list) and extracted else ["Không có extraction trong session"],
    )
    canonical = _file_node(
        root, "canonical", "Canonical", "summary.json", target="Nội dung",
        stale=False,
    )
    projection = _aggregate_node(
        root, "projection", "Projection",
        ["summary_visual_plan.json", "story.json", "visual_plan.json", "video_prompts.json"],
        target="Lời đọc & cảnh", stale=canonical_stale,
    )
    media_paths = [
        path.relative_to(root).as_posix()
        for folder in ("landscape", "portrait")
        if (root / folder).is_dir()
        for path in (root / folder).glob("*.png")
    ]
    media = _aggregate_node(
        root, "media", "Media", media_paths, target="Xuất bản", stale=canonical_stale
    )
    package = _file_node(
        root, "package", "Package", "summary_manifest.json", target="Xuất bản",
        stale=canonical_stale,
    )
    nodes = [source, extraction, canonical, projection, media, package]
    edges = [
        ("source", "extraction"), ("extraction", "canonical"),
        ("canonical", "projection"), ("projection", "media"), ("media", "package"),
    ]
    return nodes, edges


def lineage_dot(
    nodes: Sequence[Mapping[str, Any]], edges: Sequence[tuple[str, str]]
) -> str:
    colors = {
        "PASS": "#2E7D32", "FAIL": "#C62828", "PARTIAL": "#EF6C00",
        "NOT_VERIFIED": "#546E7A", "STALE": "#6A1B9A",
    }
    lines = ["digraph lineage {", "rankdir=LR;", 'node [shape=box style="rounded,filled" fontname="Arial"];']
    for node in nodes:
        node_id = str(node["id"]).replace('"', "")
        label = f"{node['label']}\\n{node['status']}".replace('"', "'")
        color = colors[normalize_studio_status(node.get("status"))]
        lines.append(f'"{node_id}" [label="{label}" fillcolor="{color}22" color="{color}"];')
    lines.extend(f'"{left}" -> "{right}";' for left, right in edges)
    lines.append("}")
    return "\n".join(lines)


def render_workflow_lineage(
    st: Any,
    nodes: Sequence[Mapping[str, Any]],
    edges: Sequence[tuple[str, str]],
    *,
    key: str,
    open_target: Callable[[str], None],
) -> None:
    st.graphviz_chart(lineage_dot(nodes, edges), width="stretch")
    st.dataframe(
        [{
            "Bước": node["label"], "Trạng thái": node["status"],
            "Artifact": node.get("artifact") or "—",
            "SHA-256": node.get("sha256") or "—",
            "Cập nhật": node.get("updated_at") or "—",
            "Lỗi": "; ".join(node.get("issues", [])) or "—",
        } for node in nodes],
        hide_index=True,
        width="stretch",
    )
    actionable = [node for node in nodes if node.get("issues") and node.get("target")]
    if actionable:
        st.markdown("##### Mở artifact cần xử lý")
        columns = st.columns(min(3, len(actionable)))
        for index, node in enumerate(actionable):
            columns[index % len(columns)].button(
                f"Mở {node['label']}",
                key=f"{key}_open_{node['id']}",
                on_click=open_target,
                args=(str(node["target"]),),
                width="stretch",
            )


__all__ = [
    "build_story_lineage",
    "build_summary_lineage",
    "lineage_dot",
    "render_workflow_lineage",
]
