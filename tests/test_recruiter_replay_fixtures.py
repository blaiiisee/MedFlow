"""Keep recruiter replay inputs, independent expectations, and historical seals usable."""

from hashlib import sha256
import json
from pathlib import Path

import pytest

from medflow.models import LiveCallInferenceRequest
from medflow.recruiter_prompt import latest_candidate_text


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"
REPLAY = "recruiter-whisper-replay"
SUITES = sorted(folder.name for folder in (FIXTURES / "inputs" / REPLAY).iterdir() if folder.is_dir())


def read_json(path):
    return json.loads(path.read_bytes())


@pytest.mark.parametrize("seal", sorted(FIXTURES.rglob("sealed-inputs.json")),
                         ids=lambda seal: seal.parent.relative_to(FIXTURES).as_posix())
def test_recruiter_replay_seal(seal):
    descriptor = read_json(seal)
    files = descriptor.get("files", descriptor.get("sha256", descriptor))
    assert files
    for name, expected in files.items():
        assert sha256((ROOT / name).read_bytes()).hexdigest() == expected, name


@pytest.mark.parametrize("suite", SUITES)
def test_two_sided_whisper_replay_has_one_expectation_per_dispatch(suite):
    path = FIXTURES / "inputs" / REPLAY / suite / "packets.json"
    manifest = read_json(path)
    key = read_json(FIXTURES / REPLAY / suite / "answer-key.json")["families"]
    assert key.keys() == {family["id"] for family in manifest["families"]}
    flags = set()
    outcomes = set()
    for family in manifest["families"]:
        assert set(family["documents"].values()) <= manifest["document_sha256"].keys()
        variants = key[family["id"]]
        assert variants.keys() == {variant["id"] for variant in family["variants"]}
        for variant in family["variants"]:
            for index, (turn, expected) in enumerate(zip(variant["turns"], variants[variant["id"]], strict=True), 1):
                request = LiveCallInferenceRequest(session_id="synthetic", turn_id=index, **turn)
                assert latest_candidate_text(request.transcript)
                flags.update(field for field in ("transcript_uncertain", "recruiter_transcript_uncertain")
                             if getattr(request, field))
                outcomes.add(expected["outcome"])
    assert flags == {"transcript_uncertain", "recruiter_transcript_uncertain"}
    assert {"answer", "next", "clarify", "none"} <= outcomes <= {"answer", "next", "objection", "clarify", "none"}


def test_saved_replay_preserves_caption_errors_and_counts_only_visible_replies(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import replay_recruiter_transcript as runner

    raw = "[09:04:00] Recruiter: Which date?\n[09:04:02] Candidate: May nerd."
    turns = list(runner.candidate_turns(raw + "\n[09:04:05] Candidate: Third.\n[09:04:06] Candidate: Tuesday."))
    assert turns == [raw, "[09:04:05] Candidate: Third.", "[09:04:06] Candidate: Tuesday."]
    calls = []
    responses = iter([(200, "READY"), (200, " None "), (504, ""), (200, "READY"), (200, "What time?")])

    def request(client, route, body):
        calls.append(json.loads(json.dumps(body)))
        status, reply = next(responses)
        return {"status": status, "response": {"reply": reply}, "latency_ms": 3000 if status == 504 else 900}, "s"

    monkeypatch.setattr(runner, "request", request)
    result = runner.summarize(list(runner.replay(None, {}, turns)))
    assert calls[1]["transcript"] == raw and calls[4]["turn_id"] == 1
    assert calls[3]["accepted_turns"] == [{"transcript": raw}]
    assert result == {"shown": 1, "silent": 1, "error": 1, "shown_p95_ms": 900, "all_p95_ms": 3000,
                      "all_at_or_above_1200_ms": 1, "shown_at_or_above_1200_ms": 0}


def test_recruiter_replay_scores_word_limit_and_deadline_inclusively(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    from recruiter_transcription_workflow import measure

    rows = [
        {"status": 200, "latency_ms": elapsed, "session_returned": True,
         "response": {"reply": " ".join(["word"] * words)}, "checks": [{"passed": True}]}
        for words, elapsed in ((15, 1500), (16, 1200), (12, 1500.001))
    ]
    rows.append({"status": 504, "latency_ms": None, "response": {}, "checks": [{"passed": False}]})

    scored = measure(rows, "live_call")
    assert scored["strict_accuracy"] == {"passed": 2, "total": 4, "rate": .5}
    assert scored["deadline"]["within_ideal"]["passed"] == 1
    assert scored["deadline"]["within_hard_limit"] == {"passed": 2, "total": 4, "rate": .5}
    assert scored["accuracy_with_deadline"] == {"passed": 1, "total": 4, "rate": .25}
    assert scored["timing"]["p95_no_finite_completion"]
