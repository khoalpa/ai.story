from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Callable, Optional

from video import config
from video.command_builders import build_slideshow_ffmpeg_cmd
from video.environment_overlays import (
    build_environment_filter_chain,
    build_environment_segments,
)
from video.ffmpeg_runner import (
    ensure_output_dir,
    ffmpeg_base_args,
    get_media_duration_seconds,
    run_ffmpeg,
)
from video.logging_utils import get_logger
from video.runtime_tools import is_available_tool
from video.scene_timeline import (
    build_story_scene_timeline,
    resolve_slideshow_timeline_mode,
)
from video.slideshow_concat import (
    append_outro_segment,
    build_slideshow_segments,
    prepend_cover_segment,
    write_timeline_concat_list,
)
from video.slideshow_concat import (
    estimate_slideshow_duration as estimate_slideshow_duration_core,
)
from video.slideshow_concat import write_concat_list as write_concat_list_core
from video.still_frames import normalize_stills
from video.subtitle_filters import build_vf_filter
from video.validation import (
    collect_scene_images,
    resolve_slideshow_cover,
    resolve_slideshow_outro,
    validate_slideshow_inputs,
)
from video.zone_timeline import build_zone_segments, estimate_zone_duration

logger = get_logger(__name__)


def estimate_slideshow_duration(
    image_count: int,
    duration_per_image: float,
    audio_duration: Optional[float] = None,
) -> float:
    return estimate_slideshow_duration_core(
        image_count,
        duration_per_image,
        audio_duration=audio_duration,
        match_audio=config.SLIDESHOW_MATCH_AUDIO,
        audio_match_epsilon=config.AUDIO_MATCH_EPSILON,
    )


def write_concat_list(
    images: list[Path],
    duration_per_image: float,
    out_list_file: Path,
    audio_duration: Optional[float] = None,
) -> None:
    write_concat_list_core(
        images=images,
        duration_per_image=duration_per_image,
        out_list_file=out_list_file,
        audio_duration=audio_duration,
        match_audio=config.SLIDESHOW_MATCH_AUDIO,
        audio_match_epsilon=config.AUDIO_MATCH_EPSILON,
    )


