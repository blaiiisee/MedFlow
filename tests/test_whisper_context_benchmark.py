"""Regression cases for context and latency at the inference request boundary."""

import sys
from pathlib import Path

import pytest

pytest.importorskip("pyaudiowpatch")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from benchmark_whisper_context import grade, meaning


def fixture():
    refs = [
        dict(
            source="Microphone",
            reference="Are you available on weekends?",
            start_ms=800,
            end_ms=1500,
        ),
        dict(
            source="System",
            reference="No, only on weekdays.",
            start_ms=2000,
            end_ms=2800,
        ),
    ]
    segments = [
        dict(
            kind="segment",
            source=r["source"],
            text=r["reference"],
            started_ms=r["start_ms"],
            boundary="pause",
            paused_ms=r["end_ms"] + 370,
            ms=r["end_ms"] + 600,
        )
        for r in refs
    ]
    transcript = "[00:00:00] Recruiter: Are you available on weekends?\n[00:00:02] Candidate: No, only on weekdays."
    request = dict(
        received_ms=3575,
        body=dict(transcript=transcript, turn_id=1, session_id="session"),
    )
    return refs, segments, request


def test_clean_call_measures_from_reference_speech_end():
    refs, segments, request = fixture()
    result = grade(refs, segments, [request], [2000], 0, "session")
    assert result["passed"]
    assert result["p95_ms"] == 775
    assert result["turns"][0]["dispatch_ms"] == 175


@pytest.mark.parametrize(
    "old,new",
    [
        ("No, only", "Yes, only"),
        ("Recruiter:", "Candidate:"),
        ("Are you available on weekends?", "Are you available on weekdays?"),
        ("00:00:00", "00:00:04"),
    ],
)
def test_changed_context_fails_even_with_clean_decoder(old, new):
    refs, segments, request = fixture()
    request["body"]["transcript"] = request["body"]["transcript"].replace(old, new)
    assert not grade(refs, segments, [request], [2000], 0, "session")["accuracy_pass"]


def test_missed_duplicate_and_wrong_session_fail():
    refs, segments, request = fixture()
    assert grade(refs, segments, [], [], 0, "session")["missing"] == [0]
    assert not grade(refs, segments, [request] * 2, [2000] * 2, 0, "session")["passed"]
    assert not grade(refs, segments, [request], [2000], 0, "other")["passed"]


def test_currency_and_ordinal_variants():
    assert meaning("$225 per hour") == meaning(
        "Two hundred twenty-five dollars an hour"
    )
    assert meaning("January fifteenth") == meaning("January 15th")
    assert meaning("$225 per hour") != meaning("$225 per day")


def test_spacing_in_named_entities_preserves_meaning():
    assert meaning("XenonHealth") == meaning("Xenon Health")
    assert meaning("MyACLS expires") == meaning("My ACLS expires")
    assert meaning("C non-health") != meaning("Xenon Health")
    assert meaning("nurse and esthetist") != meaning("nurse anesthetist")


def test_hallucinated_recruiter_fragment_fails_with_correct_requests():
    refs, segments, request = fixture()
    segments.append(
        dict(
            kind="segment",
            source="Microphone",
            text="Thanks",
            started_ms=5000,
            boundary="pause",
            paused_ms=5800,
            ms=5900,
        )
    )
    result = grade(refs, segments, [request], [2000], 0, "session")
    assert result["turns"][0]["correct"]
    assert result["channels"]["Microphone"]["extra"] == 1
    assert not result["passed"]


def test_slow_correct_request_fails_only_latency_gate():
    refs, segments, request = fixture()
    request["received_ms"] = 3801
    result = grade(refs, segments, [request], [2000], 0, "session")
    assert result["accuracy_pass"]
    assert result["p95_ms"] == 1001
    assert not result["passed"]


def test_extra_request_does_not_invalidate_future_context():
    refs, segments, first = fixture()
    refs.append(
        dict(source="System", reference="Thank you.", start_ms=5000, end_ms=5600)
    )
    segments.append(
        dict(
            kind="segment",
            source="System",
            text="Thank you.",
            started_ms=5000,
            boundary="pause",
            paused_ms=6010,
            ms=6080,
        )
    )
    duplicate = dict(received_ms=3600, body=first["body"] | {"turn_id": 2})
    last = dict(
        received_ms=6120,
        body=dict(
            session_id="session",
            turn_id=3,
            transcript="[00:00:05] Candidate: Thank you.",
        ),
    )
    result = grade(
        refs, segments, [first, duplicate, last], [2000, 2000, 5000], 0, "session"
    )
    assert [row["correct"] for row in result["turns"]] == [False, False, True]
    assert result["duplicates"] == 1
    assert not result["passed"]
