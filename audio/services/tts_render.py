from __future__ import annotations

import asyncio
import inspect
import wave
from dataclasses import dataclass, replace
from itertools import groupby
from pathlib import Path
from typing import Callable, Dict, Optional

from audio.adapters.edge_tts import render_tts_all as render_tts_all_edge
from audio.adapters.tts_core import (
    apply_vieneu_time_stretch,
    clear_vieneu_runtime_caches,
    get_vieneu_engine,
    normalize_vieneu_device,
    resolve_vieneu_effective_mode,
    resolve_vieneu_model_for_runtime,
    resolve_vieneu_model_name,
    resolve_vieneu_runtime_backend,
    resolve_vieneu_runtime_device,
    resolve_vieneu_segment_voice,
    vieneu_render_chunk_limit,
)
from audio.adapters.vieneu_chunks import join_clips, plan_chunks
from audio.adapters.vieneu_rate import normalize_vieneu_segment_rate
from audio.adapters.vieneu_tts import synthesize_segment_with_vieneu_async
from audio.exceptions import TtsError, UnsupportedTtsProviderError
from audio.logging_utils import get_logger
from audio.pipeline.segment_planner import Segment, VoiceTag
from audio.render_events import (
    RenderEventSink,
    RenderProviderFallbackEvent,
    emit_event,
    emit_render_event,
)
from audio.services.tts_cache import TtsCacheSession, build_segment_cache_key
from audio.tts_provider import (
    DEFAULT_TTS_PROVIDER,
    TTS_PROVIDER_EDGE,
    TTS_PROVIDER_VIENEU,
    normalize_tts_provider,
)

logger = get_logger(__name__)

SILENCE_SAMPLE_RATE = 24_000
SILENCE_SAMPLE_WIDTH_BYTES = 2
SILENCE_CHANNELS = 1


def _write_silence_wav(path: Path, duration_ms: int) -> None:
    """Write a valid PCM WAV for a planner-generated silence segment."""
    safe_duration_ms = max(1, int(duration_ms))
    frame_count = max(1, round(SILENCE_SAMPLE_RATE * safe_duration_ms / 1000))
    temporary = path.with_name(f".{path.name}.silence-tmp")
    temporary.unlink(missing_ok=True)
    try:
        with wave.open(str(temporary), "wb") as output:
            output.setnchannels(SILENCE_CHANNELS)
            output.setsampwidth(SILENCE_SAMPLE_WIDTH_BYTES)
            output.setframerate(SILENCE_SAMPLE_RATE)
            output.writeframes(b"\x00" * frame_count * SILENCE_SAMPLE_WIDTH_BYTES * SILENCE_CHANNELS)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def resolve_tts_concurrency(
    provider: str,
    requested: int,
    *,
    vieneu_device: str = "auto",
    vieneu_mode: str = "standard",
    vieneu_use_batch: bool = False,
) -> int:
    """Resolve a conservative provider-aware concurrency limit."""
    limit = max(1, int(requested or 1))
    if normalize_tts_provider(provider) != TTS_PROVIDER_VIENEU:
        return limit
    if str(vieneu_mode or "").strip().lower() == "remote":
        return min(limit, 8)
    if vieneu_use_batch:
        return 1
    if str(vieneu_device or "auto").strip().lower() in {"cuda", "auto"}:
        return min(limit, 2)
    return min(limit, 4)


@dataclass(frozen=True)
class TtsRenderConfig:
    wav_dir: Path
    voice_map_vi: Dict[VoiceTag, str]
    voice_map_en: Dict[VoiceTag, str]
    abbr_map: Dict[str, str]
    auto_en_lines: bool = False
    max_concurrent_tts: int = 8
    tts_provider: str = DEFAULT_TTS_PROVIDER
    vieneu_core: str = "local"
    vieneu_mode: str = "standard"
    vieneu_api_base: str | None = None
    vieneu_model_name: str | None = None
    vieneu_device: str = "auto"
    vieneu_backend: str = "auto"
    vieneu_render_temperature: float = 0.7
    vieneu_render_max_chars_chunk: int = 240
    vieneu_render_use_batch: bool = True
    vieneu_render_max_batch_size_run: int = 4
    ffmpeg_exe: str = "ffmpeg"
    event_sink: RenderEventSink | None = None
    cache_enabled: bool = True
    cache_dir: Path | None = None
    chunk_progress: Callable[[int, int, int, int], None] | None = None


