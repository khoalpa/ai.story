from __future__ import annotations

import shutil
from time import perf_counter

from audio.adapters.ffmpeg_audio_mixer import FfmpegMixConfig, format_hms
from audio.adapters.tts_core import (
    resolve_vieneu_model_name,
    resolve_vieneu_runtime_device,
)
from audio.adapters.wav_analysis import get_wav_duration_seconds
from audio.logging_utils import get_logger
from audio.pipeline.segment_planner import Segment
from audio.profile_story import read_map, rule_settings, spoken_segments
from audio.render_events import (
    RenderEventSink,
    RenderPhaseCompletedEvent,
    RenderPhaseStartedEvent,
    emit_event,
    emit_render_event,
)
from audio.render_job import (
    RenderJobArtifacts,
    RenderJobPaths,
    RuntimeContext,
    VoiceRuntimeMaps,
)
from audio.services.mix import MixRequest, mix_audio_story
from audio.services.render_script import estimate_audio_duration_seconds
from audio.services.subtitle import write_srt_from_timeline
from audio.services.tts_render import TtsRenderConfig, render_tts_segments

BGM_FADE_IN_DEFAULT = 0.6
BGM_FADE_OUT_DEFAULT = 0.6
logger = get_logger(__name__)


def _cleanup_wav_dir_after_success(wav_dir) -> bool:
    """Remove generated segment WAVs after a completed render job."""
    try:
        shutil.rmtree(wav_dir)
    except FileNotFoundError:
        return True
    except OSError as exc:
        logger.warning("Unable to remove intermediate WAV directory %s: %s", wav_dir, exc)
        return False
    return True


class _GeneratedWavDurationTracker:
    """Incrementally total completed segment WAVs without re-reading old files."""

    def __init__(self, wav_dir, segment_count: int) -> None:
        self.wav_dir = wav_dir
        self.segment_count = max(0, int(segment_count))
        self._measured: set[int] = set()
        self.total_seconds = 0.0

    def refresh(self) -> float:
        for wav_path in self.wav_dir.glob("seg_*.wav"):
            try:
                index = int(wav_path.stem.removeprefix("seg_"))
            except ValueError:
                continue
            if index < 0 or index >= self.segment_count:
                continue
            if index in self._measured:
                continue
            duration = get_wav_duration_seconds(wav_path)
            if duration is None:
                continue
            self._measured.add(index)
            self.total_seconds += duration
        return self.total_seconds


def build_mix_config(
    runtime_ctx: RuntimeContext,
    post_fx_preset: str,
    ffmpeg_exe: str,
    ffprobe_exe: str,
    *,
    loudness_profile: str = "narration",
    output_channels: int = 2,
    mp3_bitrate_kbps: int = 192,
    quality_gate: bool = True,
    pacing_preset: str = "natural",
) -> FfmpegMixConfig:
    story = rule_settings(read_map(getattr(runtime_ctx, "profile_dir", None), "render_defaults"))
    return FfmpegMixConfig(
        story_settings=story,
        intro_clip_fades_ms=tuple(runtime_ctx.runtime_config.intro_clip.get(k, 0) for k in ("fade_in_ms", "fade_out_ms")),
        outro_clip_fades_ms=tuple(runtime_ctx.runtime_config.outro_clip.get(k, 0) for k in ("fade_in_ms", "fade_out_ms")),
        ffmpeg_exe=ffmpeg_exe,
        ffprobe_exe=ffprobe_exe,
        intro_clip_file=runtime_ctx.runtime_config.intro_clip.get("file", "") if runtime_ctx.runtime_config.intro_clip else "",
        intro_clip_gain_db=float(runtime_ctx.runtime_config.intro_clip.get("gain_db", 0.0)) if runtime_ctx.runtime_config.intro_clip else 0.0,
        outro_clip_file=runtime_ctx.runtime_config.outro_clip.get("file", "") if runtime_ctx.runtime_config.outro_clip else "",
        outro_clip_gain_db=float(runtime_ctx.runtime_config.outro_clip.get("gain_db", 0.0)) if runtime_ctx.runtime_config.outro_clip else 0.0,
        bgm_fade_in_default=1.5 if story else BGM_FADE_IN_DEFAULT,
        bgm_fade_out_default=2.5 if story else BGM_FADE_OUT_DEFAULT,
        post_fx_preset=post_fx_preset,
        loudness_profile=loudness_profile,
        output_channels=output_channels,
        mp3_bitrate_kbps=mp3_bitrate_kbps,
        quality_gate=quality_gate,
        pacing_preset=pacing_preset,
    )


