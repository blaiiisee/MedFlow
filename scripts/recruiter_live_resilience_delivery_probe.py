"""Exercise reference-caller suppression of late and superseded replies."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from itertools import count
from pathlib import Path
from time import perf_counter_ns, sleep
from unittest.mock import patch

import numpy as np

import recruiter_audio_continuations as caller


SAMPLE_RATE = 16_000
SESSION = "reference-delivery-probe"


class FixtureVad:
    """Identify only the nonzero regions of the synthetic fixture."""

    def is_speech(self, frame, rate):
        assert rate == SAMPLE_RATE
        return bool(np.any(np.frombuffer(frame, dtype="<i2")))


def measure(audio, *, deadline_ms, delays):
    pauses = iter(delays)
    submissions = []

    def infer(_client, route, payload):
        assert route == "/recruitment/live-call/inference"
        assert payload["session_id"] == SESSION
        assert payload["reasoning_effort"] == "none"
        started = perf_counter_ns()
        sleep(next(pauses))
        submissions.append(payload["turn_id"])
        return {
            "status": 200, "latency_ms": (perf_counter_ns() - started) / 1_000_000,
            "response": {"reply": "I’ll confirm the appointment."}, "session_continued": True,
        }, SESSION

    with (
        patch.object(caller.webrtcvad, "Vad", lambda _mode: FixtureVad()),
        patch.object(caller, "request", infer),
        ThreadPoolExecutor(max_workers=1) as asr_worker,
        ThreadPoolExecutor(max_workers=1) as request_worker,
    ):
        result, session = caller.run_continuing_turn(
            None, lambda _samples: "Can you confirm the appointment?", 1,
            [("[10:00:00]", "Candidate", "Can you confirm the appointment?")], [audio], SESSION, 40,
            asr_worker=asr_worker, request_worker=request_worker, speculation_ms=None, vad_mode=2,
            frame_ms=10, rate=SAMPLE_RATE, numbered_turns=count(1), display_deadline_ms=deadline_ms,
        )
    assert session == SESSION
    return {"submitted_turn_numbers": submissions, "result": result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Use a fresh output path.")

    voice = np.full(SAMPLE_RATE // 10, 800, dtype="<i2")
    pause = np.zeros(80 * SAMPLE_RATE // 1_000, dtype="<i2")
    expired = measure(voice, deadline_ms=30, delays=[.110])
    stale = measure(np.concatenate([voice, pause, voice]), deadline_ms=None, delays=[.240, .010])
    expired_result = expired["result"]
    assert expired["submitted_turn_numbers"] == [1]
    assert expired_result["error"] == "dropped_expired_result" and expired_result["status"] is None
    assert expired_result["segments"][0]["display_deadline_missed"]
    assert not expired_result["segments"][0]["suggestion_visible"]
    assert stale["submitted_turn_numbers"] == [1, 2]
    first, second = stale["result"]["segments"]
    assert first["candidate_resumed_before_ready"] and not first["suggestion_visible"]
    assert second["suggestion_visible"] and stale["result"]["status"] == 200
    assert second["dispatch_queue_ms"] > 0
    args.output.write_text(json.dumps({
        "scope": "Controlled audio fixture with stub VAD, ASR and upstream replies. Tests display suppression only.",
        "expired_reply": expired, "superseded_reply": stale,
    }, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("Expired and superseded replies were suppressed.")


if __name__ == "__main__":
    main()
