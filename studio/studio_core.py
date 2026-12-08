"""Shared status semantics and compact UI primitives for Studio workspaces."""

from __future__ import annotations

from collections import Counter
from typing import Any, Iterable, Mapping, Sequence

STUDIO_STATUSES = ("PASS", "FAIL", "PARTIAL", "NOT_VERIFIED", "STALE")
STATUS_PRIORITY = {
    "FAIL": 0,
    "STALE": 1,
    "PARTIAL": 2,
    "NOT_VERIFIED": 3,
    "PASS": 4,
}


def normalize_studio_status(value: object) -> str:
    """Map legacy/runtime labels to the five public Studio status values."""
    text = str(value or "").strip().upper().replace("-", "_").replace(" ", "_")
    aliases = {
        "COMPLETE": "PASS",
        "VALID": "PASS",
        "VALIDATED": "PASS",
        "OK": "PASS",
        "NOT_APPLICABLE": "PASS",
        "ERROR": "FAIL",
        "INVALID": "FAIL",
        "BLOCKED": "FAIL",
        "INCOMPLETE": "PARTIAL",
        "PENDING": "PARTIAL",
        "MISSING": "PARTIAL",
        "UNKNOWN": "NOT_VERIFIED",
        "NOT_CHECKED": "NOT_VERIFIED",
        "UNVERIFIED": "NOT_VERIFIED",
        "OUTDATED": "STALE",
        "INVALIDATED": "STALE",
    }
    normalized = aliases.get(text, text)
    return normalized if normalized in STUDIO_STATUSES else "NOT_VERIFIED"


def aggregate_studio_status(values: Iterable[object]) -> str:
    """Return the most severe normalized status; an empty set is unverified."""
    normalized = [normalize_studio_status(value) for value in values]
    return min(normalized, key=STATUS_PRIORITY.__getitem__) if normalized else "NOT_VERIFIED"


def gate_status_counts(checks: Iterable[Mapping[str, Any]]) -> dict[str, int]:
    counts = Counter(normalize_studio_status(row.get("status")) for row in checks)
    return {status: counts.get(status, 0) for status in STUDIO_STATUSES}


def render_status_dashboard(
    st: Any,
    items: Sequence[tuple[str, object]],
    *,
    caption: str | None = None,
) -> None:
    columns = st.columns(len(items))
    for column, (label, status) in zip(columns, items):
        column.metric(label, normalize_studio_status(status))
    if caption:
        st.caption(caption)


def render_gate_viewer(
    st: Any,
    checks: Iterable[Mapping[str, Any]],
    *,
    limitations: Iterable[object] = (),
) -> None:
    rows = list(checks)
    counts = gate_status_counts(rows)
    columns = st.columns(len(STUDIO_STATUSES))
    for column, status in zip(columns, STUDIO_STATUSES):
        column.metric(status, counts[status])
    st.dataframe(
        [
            {
                "Gate": row.get("id"),
                "Trạng thái": normalize_studio_status(row.get("status")),
                "Trạng thái nguồn": row.get("status"),
                "Phương pháp": row.get("method"),
                "Bằng chứng": row.get("evidence_locator"),
                "Chi tiết": row.get("details"),
            }
            for row in rows
        ],
        hide_index=True,
        width="stretch",
    )
    disclosed = [str(item) for item in limitations if str(item).strip()]
    if disclosed:
        with st.expander(f"Giới hạn đã công bố · {len(disclosed)}"):
            for item in disclosed:
                st.markdown(f"- {item}")


def render_asset_browser(
    st: Any,
    rows: Iterable[Mapping[str, Any]],
    *,
    key: str,
) -> list[Mapping[str, Any]]:
    assets = list(rows)
    statuses = tuple(
        status for status in STUDIO_STATUSES
        if any(normalize_studio_status(row.get("status")) == status for row in assets)
    )
    selected = st.multiselect(
        "Lọc trạng thái",
        statuses,
        default=statuses,
        key=f"{key}_status_filter",
    )
    visible = [
        row for row in assets
        if normalize_studio_status(row.get("status")) in selected
    ]
    return visible


def render_dependency_notice(
    st: Any,
    artifacts: Iterable[object],
    *,
    prefix: str = "Cần dựng lại",
) -> None:
    unique = list(dict.fromkeys(str(item) for item in artifacts if str(item).strip()))
    if unique:
        st.warning(f"{prefix}: " + ", ".join(unique) + ".")


__all__ = [
    "STUDIO_STATUSES",
    "aggregate_studio_status",
    "gate_status_counts",
    "normalize_studio_status",
    "render_asset_browser",
    "render_dependency_notice",
    "render_gate_viewer",
    "render_status_dashboard",
]
