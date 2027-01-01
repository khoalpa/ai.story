"""Plan text boundaries and join normalized mono VieNeu waveforms."""

import re
from typing import Any


def _pause_ms(text: str) -> int:
    left = text.rstrip().rstrip('"\'”’»)]}')
    if left.endswith((".", "!", "?", "…")):
        return 150
    if left.endswith((";", ":")):
        return 50
    return 20 if left.endswith(",") else 0


def plan_chunks(text: str, limit: int) -> list[str]:
    if len(text) <= limit:
        return [text]
    from vieneu_utils.core_utils import split_text_into_chunks

    chunks = split_text_into_chunks(text, max_chars=limit)
    # Keep the SDK's sentence and clause breaks. Redistribute short tails
    # at forced word breaks, treating tagged English spans as single units.
    for i in range(len(chunks) - 1, 0, -1):
        left, right = chunks[i - 1:i + 1]
        if _pause_ms(left) or (len(right) >= limit // 3 and len(right.split()) > 2):
            continue
        words = re.findall(r"<en>.*?</en>\S*|\S+", left + " " + right)
        choices = []
        for j in range(3, len(words) - 2):
            a, b = " ".join(words[:j]), " ".join(words[j:])
            if max(len(a), len(b)) > limit:
                continue
            connector = words[j].lower() in {"và", "nhưng", "vì", "khi", "nên", "để", "mà"}
            score = abs(len(a) - len(b)) - (limit // 4 if connector else 0)
            choices.append((score - 2 * _pause_ms(a), a, b))
        if choices:
            _, chunks[i - 1], chunks[i] = min(choices)
    return chunks


def join_clips(chunks: list[str], clips: list[Any], sample_rate: int) -> Any:
    import numpy as np

    def quiet_edge(samples: Any) -> int:
        # Only trim contiguous low-level padding. Never consume a whole clip.
        active = np.flatnonzero(np.abs(samples) > 0.003162)
        return int(active[0]) if active.size else 0

    guard = round(sample_rate * 0.006)
    fade = round(sample_rate * 0.004)
    parts = [clips[0]]
    for text, right in zip(chunks, clips[1:]):
        left = parts.pop()
        target = round(sample_rate * _pause_ms(text) / 1000)
        tail, head = quiet_edge(left[::-1]), quiet_edge(right)
        # Crossfade only quiet handles at forced splits, never voiced audio.
        overlap = fade if not target and min(tail, head) >= guard else 0
        keep = max(target, min(tail, guard) + min(head, guard))
        excess = max(0, tail + head - keep)
        cut_left = min(max(0, tail - guard), max(excess // 2, excess - max(0, head - guard)))
        cut_right = excess - cut_left
        left = left[:len(left) - cut_left]
        right = right[cut_right:]
        if overlap:
            ramp = np.linspace(0, 1, overlap, dtype=np.float32)
            parts.extend([left[:-overlap], left[-overlap:] * (1 - ramp) + right[:overlap] * ramp,
                          right[overlap:]])
        else:
            parts.append(left)
            if target > tail + head:
                parts.append(np.zeros(target - tail - head, dtype=right.dtype))
            parts.append(right)
    return np.concatenate(parts)
