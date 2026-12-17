"""Headset v3 regression coverage without opening audio devices."""

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("pyaudiowpatch")
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from whisper_headset_audio import MIC, SYSTEM, Take
from whisper_headset_engine import make_input
from whisper_v3 import INTERVIEW, Processor, Trial, save, screen, validation
from whisper_v3_audio import Sensitivity, continuation

from medflow import live_transcription as live

CAL = {"speech_dbfs": -36, "calibrated_floor_dbfs": -50, "room_p95_dbfs": -58}


def test_noise_update_freezes_and_gain_limits():
    s = Sensitivity(Trial(mode="gain"), CAL)
    for _ in range(200):
        s.observe(-50, False, True, False)
    assert s.room == -58
    for _ in range(200):
        s.observe(-50, False, False, False)
    assert s.room == -50 and -50 < s.floor <= -46
    samples = np.array([100, -100, 20000], dtype="<i2")
    boosted = np.frombuffer(s.amplify(samples.tobytes()), "<i2")
    assert 100 < boosted[0] <= 400 and max(boosted) <= 31000
    s.speech = -49
    assert s.amplify(samples.tobytes()) == samples.tobytes()


@pytest.mark.parametrize(
    "q,a,result",
    [
        ("Are you licensed in both states?", "Florida only.", True),
        ("Can you work weekends or evenings?", "Weekends, yes.", True),
        ("And would you work independently?", "Yes.", False),
        ("How much?", "I would consider", False),
        ("Where?", "I worked in", True),
    ],
)
def test_continuations(q, a, result):
    assert continuation(q, a) == result


def test_candidate_resume_invalidates_provisional_decode():
    cfg = Trial()
    p = Processor(cfg, CAL, {"base": None})
    p.original = lambda *_a, **_k: ("Yes", 0)
    mic, system = [make_input(s, cfg) for s in (MIC, SYSTEM)]
    p.configure(mic, system)
    b = system.speech
    b.is_speech = lambda f: f != live.SILENCE
    speech = bytes([1]) * live.FRAME_BYTES
    final = []
    for frame in (
        [speech] * 50 + [live.SILENCE] * 35 + [speech] * 60 + [live.SILENCE] * 100
    ):
        job = b.observe(frame)
        if job and job.final:
            final.append(job)
        elif job:
            p.decode(None, job)
    assert len(final) == 1
    assert len(final[0].pcm) // live.FRAME_BYTES >= 145


def test_candidate_waits_for_earlier_recruiter():
    p = Processor(Trial(), CAL, {})
    output = []

    def emit(kind, **fields):
        output.append(fields["source"])

    p.dispatch(emit, "speech_started", {"source": MIC, "started_ms": 10})
    p.dispatch(
        emit, "segment", {"source": SYSTEM, "started_ms": 100, "boundary": "pause"}
    )
    assert output == [MIC]
    p.dispatch(emit, "segment", {"source": MIC, "started_ms": 10, "boundary": "pause"})
    assert output == [MIC, MIC, SYSTEM]


def test_screen_excludes_holdouts_and_compares_all_pairs(monkeypatch):
    ui = SimpleNamespace(check=lambda: None, show=lambda *args: None)
    takes = [Take(i, q, a) for i, (q, a) in enumerate(INTERVIEW, 1)]

    def fake(self, items, check):
        assert all(t.number <= 12 for t in items)
        return [[[t.question], [t.answer]] for t in items]

    monkeypatch.setattr(Processor, "screen", fake)
    with pytest.raises(ValueError):
        screen(takes, {}, CAL, ui)
    chosen, rows = screen(takes[:12], {}, CAL, ui)
    assert len(chosen) == 3
    assert any(c.mic_model == "small" for c in chosen)
    assert any(c.mic_model != c.system_model for c in chosen)
    pairs = {(x["settings"]["mic_model"], x["settings"]["system_model"]) for x in rows}
    assert len(pairs) == 4


def test_holdout_gate_and_metric_privacy(tmp_path):
    takes = []
    data = {"segments": [], "requests": [], "session": "PRIVATE-SESSION", "starts": []}
    for i, (q, a) in enumerate(INTERVIEW, 1):
        start = i * 5000
        t = Take(i, q, a, [(b"", b"")] * 250, start, 200, 1200, 2400, 3300)
        takes.append(t)
        for source, ms, text in ((MIC, 200, q), (SYSTEM, 2400, a)):
            data["segments"].append(
                {
                    "source": source,
                    "started_ms": start + ms,
                    "text": text,
                    "timestamp": "10:00:00",
                }
            )
        data["starts"].append(start + 2400)
        transcript = f"[10:00:00] Recruiter: {q}\n[10:00:00] Candidate: {a}"
        data["requests"].append(
            {
                "received_ms": start + 3900,
                "body": {
                    "turn_id": i,
                    "session_id": data["session"],
                    "transcript": transcript,
                },
            }
        )
    result = validation(takes, data, Trial(), "Test")
    assert result["holdout"]["correct"] == 4 and result["passed"]
    data["requests"][-1]["body"]["transcript"] += " extra"
    result = validation(takes, data, Trial(), "Test")
    assert result["holdout"]["correct"] == 3 and not result["passed"]
    result.update(decoder_cpu_pct=5, decoder_peak_mb=20)
    save(tmp_path / "report.json", CAL, takes, [], [result])
    for path in tmp_path.iterdir():
        text = path.read_text(encoding="utf-8")
        assert (
            "PRIVATE-SESSION" not in text
            and "10:00:00" not in text
            and INTERVIEW[0][0] not in text
        )


@pytest.mark.parametrize("gap,expected", [(79, 1), (80, 2), (83, 2)])
def test_mvp_candidate_continuation_cutoff(gap, expected):
    from medflow.recruiter_audio import RecruiterSettings, RecruiterTurns

    settings = RecruiterSettings()
    turns = RecruiterTurns(settings)
    mic, system = [make_input(source, settings) for source in (MIC, SYSTEM)]
    turns.configure(mic, system)
    assert mic.speech.preroll.maxlen == 35
    assert mic.speech.silence_frames == 45
    speech = system.speech
    speech.is_speech = lambda frame: frame != live.SILENCE
    voiced = bytes([1]) * live.FRAME_BYTES
    commits = []
    for frame in (
        [voiced] * 100 + [live.SILENCE] * gap + [voiced] * 120 + [live.SILENCE] * 100
    ):
        job = speech.observe(frame)
        if job and job.final:
            commits.append(job)
        elif job:
            turns.remember(job, "Florida only.")
    assert len(commits) == expected
