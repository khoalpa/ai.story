"""Story draft projection view."""

from __future__ import annotations

import json
from typing import Any, Mapping

from studio.story_mapping import story_projection_mapping
from studio.story_projection_draft import (
    build_story_draft_projections,
    revalidate_story_draft_projections,
)


def render_story_draft_projection(st: Any) -> None:
    try:
        story = json.loads(str(st.session_state.get("canonical_editor") or ""))
    except json.JSONDecodeError:
        return
    if not isinstance(story, Mapping):
        return
    with st.expander("Projection ảnh và video từ draft", expanded=False):
        st.caption(
            "Projection chỉ tồn tại trong session, bind exact draft bytes và không tạo Stage 1/package."
        )
        if st.button(
            "Tạo và validate projection nháp",
            type="primary",
            key="story_build_draft_projection",
        ):
            try:
                st.session_state["story_draft_projection"] = (
                    build_story_draft_projections(story)
                )
            except ValueError as exc:
                st.error(str(exc))
        result = st.session_state.get("story_draft_projection")
        if not isinstance(result, Mapping):
            st.info("Tạo projection để preview image assets, source spans và video clips.")
            return
        validation = revalidate_story_draft_projections(result, story)
        if validation["stale"]:
            st.error("Projection đã STALE vì draft hiện tại không còn khớp exact source bytes.")
        elif validation["status"] == "PASS":
            st.success("Image plan và video plan đều đạt validator đích.")
        else:
            st.error("Projection chưa đạt validator đích.")
        image_errors = validation["image_errors"]
        video_errors = validation["video_errors"]
        metrics = st.columns(4)
        metrics[0].metric("Image validator", "PASS" if not image_errors else "FAIL")
        metrics[1].metric("Video validator", "PASS" if not video_errors else "FAIL")
        metrics[2].metric("Image assets", len(result["image_plan"].get("assets", [])))
        metrics[3].metric("Video clips", len(result["video_plan"].get("clips", [])))
        if image_errors:
            with st.expander(f"Lỗi image plan · {len(image_errors)}", expanded=True):
                for error in image_errors:
                    st.markdown(f"- {error}")
        if video_errors:
            with st.expander(f"Lỗi video plan · {len(video_errors)}", expanded=True):
                for error in video_errors:
                    st.markdown(f"- {error}")
        image_tab, mapping_tab, video_tab = st.tabs(
            ["Image plan", "Mapping", "Video plan"]
        )
        with image_tab:
            st.dataframe(
                result["image_plan"].get("assets", []),
                hide_index=True,
                width="stretch",
            )
        with mapping_tab:
            st.dataframe(
                story_projection_mapping(
                    story, result["image_plan"], result["video_plan"]
                ),
                hide_index=True,
                width="stretch",
            )
        with video_tab:
            st.dataframe(
                validation.get("video_preview", []),
                hide_index=True,
                width="stretch",
            )
        if not validation["stale"]:
            downloads = st.columns(2)
            if not image_errors:
                downloads[0].download_button(
                    "Tải image_prompts.draft.json",
                    json.dumps(
                        result["image_plan"], ensure_ascii=False, indent=2, allow_nan=False
                    ).encode("utf-8"),
                    file_name="image_prompts.draft.json",
                    mime="application/json",
                    width="stretch",
                )
            if not video_errors:
                downloads[1].download_button(
                    "Tải video_prompts.draft.json",
                    json.dumps(
                        result["video_plan"], ensure_ascii=False, indent=2, allow_nan=False
                    ).encode("utf-8"),
                    file_name="video_prompts.draft.json",
                    mime="application/json",
                    width="stretch",
                )



__all__ = ["render_story_draft_projection"]