def _cache_settings(config: TtsRenderConfig, provider: str) -> dict[str, object]:
    common: dict[str, object] = {
        "auto_en_lines": bool(config.auto_en_lines),
        "abbr_map": dict(config.abbr_map),
    }
    if provider == TTS_PROVIDER_VIENEU:
        common.update(
            {
                "core": config.vieneu_core,
                "mode": config.vieneu_mode,
                "api_base": str(config.vieneu_api_base or ""),
                "model": str(config.vieneu_model_name or ""),
                "device": config.vieneu_device,
                "backend": config.vieneu_backend,
                "temperature": float(config.vieneu_render_temperature),
                "max_chars": int(config.vieneu_render_max_chars_chunk),
                "chunking_version": 4,
            }
        )
    return common


def _build_cache_session(segments: list[Segment], config: TtsRenderConfig, provider: str) -> TtsCacheSession:
    settings = _cache_settings(config, provider)
    keys = [
        build_segment_cache_key(
            segment,
            provider=provider,
            voice_map_vi=config.voice_map_vi,
            voice_map_en=config.voice_map_en,
            settings=settings,
        )
        for segment in segments
    ]
    return TtsCacheSession(
        wav_dir=config.wav_dir,
        cache_dir=config.cache_dir,
        keys=keys,
        enabled=config.cache_enabled,
    )


