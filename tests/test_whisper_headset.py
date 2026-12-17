"""No microphone is opened by these tests."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("pyaudiowpatch")
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from whisper_headset import Cancelled, Controls, interview, report_results
from whisper_headset_audio import (
    BLOCK,
    MIC,
    SCRIPT,
    SYSTEM,
    Headset,
    HeadsetError,
    Pacer,
    Take,
    align,
    calibrate,
    devices,
)
from whisper_headset_engine import Settings, grid, make_input
from whisper_headset_score import assess, evaluate, words


def test_floor_preserves_quiet_speech_and_limits_gain():
    assert calibrate([-49] * 250, [-33] * 200)["calibrated_floor_dbfs"] == -43
    assert calibrate([-85] * 250, [-33] * 200)["calibrated_floor_dbfs"] == -55
    assert calibrate([-32] * 250, [-20] * 200)["calibrated_floor_dbfs"] == -30
    assert (
        calibrate([-50] * 250, [-45] * 40 + [-31] * 160)["calibrated_floor_dbfs"] == -48
    )
    with pytest.raises(HeadsetError):
        calibrate([-90] * 250, [])
    with pytest.raises(HeadsetError):
        calibrate([-42] * 250, [-41] * 200)


def test_independent_pacing_restarts_after_hesitation():
    pacer = Pacer()
    for t in range(20, 2020, 20):
        assert not pacer.observe(False, t)
    for t in range(2020, 2540, 20):
        assert not pacer.observe(True, t)
    for t in range(2540, 3700, 20):
        assert not pacer.observe(False, t)
    assert not pacer.observe(True, 3700)
    assert pacer.pauses == [1160]
    for t in range(3720, 4900, 20):
        assert not pacer.observe(False, t)
    assert pacer.observe(False, 4900)


def test_production_buffers_receive_real_stereo_and_independent_thresholds():
    assert len(list(grid(-48))) == 144
    cfg = Settings(-48, 650, 450, 600, True, True)
    mic = make_input(MIC, cfg)
    system = make_input(SYSTEM, cfg)
    assert mic.channels == system.channels == 2
    assert mic.speech.silence_frames == 65
    assert system.speech.silence_frames == 45
    assert system.speech.brief_silence_frames == 60
    assert make_input(MIC, Settings()).speech.silence_frames == 37


def test_missing_headset_and_disconnected_device():
    audio = SimpleNamespace(
        get_host_api_info_by_type=lambda _: {"index": 1},
        get_device_info_generator_by_host_api=lambda **_: [],
    )
    with pytest.raises(HeadsetError):
        devices(audio)
    h = Headset(None, {})
    h.streams.append(SimpleNamespace(is_active=lambda: False))
    with pytest.raises(HeadsetError):
        h.read()


def test_loopback_alignment_clipping_and_leakage():
    signal = np.random.default_rng(9).integers(-25000, 25000, 9600, dtype=np.int16)
    signal[10] = 32767
    clip = np.repeat(signal, 2).tobytes()
    time, corr = align(bytes(5 * BLOCK) + clip, clip)
    assert time == pytest.approx(100)
    assert corr > 0.99
    t = Take(1, *SCRIPT[0])
    t.blocks = [(bytes(BLOCK), bytes(BLOCK))] * 5 + [
        (clip[i : i + BLOCK], clip[i : i + BLOCK]) for i in range(0, len(clip), BLOCK)
    ]
    t.finish(clip, 5, SimpleNamespace(first=10, last=70, pauses=[]))
    assert t.diagnostics["possible_leakage"]
    assert t.diagnostics["clipped_samples"] == 2
    t.blocks = [(bytes(BLOCK), bytes(BLOCK))] * 20
    with pytest.raises(HeadsetError):
        t.finish(clip, 5, SimpleNamespace(first=10, last=70, pauses=[]))


def make_call():
    take = Take(
        1,
        "Private phrase in my spoken correction",
        "Fifteen years.",
        [(b"", b"")] * 300,
        start=10000,
        speech_start=200,
        speech_end=2100,
        candidate_start=3400,
        candidate_end=4500,
    )
    fragments = ["Private phrase", "in my spoken correction", take.answer]
    segments = [
        {
            "source": source,
            "text": fragment,
            "started_ms": ms,
            "timestamp": f"11:11:0{i}",
            "boundary": "pause",
        }
        for i, (source, fragment, ms) in enumerate(
            zip([MIC, MIC, SYSTEM], fragments, [10200, 11200, 13420])
        )
    ]
    transcript = "\n".join(
        f"[11:11:0{i}] {role}: {fragment}"
        for i, (role, fragment) in enumerate(
            zip(["Recruiter", "Recruiter", "Candidate"], fragments)
        )
    )
    run = {
        "segments": segments,
        "starts": [13420],
        "requests": [
            {
                "received_ms": 15040,
                "body": {
                    "turn_id": 1,
                    "transcript": transcript,
                    "session_id": "PRIVATE-ID",
                },
            }
        ],
        "session": "PRIVATE-ID",
    }
    return take, run


def test_corrections_and_fragments_score_as_one_request():
    take, run = make_call()
    report = evaluate([take], run, Settings(), "baseline")
    assert report["passed"]
    assert report["p95_ms"] == 540
    assert "script deviation" in report["turns"][0]["issues"]
    take.question = SCRIPT[0][0]
    assert not evaluate([take], run, Settings(), "baseline")["passed"]


@pytest.mark.parametrize(
    "flag",
    [
        "missing",
        "split",
        "wrong_session",
        "wrong_text",
        "early",
        "wrong_speaker",
        "noise",
    ],
)
def test_invalid_inference_context_is_rejected(flag):
    take, run = make_call()
    request = run["requests"][0]
    if flag == "missing":
        run["requests"].clear()
    elif flag == "split":
        run["requests"].append(request)
        run["starts"].append(14000)
    elif flag == "wrong_session":
        request["body"]["session_id"] = "another"
    elif flag == "wrong_text":
        request["body"]["transcript"] = request["body"]["transcript"].replace(
            "Fifteen", "Fifty"
        )
    elif flag == "wrong_speaker":
        request["body"]["transcript"] = request["body"]["transcript"].replace(
            "Candidate", "Recruiter"
        )
    elif flag == "early":
        request["received_ms"] = 14300
    else:
        run["segments"].append(dict(run["segments"][0], started_ms=13999, text="Noise"))
    assert not evaluate([take], run, Settings(), "baseline")["passed"]


def test_metrics_only_report(tmp_path):
    take, run = make_call()
    result = evaluate([take], run, Settings(), "baseline")
    screening = assess([take], [[[take.question], [take.answer]]])
    output = tmp_path / "metrics.json"
    report_results(output, {}, [take], [result], [screening])
    assert json.loads(output.read_text())["passed"]
    assert {f.suffix for f in tmp_path.iterdir()} == {".md", ".json"}
    for path in tmp_path.iterdir():
        contents = path.read_text(encoding="utf-8")
        for secret in (
            "Private phrase",
            "PRIVATE-ID",
            "Fifteen years",
            "11:11:00",
            "recruiter",
            "transcript",
        ):
            assert secret not in contents


def test_currency_variations_preserve_rate():
    assert words("two hundred twenty-five dollars per hour") == words("$225 an hour")
    assert words("two hundred fifty") == words("250")
    assert words("I’ve worked") == words("I have worked")


def test_repeat_and_pause_discard_partial_attempts(monkeypatch):
    from collections import deque

    ui = Controls()
    clip = (
        np.random.default_rng(7).integers(-2000, 2000, BLOCK, dtype=np.int16).tobytes()
    )
    quiet = bytes(BLOCK)

    class FakeHeadset:
        def __init__(self):
            self.playback = deque()
            self.counter = 0
            self.played = 0

        def play(self, audio):
            self.played += 1
            self.playback.extend(
                audio[i : i + BLOCK] for i in range(0, len(audio), BLOCK)
            )

        def read(self):
            self.counter += 1
            if self.counter == 3:
                ui.repeat.set()
            if self.counter == 36:
                ui.pause.set()
            if self.counter == 70:
                ui.pause.clear()
            return (
                clip[:BLOCK] if 70 < self.counter <= 100 else quiet,
                self.playback.popleft() if self.playback else quiet,
            )

    monkeypatch.setattr("whisper_headset.SCRIPT", SCRIPT[:1])
    monkeypatch.setattr(
        "whisper_headset.speech_frame", lambda data, *_: (-30, data != quiet)
    )
    headset = FakeHeadset()
    takes, interrupted = interview(headset, [clip], ui, lambda pair: None, -42)
    assert interrupted and len(takes) == 1
    assert takes[0].diagnostics["attempts"] == 3
    assert headset.played == 1
    assert takes[0].candidate_start - takes[0].speech_end == pytest.approx(1200)


def test_cancel_before_first_packet():
    controls = Controls()
    controls.stop.set()
    with pytest.raises(Cancelled):
        interview(None, [b""] * len(SCRIPT), controls, lambda _: None, -42)