def make_slideshow_video(
    audio: Path,
    scenes_dir: Optional[Path],
    aspect: config.AspectRatio,
    output: Path,
    cover: Optional[Path] = None,
    cover_first: bool = True,
    cover_duration: float = 3.0,
    outro_last: bool = True,
    outro_duration: float = 5.0,
    duration_per_image: float = 10.0,
    subtitle: Optional[Path] = None,
    story_json: Optional[Path] = None,
    zone_aware: bool = False,
    visual_plan_json: Optional[Path] = None,
    timeline_mode: str = "auto",
    environment_overlays: bool = True,
    environment_overlay_intensity: str = "normal",
    environment_overlay_fade: float = 0.6,
    environment_allow_lens_effects: bool = True,
    environment_global_film_grain: float = 0.0,
    progress_callback: Optional[Callable[[float, str], None]] = None,
    *,
    outro: Optional[Path] = None,
    timeline_subtitle: Optional[Path] = None,
) -> None:
    source_subtitle = timeline_subtitle if timeline_subtitle is not None else subtitle
    if zone_aware and timeline_mode == "auto":
        timeline_mode = "zone"
    resolved_timeline_mode = resolve_slideshow_timeline_mode(timeline_mode, visual_plan_json)
    images = validate_slideshow_inputs(audio, scenes_dir)
    slideshow_cover = resolve_slideshow_cover(cover, scenes_dir, cover_first=cover_first)
    slideshow_outro = resolve_slideshow_outro(scenes_dir, outro_last=outro_last, outro=outro)
    if slideshow_cover is not None:
        if slideshow_cover.is_file():
            cover_resolved = slideshow_cover.resolve(strict=False)
            images = [
                image for image in images if image.resolve(strict=False) != cover_resolved
            ]
            if not images and resolved_timeline_mode == "fixed":
                raise ValueError("Slideshow needs at least one scene image besides cover.png.")
        else:
            logger.warning(
                "Slideshow cover not found; starting with the first scene: %s",
                slideshow_cover,
            )
            slideshow_cover = None
    selected_outro = outro or slideshow_outro
    if selected_outro is not None:
        outro_resolved = selected_outro.resolve(strict=False)
        images = [
            image for image in images if image.resolve(strict=False) != outro_resolved
        ]
        if not images and resolved_timeline_mode == "fixed":
            raise ValueError("Slideshow needs at least one scene image besides outro.png.")
    ensure_output_dir(output)
    if scenes_dir is not None:
        raw_images = collect_scene_images(scenes_dir)
        if images != raw_images:
            logger.info(
                "Slideshow zone mode: mapped images by opening/zone/outro before rendering."
            )

    def video_filter(expected_duration: float) -> str:
        atmosphere_filters: list[str] = []
        if environment_overlays and story_json is not None and source_subtitle is not None:
            environment_segments = build_environment_segments(
                timeline_json=story_json,
                subtitle=source_subtitle,
                suppress_before=cover_duration if slideshow_cover is not None else 0.0,
                suppress_after=(
                    max(0.0, expected_duration - outro_duration)
                    if slideshow_outro is not None else None
                ),
            )
            atmosphere_filters = build_environment_filter_chain(
                environment_segments,
                intensity=environment_overlay_intensity,
                fade_seconds=environment_overlay_fade,
                allow_lens_effects=environment_allow_lens_effects,
                global_film_grain=environment_global_film_grain,
                width=config.get_output_resolution(aspect)[0],
                height=config.get_output_resolution(aspect)[1],
            )
        filters = build_vf_filter(
            aspect,
            subtitle,
            pre_subtitle_fps=config.DEFAULT_FPS,
            pre_subtitle_filters=atmosphere_filters,
        )
        if resolved_timeline_mode in {"scene", "fixed"} and subtitle is None:
            filters = f"{filters},fps={config.DEFAULT_FPS}"
        return filters
    if resolved_timeline_mode in {"zone", "scene"}:
        assert scenes_dir is not None
        scene_timing = resolved_timeline_mode == "scene"
        if scene_timing:
            segments = build_story_scene_timeline(
                timeline_json=story_json,
                visual_plan_json=visual_plan_json,
                subtitle=source_subtitle,
                scenes_dir=scenes_dir,
                cover=slideshow_cover,
                cover_duration=cover_duration,
                outro=slideshow_outro,
                outro_duration=outro_duration,
                audio_duration=get_media_duration_seconds(audio),
            )
        else:
            if story_json is None or source_subtitle is None:
                raise ValueError("Zone-aware slideshow requires story.json and a subtitle .srt file.")
            segments = build_zone_segments(
                timeline_json=story_json,
                subtitle=source_subtitle,
                scenes_dir=scenes_dir,
            )
            segments = prepend_cover_segment(segments, slideshow_cover, cover_duration)
            segments = append_outro_segment(segments, slideshow_outro, outro_duration)
        expected_out = estimate_zone_duration(segments)
        vf_filter = video_filter(expected_out)
        frames = tempfile.TemporaryDirectory(prefix="story_frames_")
        tmp_list_path: Optional[Path] = None
        tmp_filter_path: Optional[Path] = None
        try:
            with tempfile.NamedTemporaryFile(delete=False, suffix=".ffconcat") as tmp:
                tmp_list_path = Path(tmp.name)
            with tempfile.NamedTemporaryFile(
                mode="w", delete=False, suffix=".fffilter", encoding="utf-8"
            ) as tmp_filter:
                tmp_filter.write(vf_filter)
                tmp_filter_path = Path(tmp_filter.name)
            render_segments = normalize_stills(segments, Path(frames.name), aspect)
            write_timeline_concat_list(
                render_segments, tmp_list_path, timeline_fps=config.DEFAULT_FPS if scene_timing else None
            )
            force_key_frames = ",".join(f"{segment.start:.3f}" for segment in segments)
            cmd = build_slideshow_ffmpeg_cmd(
                ffmpeg_base=ffmpeg_base_args(),
                concat_list=tmp_list_path,
                audio=audio,
                output=output,
                vf_filter=vf_filter,
                vf_filter_script=tmp_filter_path,
                video_codec=config.DEFAULT_VIDEO_CODEC,
                preset=config.DEFAULT_PRESET,
                crf=config.DEFAULT_CRF,
                tune=config.DEFAULT_TUNE_STILLIMAGE,
                audio_codec=config.DEFAULT_AUDIO_CODEC,
                audio_bitrate=config.DEFAULT_AUDIO_BITRATE,
                movflags=config.DEFAULT_MOVFLAGS,
                fps=config.DEFAULT_FPS,
                pixel_format=config.DEFAULT_PIXEL_FORMAT,
                color_primaries=config.DEFAULT_COLOR_PRIMARIES,
                color_transfer=config.DEFAULT_COLOR_TRANSFER,
                color_space=config.DEFAULT_COLOR_SPACE,
                color_range=config.DEFAULT_COLOR_RANGE,
                gop_seconds=config.DEFAULT_GOP_SECONDS,
                force_key_frames=force_key_frames,
                scene_duration=expected_out if scene_timing else None,
            )
            run_ffmpeg(cmd, expected_duration_s=expected_out, progress_callback=progress_callback)
        finally:
            frames.cleanup()
            if tmp_list_path is not None:
                if config.KEEP_CONCAT_LIST:
                    write_timeline_concat_list(segments, tmp_list_path, timeline_fps=config.DEFAULT_FPS if scene_timing else None)
                    logger.info("KEEP_CONCAT_LIST=1 -> keeping concat list: %s", tmp_list_path)
                else:
                    try:
                        tmp_list_path.unlink(missing_ok=True)
                    except OSError:
                        pass
            if tmp_filter_path is not None:
                try:
                    tmp_filter_path.unlink(missing_ok=True)
                except OSError:
                    pass
        return

    ffprobe_exe = config.get_ffprobe_exe()
    ffprobe_available = is_available_tool(ffprobe_exe)
    if config.SLIDESHOW_MATCH_AUDIO and not ffprobe_available:
        logger.warning(
            "SLIDESHOW_MATCH_AUDIO=1 but ffprobe was not found; audio duration cannot be matched. "
            "(Install ffprobe or disable this with SLIDESHOW_MATCH_AUDIO=0.)"
        )

    audio_dur = get_media_duration_seconds(audio)
    segments = build_slideshow_segments(
        images,
        duration_per_image,
        audio_duration=audio_dur,
        match_audio=config.SLIDESHOW_MATCH_AUDIO,
        audio_match_epsilon=config.AUDIO_MATCH_EPSILON,
    )
    segments = prepend_cover_segment(segments, slideshow_cover, cover_duration)
    segments = append_outro_segment(segments, slideshow_outro, outro_duration)
    expected_out = estimate_zone_duration(segments)
    vf_filter = video_filter(expected_out)
    frames = tempfile.TemporaryDirectory(prefix="story_frames_")
    tmp_list_path: Optional[Path] = None
    tmp_filter_path: Optional[Path] = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=".ffconcat") as tmp:
            tmp_list_path = Path(tmp.name)
        with tempfile.NamedTemporaryFile(
            mode="w", delete=False, suffix=".fffilter", encoding="utf-8"
        ) as tmp_filter:
            tmp_filter.write(vf_filter)
            tmp_filter_path = Path(tmp_filter.name)
        render_segments = normalize_stills(segments, Path(frames.name), aspect)
        write_timeline_concat_list(render_segments, tmp_list_path)
        cmd = build_slideshow_ffmpeg_cmd(
            ffmpeg_base=ffmpeg_base_args(),
            concat_list=tmp_list_path,
            audio=audio,
            output=output,
            vf_filter=vf_filter,
            vf_filter_script=tmp_filter_path,
            video_codec=config.DEFAULT_VIDEO_CODEC,
            preset=config.DEFAULT_PRESET,
            crf=config.DEFAULT_CRF,
            tune=config.DEFAULT_TUNE_STILLIMAGE,
            audio_codec=config.DEFAULT_AUDIO_CODEC,
            audio_bitrate=config.DEFAULT_AUDIO_BITRATE,
            movflags=config.DEFAULT_MOVFLAGS,
            fps=config.DEFAULT_FPS,
            pixel_format=config.DEFAULT_PIXEL_FORMAT,
            color_primaries=config.DEFAULT_COLOR_PRIMARIES,
            color_transfer=config.DEFAULT_COLOR_TRANSFER,
            color_space=config.DEFAULT_COLOR_SPACE,
            color_range=config.DEFAULT_COLOR_RANGE,
            gop_seconds=config.DEFAULT_GOP_SECONDS,
            force_key_frames=",".join(f"{segment.start:.3f}" for segment in segments),
            # A final still can emit a full CFR batch past audio EOF despite -shortest.
            scene_duration=audio_dur if config.SLIDESHOW_MATCH_AUDIO and audio_dur else None,
        )
        run_ffmpeg(cmd, expected_duration_s=expected_out, progress_callback=progress_callback)
    finally:
        frames.cleanup()
        if tmp_list_path is not None:
            if config.KEEP_CONCAT_LIST:
                write_timeline_concat_list(segments, tmp_list_path)
                logger.info("KEEP_CONCAT_LIST=1 -> keeping concat list: %s", tmp_list_path)
            else:
                try:
                    tmp_list_path.unlink(missing_ok=True)
                except OSError:
                    pass
        if tmp_filter_path is not None:
            try:
                tmp_filter_path.unlink(missing_ok=True)
            except OSError:
                pass