async def _render_tts_segments_once_async(
    segments: list[Segment], config: TtsRenderConfig,
    progress_callback: Optional[Callable[[int, int], None]] = None,
    *, force_cpu: bool = False,
) -> None:
    config.wav_dir.mkdir(parents=True, exist_ok=True)
    provider = normalize_tts_provider(config.tts_provider)
    cache = _build_cache_session(segments, config, provider)
    # Keep the original "auto" cache identity on CPU retry.
    if force_cpu:
        config = replace(config, vieneu_device="cpu")
    restored = cache.restore() if segments else None
    miss_indices = list(restored.misses) if restored is not None else []
    if restored is not None:
        emit_event(
            config.event_sink,
            "render.tts.cache.resolved",
            enabled=bool(config.cache_enabled),
            cache_dir=cache.cache_dir,
            hit_count=len(restored.hits),
            miss_count=len(restored.misses),
            segment_count=len(segments),
        )
        if progress_callback and restored.hits:
            progress_callback(len(restored.hits), len(segments))
        if not miss_indices:
            return
    if provider == TTS_PROVIDER_EDGE:
        missing_segments = [segments[index] for index in miss_indices]
        await render_tts_all_edge(
            segments=missing_segments,
            wav_dir=config.wav_dir,
            voice_map_vi=config.voice_map_vi,
            voice_map_en=config.voice_map_en,
            abbr_map=config.abbr_map,
            auto_en_lines=config.auto_en_lines,
            max_concurrent_tts=config.max_concurrent_tts,
            progress_callback=(
                lambda completed, _total: progress_callback(len(restored.hits) + completed, len(segments))
                if progress_callback
                else None
            ),
            output_indices=miss_indices,
            segment_completed_callback=lambda index, _path: cache.commit(index),
        )
        return
    if provider == TTS_PROVIDER_VIENEU:
        silence_indices: list[int] = []
        speech_indices: list[int] = []
        for index in miss_indices:
            segment = segments[index]
            if not hasattr(segment, "text"):
                speech_indices.append(index)
                continue
            if str(getattr(segment, "text", "") or "").strip():
                speech_indices.append(index)
                continue
            pause_ms = int(getattr(segment, "pause_ms_before", 0) or 0)
            if pause_ms <= 0:
                raise TtsError(
                    f"Segment {index} rỗng và không có thời lượng pause; "
                    "không thể render bằng VieNeu TTS"
                )
            _write_silence_wav(cache.output_path(index), pause_ms)
            cache.commit(index)
            silence_indices.append(index)

        restored_hit_count = len(restored.hits) if restored is not None else 0
        completed_before_inference = restored_hit_count + len(silence_indices)
        if progress_callback and silence_indices:
            progress_callback(completed_before_inference, len(segments))
        if segments and not speech_indices:
            return

        runtime_device = resolve_vieneu_runtime_device(config.vieneu_device)
        effective_mode = resolve_vieneu_effective_mode(
            config.vieneu_core,
            config.vieneu_mode,
            runtime_device,
            config.vieneu_model_name,
        )
        runtime_model_name = resolve_vieneu_model_for_runtime(
            resolve_vieneu_model_name(config.vieneu_model_name, effective_mode),
            effective_mode,
            allow_network=False,
        )
        runtime_backend = resolve_vieneu_runtime_backend(
            effective_mode,
            runtime_model_name,
            runtime_device,
            config.vieneu_backend,
        )
        engine = get_vieneu_engine(
            mode=effective_mode,
            api_base=str(config.vieneu_api_base or ""),
            model_name=runtime_model_name,
            device=runtime_device,
            backend=runtime_backend,
        )
        total = len(segments)
        if total <= 0:
            if progress_callback:
                progress_callback(0, 0)
            return

        def _call_vieneu_infer_batch(texts: list[str], voice: object | None) -> list:
            # Each group has one preset. Never let the SDK silently use its default voice.
            infer = engine.infer_batch
            params = inspect.signature(infer).parameters
            kwargs: dict[str, object] = {"text" if "text" in params and "texts" not in params else "texts": texts}
            if voice is not None:
                kwargs["voice"] = voice
            if "temperature" in params:
                kwargs["temperature"] = float(config.vieneu_render_temperature)
            if "silence_p" in params:
                kwargs["silence_p"] = 0.0
            for name in ("max_chars", "max_chars_chunk"):
                if name in params:
                    kwargs[name] = limit
            return list(infer(**kwargs))

        can_batch = bool(config.vieneu_render_use_batch) and effective_mode == "standard" and callable(
            getattr(engine, "infer_batch", None)
        ) and not getattr(engine, "_is_quantized_model", False)
        plans = {}
        if can_batch:
            limit = vieneu_render_chunk_limit(config.vieneu_render_max_chars_chunk)
            plans = {i: plan_chunks(segments[i].text.strip(), limit) for i in speech_indices}
        chunk_total = sum(map(len, plans.values()))
        batch_size = max(1, min(config.vieneu_render_max_batch_size_run or 1, chunk_total))
        if can_batch and runtime_device == "cuda":
            try:
                import torch

                free, _ = torch.cuda.mem_get_info()
                # Conservative initial budget. Retry smaller groups on actual OOM.
                batch_size = min(batch_size, max(1, int(free // (1024**3))))
            except Exception:
                logger.debug("Free VRAM unavailable", exc_info=True)
        concurrency = min(
            resolve_tts_concurrency(
                provider,
                config.max_concurrent_tts,
                vieneu_device=runtime_device,
                vieneu_mode=effective_mode,
                vieneu_use_batch=can_batch,
            ),
            total,
        )
        emit_event(
            config.event_sink,
            "render.tts.runtime.resolved",
            provider=provider,
            requested_concurrency=max(1, int(config.max_concurrent_tts or 1)),
            effective_concurrency=concurrency,
            device=runtime_device,
            mode=effective_mode,
            batch_enabled=can_batch,
            batch_size=batch_size if can_batch else 1,
            segment_count=total,
        )
        finished: set[int] = set()
        if can_batch:
            chunk_done = 0

            def notify_chunks() -> None:
                if config.chunk_progress:
                    config.chunk_progress(completed_before_inference + len(finished), total, chunk_done, chunk_total)

            def save_segment(idx, clips):
                audio = clips[0] if len(clips) == 1 else join_clips(plans[idx], clips, engine.sample_rate)
                path = cache.output_path(idx)
                engine.save(audio, path)
                apply_vieneu_time_stretch(
                    path, rate=normalize_vieneu_segment_rate(segments[idx]), ffmpeg_exe=config.ffmpeg_exe
                )

            try:
                if progress_callback:
                    progress_callback(completed_before_inference, total)
                notify_chunks()
                # Bound buffered audio and cache latency to one window.
                window = batch_size
                for start in range(0, len(speech_indices), window):
                    jobs = []
                    voices = {}
                    pending = {}
                    for idx in speech_indices[start:start + window]:
                        key, voice = resolve_vieneu_segment_voice(
                            engine, segments[idx], config.voice_map_vi, config.voice_map_en, vieneu_mode=effective_mode
                        )
                        voices[key] = voice
                        pending[idx] = [None] * len(plans[idx])
                        jobs.extend((key, idx, pos, text) for pos, text in enumerate(plans[idx]))
                    jobs.sort(key=lambda job: (job[0], len(job[3]) // 32))
                    for key, group in groupby(jobs, key=lambda job: job[0]):
                        queue = list(group)
                        while queue:
                            batch = queue[:batch_size]
                            task = asyncio.create_task(asyncio.to_thread(
                                _call_vieneu_infer_batch, [j[3] for j in batch],
                                voices[key],
                            ))
                            while not task.done():
                                if not (await asyncio.wait([task], timeout=2))[0]:
                                    notify_chunks()
                            try:
                                outputs = task.result()
                            except (MemoryError, RuntimeError) as err:
                                if len(batch) == 1 or not (isinstance(err, MemoryError) or "out of memory" in str(err).lower()):
                                    raise
                                batch_size = len(batch) // 2
                                logger.warning("Retrying VieNeu with batch size %d", batch_size)
                                continue
                            if len(outputs) != len(batch) or any(c is None or not len(c) for c in outputs):
                                raise TtsError("Incomplete VieNeu batch")
                            for (_, idx, pos, _), clip in zip(batch, outputs, strict=True):
                                pending[idx][pos] = clip
                                chunk_done += 1
                                if all(c is not None for c in pending[idx]):
                                    await asyncio.to_thread(save_segment, idx, pending.pop(idx))
                                    cache.commit(idx)
                                    finished.add(idx)
                                    if config.chunk_progress:
                                        notify_chunks()
                                    if progress_callback and progress_callback is not config.chunk_progress:
                                        progress_callback(completed_before_inference + len(finished), total)
                            del queue[:len(batch)]
                            if batch[-1][1] in pending:
                                notify_chunks()
                return
            except Exception as exc:
                logger.warning(
                    "VieNeu batch rendering failed; falling back to per-segment rendering: %s",
                    exc,
                    exc_info=True,
                )
                emit_render_event(
                    config.event_sink,
                    RenderProviderFallbackEvent(
                        provider="vieneu",
                        from_mode="batch",
                        to_mode="per_segment",
                        reason=str(exc),
                    ),
                )

        speech_indices = [i for i in speech_indices if i not in finished]
        completed_before_inference += len(finished)
        sem = asyncio.Semaphore(concurrency)
        progress_lock = asyncio.Lock()
        done = 0

        async def process_one(idx: int, seg: Segment) -> None:
            nonlocal done
            out_wav = config.wav_dir / f"seg_{idx:03d}.wav"
            async with sem:
                await synthesize_segment_with_vieneu_async(
                    seg,
                    out_wav,
                    config.voice_map_vi,
                    config.voice_map_en,
                    auto_en_lines=config.auto_en_lines,
                    vieneu_mode=effective_mode,
                    vieneu_api_base=str(config.vieneu_api_base or ""),
                    vieneu_model_name=runtime_model_name,
                    vieneu_device=runtime_device,
                    backend=runtime_backend,
                    vieneu_temperature=float(config.vieneu_render_temperature),
                    vieneu_max_chars_chunk=int(config.vieneu_render_max_chars_chunk),
                    vieneu_use_batch=bool(config.vieneu_render_use_batch),
                    vieneu_max_batch_size_run=int(config.vieneu_render_max_batch_size_run),
                    ffmpeg_exe=config.ffmpeg_exe,
                )
            async with progress_lock:
                cache.commit(idx)
                done += 1
                if progress_callback:
                    progress_callback(completed_before_inference + done, total)

        if progress_callback:
            progress_callback(completed_before_inference, total)
        await asyncio.gather(*(process_one(i, segments[i]) for i in speech_indices))
        return
    raise UnsupportedTtsProviderError(f"Unsupported TTS provider: {config.tts_provider}")


def _release_cuda_after_failure() -> None:
    clear_vieneu_runtime_caches()
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        logger.debug("Could not clear CUDA cache during CPU fallback", exc_info=True)


def _is_gpu_runtime_failure(exc: Exception) -> bool:
    message = str(exc).casefold()
    gpu_markers = (
        "cuda",
        "gpu",
        "cublas",
        "cudnn",
        "nvrtc",
        "device-side",
        "out of memory",
    )
    return isinstance(exc, (RuntimeError, MemoryError, OSError)) and any(
        marker in message for marker in gpu_markers
    )


async def render_tts_segments_async(
    segments: list[Segment],
    config: TtsRenderConfig,
    progress_callback: Optional[Callable[[int, int], None]] = None,
) -> None:
    requested_device = normalize_vieneu_device(config.vieneu_device)
    provider = normalize_tts_provider(config.tts_provider)
    auto_uses_cuda = (
        provider == TTS_PROVIDER_VIENEU
        and requested_device == "auto"
        and resolve_vieneu_runtime_device(requested_device) == "cuda"
    )
    try:
        await _render_tts_segments_once_async(segments, config, progress_callback)
    except Exception as exc:
        if not auto_uses_cuda or not _is_gpu_runtime_failure(exc):
            raise
        logger.warning("VieNeu GPU rendering failed; retrying unfinished segments on CPU: %s", exc, exc_info=True)
        emit_render_event(
            config.event_sink,
            RenderProviderFallbackEvent(
                provider="vieneu",
                from_mode="gpu",
                to_mode="cpu",
                reason=str(exc),
            ),
        )
        _release_cuda_after_failure()
        await _render_tts_segments_once_async(
            segments,
            config,
            progress_callback,
            force_cpu=True,
        )


def render_tts_segments(segments: list[Segment], config: TtsRenderConfig, progress_callback: Optional[Callable[[int, int], None]] = None) -> None:
    asyncio.run(render_tts_segments_async(segments, config, progress_callback=progress_callback))
