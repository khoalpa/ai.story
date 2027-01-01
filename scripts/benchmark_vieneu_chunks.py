"""Run with python -m scripts.benchmark_vieneu_chunks path/to/narration.txt."""
import sys
from pathlib import Path
from time import perf_counter

from audio.adapters import tts_core as core
from audio.adapters.vieneu_chunks import plan_chunks


def main():
    import torch

    model = core.resolve_vieneu_model_for_runtime(core.get_default_vieneu_model_name("standard"), "standard", allow_network=False)
    backend = core.resolve_vieneu_runtime_backend("standard", model, "cuda", "auto")
    engine = core.get_vieneu_engine(mode="standard", model_name=model, device="cuda", backend=backend, api_base="")
    print(model, backend, engine.list_preset_voices())
    voice = core._resolve_preset_voice(engine, "Vinh", mode="standard")
    texts = plan_chunks(Path(sys.argv[1]).read_text(encoding="utf-8-sig").replace("\n", " "), 160)[:8]
    engine.infer_batch(texts=["Xin chào."], voice=voice)
    for size in (1, 2, 4, 8):
        torch.manual_seed(42)
        torch.cuda.synchronize()
        start = perf_counter()
        clips = []
        for i in range(0, len(texts), size):
            clips.extend(engine.infer_batch(texts=texts[i:i+size], voice=voice, temperature=0.7))
        torch.cuda.synchronize()
        elapsed = perf_counter() - start
        durations = [round(len(c)/engine.sample_rate, 2) for c in clips]
        print(size, round(elapsed, 2), durations, "RTF", round(elapsed/sum(durations), 3))


if __name__ == "__main__":
    main()
