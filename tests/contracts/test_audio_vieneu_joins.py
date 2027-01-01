from unittest.mock import Mock

import pytest

from audio.adapters import tts_core
from audio.pipeline.segment_planner import Segment

np = pytest.importorskip("numpy")


@pytest.mark.parametrize("ending,ms", [
    ("", 0), (",", 20), (";", 50), (":", 50), (".", 150), ("?”", 150),
])
def test_pause_by_boundary(ending, ms):
    clip = np.ones(240, dtype=np.float32)
    result = tts_core._join_vieneu_clips(["trước" + ending, "sau"], [clip, clip], 24000)
    np.testing.assert_array_equal(result, np.r_[clip, np.zeros(ms * 24), clip])


@pytest.mark.parametrize("edge,extra", [(5, 10), (10, 0)])
def test_pause_accounts_for_both_edges(edge, extra):
    a = np.r_[1., np.full(edge, 0.001)]
    b = np.r_[np.zeros(edge), -1.]
    result = tts_core._join_vieneu_clips(["a,", "b"], [a, b], 1000)
    np.testing.assert_array_equal(result, np.r_[a, np.zeros(extra), b])


@pytest.mark.parametrize("mark,ms", [("", 8), (",", 20), (";", 50), (".", 150)])
def test_trim_padding_without_losing_voice(mark, ms):
    a = np.r_[np.ones(100), np.zeros(180)]
    b = np.r_[np.zeros(120), -np.ones(100)]
    result = tts_core._join_vieneu_clips(["a" + mark, "b"], [a, b], 1000)
    np.testing.assert_array_equal(result, np.r_[np.ones(100), np.zeros(ms), -np.ones(100)])


@pytest.mark.parametrize("tail,head", [(300, 0), (0, 300), (2, 90), (100, 3)])
def test_uneven_edges(tail, head):
    a, b = np.r_[1., np.zeros(tail)], np.r_[np.zeros(head), -1.]
    result = tts_core._join_vieneu_clips(["a,", "b"], [a, b], 1000)
    np.testing.assert_array_equal(result, np.r_[1., np.zeros(20), -1.])


@pytest.mark.parametrize("size", [159, 160, 161, 162, 321])
def test_rebalance_forced_cut(size):
    pytest.importorskip("vieneu_utils.core_utils")
    text = "a" * (size % 5 + 1) + " nghe" * (size // 5 - 2) + " hoa sen."
    assert len(text) == size
    chunks = tts_core.plan_chunks(text, 160)
    assert " ".join(chunks) == text
    assert chunks[-1].endswith("hoa sen.")
    assert all(len(c) <= 160 and len(c.split()) >= 3 for c in chunks)
    assert (len(chunks) == 1) == (size <= 160)


def test_sdk_pause_disabled(tmp_path, monkeypatch):
    engine = Mock()
    calls = []

    def infer(text, temperature, max_chars, silence_p=0.15):
        calls.append(silence_p)
        return np.ones(240)

    engine.infer = infer
    monkeypatch.setattr(tts_core, "apply_vieneu_time_stretch", Mock())
    seg = Segment("Năm 2026.", "narrator", "+0%")
    tts_core.synthesize_segment_with_vieneu_using_engine(engine, seg, tmp_path / "out.wav", {}, {})
    assert calls == [0.0]


def test_render_preserves_last_phrase_and_sentence_boundary(tmp_path, monkeypatch):
    pytest.importorskip("vieneu_utils.core_utils")
    chunks = ["Đầu câu.", "lời " * 35 + "giảng;", "kết quả là bị giáng."]
    engine = Mock(sample_rate=24000)
    engine.infer.side_effect = [np.full(240, i, dtype=np.float32) for i in (1, 2, 3)]
    monkeypatch.setattr(tts_core, "apply_vieneu_time_stretch", Mock())
    seg = Segment(" ".join(chunks), "narrator", "+0%")
    tts_core.synthesize_segment_with_vieneu_using_engine(engine, seg, tmp_path / "out.wav", {}, {})
    assert [call.kwargs["text"] for call in engine.infer.call_args_list] == chunks
    assert all(call.kwargs["max_chars"] == 160 for call in engine.infer.call_args_list)
    audio = engine.save.call_args.args[0]
    assert len(audio) == 720 + 24 * (150 + 50)
    assert np.all(audio[-240:] == 3)