def run_render_job(
    *,
    segments: list[Segment],
    paths: RenderJobPaths,
    runtime_ctx: RuntimeContext,
    voice_maps: VoiceRuntimeMaps,
    voice_rate_map: dict[str, str] | None = None,
    abbr_map: dict[str, str],
    auto_en_lines: bool,
    max_concurrent_tts: int,
    tts_provider: str,
    post_fx_preset: str,
    ffmpeg_exe: str,
    ffprobe_exe: str,
    event_sink: RenderEventSink | None = None,
    audio_format: str = "wav",
    loudness_profile: str = "narration",
    output_channels: int = 2,
    mp3_bitrate_kbps: int = 192,
    quality_gate: bool = True,
    pacing_preset: str = "natural",
    vieneu_core: str = "local",
    vieneu_mode: str = "standard",
    vieneu_api_base: str = "",
    vieneu_model_name: str = resolve_vieneu_model_name("", "standard"),
    vieneu_device: str = "auto",
    vieneu_backend: str = "auto",
    vieneu_render_temperature: float = 0.7,
    vieneu_render_max_chars_chunk: int = 240,
    vieneu_render_use_batch: bool = True,
    vieneu_render_max_batch_size_run: int = 4,
) -> RenderJobArtifacts:
    paths.out_dir.mkdir(parents=True, exist_ok=True)
    paths.wav_dir.mkdir(parents=True, exist_ok=True)

    estimated_audio_seconds = estimate_audio_duration_seconds(segments)
    job_started_at = perf_counter()
    emit_render_event(
        event_sink,
        RenderPhaseStartedEvent(phase="tts", details={"wav_dir": paths.wav_dir, "segment_count": len(segments)}),
    )
    tts_started_at = perf_counter()
    generated_duration = _GeneratedWavDurationTracker(paths.wav_dir, len(segments))
    device = ""
    if tts_provider == "vieneu" and vieneu_mode == "standard":
        device = resolve_vieneu_runtime_device(vieneu_device)

    def report_tts_progress(completed: int, total: int, chunks: int = 0, chunk_total: int = 0) -> None:
        runtime = device.upper()
        if device == "cuda":
            try:
                import torch

                props = torch.cuda.get_device_properties(torch.cuda.current_device())
                used = torch.cuda.memory_allocated() / 2**30
                runtime += f" · {props.name} · VRAM PyTorch {used:.2f}/{props.total_memory / 2**30:.1f} GiB"
            except Exception:
                logger.debug("GPU telemetry unavailable", exc_info=True)
        emit_event(
            event_sink,
            "render.phase.progress",
            phase="tts",
            completed=completed,
            total=total,
            unit="segments",
            chunks=chunks,
            chunk_total=chunk_total,
            percent=int(chunks * 100 / chunk_total) if chunk_total else int(completed * 100 / max(1, total)),
            actual_audio_seconds=round(generated_duration.refresh(), 3),
            runtime=runtime,
        )

    render_tts_segments(
        spoken_segments(segments, getattr(runtime_ctx, "profile_dir", None), abbr_map),
        TtsRenderConfig(
            wav_dir=paths.wav_dir,
            voice_map_vi=voice_maps.voice_map_vi,
            voice_map_en=voice_maps.voice_map_en,
            abbr_map=abbr_map,
            auto_en_lines=auto_en_lines,
            max_concurrent_tts=max_concurrent_tts,
            tts_provider=tts_provider,
            vieneu_core=vieneu_core,
            vieneu_mode=vieneu_mode,
            vieneu_api_base=vieneu_api_base,
            vieneu_model_name=vieneu_model_name,
            vieneu_device=vieneu_device,
            vieneu_backend=vieneu_backend,
            vieneu_render_temperature=vieneu_render_temperature,
            vieneu_render_max_chars_chunk=vieneu_render_max_chars_chunk,
            vieneu_render_use_batch=vieneu_render_use_batch,
            vieneu_render_max_batch_size_run=vieneu_render_max_batch_size_run,
            ffmpeg_exe=ffmpeg_exe,
            event_sink=event_sink,
            chunk_progress=report_tts_progress,
        ),
        progress_callback=report_tts_progress,
    )

    tts_elapsed_seconds = perf_counter() - tts_started_at
    emit_render_event(
        event_sink,
        RenderPhaseCompletedEvent(
            phase="tts",
            details={
                "wav_dir": paths.wav_dir,
                "segment_count": len(segments),
                "elapsed_ms": round(tts_elapsed_seconds * 1000, 3),
                "segments_per_second": round(len(segments) / max(tts_elapsed_seconds, 1e-9), 4),
                "realtime_factor": round(tts_elapsed_seconds / max(estimated_audio_seconds, 1e-9), 4),
            },
        ),
    )

    emit_render_event(
        event_sink,
        RenderPhaseStartedEvent(phase="mix", details={"out_file": paths.out_file, "bgm_dir": runtime_ctx.bgm_dir}),
    )
    mix_started_at = perf_counter()
    mix_config = build_mix_config(
        runtime_ctx=runtime_ctx,
        post_fx_preset=post_fx_preset,
        ffmpeg_exe=ffmpeg_exe,
        ffprobe_exe=ffprobe_exe,
        loudness_profile=loudness_profile,
        output_channels=output_channels,
        mp3_bitrate_kbps=mp3_bitrate_kbps,
        quality_gate=quality_gate,
        pacing_preset=pacing_preset,
    )
    timeline, final_out_file = mix_audio_story(
        MixRequest(
            segments=segments,
            out_file=paths.out_file,
            bgm_dir=runtime_ctx.bgm_dir,
            mix_config=mix_config,
            audio_format=audio_format,
        ),
        progress_callback=lambda data: emit_event(event_sink, "render.phase.progress", phase="mix", **data),
    )
    mix_elapsed_seconds = perf_counter() - mix_started_at
    emit_render_event(
        event_sink,
        RenderPhaseCompletedEvent(
            phase="mix",
            details={
                "out_file": final_out_file,
                "elapsed_ms": round(mix_elapsed_seconds * 1000, 3),
                "realtime_factor": round(mix_elapsed_seconds / max(estimated_audio_seconds, 1e-9), 4),
            },
        ),
    )

    emit_render_event(
        event_sink,
        RenderPhaseStartedEvent(phase="subtitle", details={"srt_path": paths.srt_path}),
    )
    subtitle_started_at = perf_counter()
    write_srt_from_timeline(timeline, paths.srt_path)
    subtitle_elapsed_seconds = perf_counter() - subtitle_started_at
    emit_render_event(
        event_sink,
        RenderPhaseCompletedEvent(
            phase="subtitle",
            details={"srt_path": paths.srt_path, "elapsed_ms": round(subtitle_elapsed_seconds * 1000, 3)},
        ),
    )

    total_elapsed_seconds = perf_counter() - job_started_at
    emit_event(
        event_sink,
        "render.telemetry.completed",
        elapsed_ms=round(total_elapsed_seconds * 1000, 3),
        estimated_audio_seconds=round(estimated_audio_seconds, 3),
        realtime_factor=round(total_elapsed_seconds / max(estimated_audio_seconds, 1e-9), 4),
        segment_count=len(segments),
    )
    wav_dir = None if _cleanup_wav_dir_after_success(paths.wav_dir) else paths.wav_dir
    return RenderJobArtifacts(
        segments=segments,
        estimated_duration_seconds=estimated_audio_seconds,
        estimated_duration_hms=format_hms(estimated_audio_seconds),
        wav_dir=wav_dir,
        out_file=final_out_file,
        srt_path=paths.srt_path,
        mix_coverage=getattr(mix_config, 'coverage', None),
        quality_report=(
            final_out_file.with_name(f"{final_out_file.stem}.audio_quality.json")
            if quality_gate
            else None
        ),
    )
