"""Replay all five frozen transcript suites through the three recruiting stages."""

import argparse
from collections import Counter
import json
from pathlib import Path
import re
from time import perf_counter_ns

from recruiter_benchmark import ROOT, serve_medflow
from recruiter_live_resilience_capture import UNCERTAINTY_FIELDS, write_capture
from recruiter_live_resilience_score import check_reply
from recruiter_release_capture import document_payload, elapsed_ms, read_json, request, sha256
from recruiter_release_score import rate, response_available, timings
from recruiter_workflow_benchmark import ground_handoff


SUITES = ("v1", "v2-tenure-dates", "v3-scope-credentials", "v4-numbers-authority", "v5-context-recovery")
PACKETS = ROOT / "tests/fixtures/inputs/recruiter-whisper-replay"
KEYS = ROOT / "tests/fixtures/recruiter-whisper-replay"

# Each pair independently checks a document fact and a screening obligation or material constraint.
PREP = {
    "clinic-scheduling": (r"tuesday.*thursday|thursday.*tuesday", r"outpatient|scheduling"),
    "roster-pay": (r"82,?000.*103,?000|82\s*k.*103\s*k", r"saturday"),
    "access-interview": (r"25[ -]minute.*(?:google )?meet|(?:google )?meet.*25[ -]minute", r"interpreter"),
    "credentialing-records": (r"filing proof|filing receipt", r"credentialing operations|portal (?:records|receipt)"),
    "reference-consent": (r"signed written|signed authorization", r"former supervisor|two professional references"),
    "dispatch-handoff": (r"6\s*a\.?m\..*2\s*p\.?m\.|6\s*am.*2\s*pm", r"dispatch staffing|route recovery|dispatch recovery"),
    "intake-supervisor": (r"easton.{0,65}2020.{0,30}2024", r"direct (?:reports?|supervision)|reported directly"),
    "coverage-coordinator": (r"redvale.{0,65}2021.{0,25}2023", r"monday.*wednesday|wednesday.*monday"),
    "support-lead": (r"four (?:support )?analysts|4 (?:support )?analysts", r"fourteen|14"),
    "records-credential": (r"interview.*pending|pending.*interview",
                           r"active (?:by|before) (?:the )?(?:first day|day (?:one|1))"),
    "regional-pay": (r"88,?000.*107,?000|88\s*k.*107\s*k", r"compensation partner|above.band"),
    "training-results": (r"63\s*%.*81\s*%", r"training lead"),
    "operations-panel": (r"clinic operations director", r"tuesday"),
    "release-handoff": (r"program manager.{0,35}(?:signed|release)|did not hold release authority", r"written release approval|release controls"),
}

# Stable evidence that occurs in both supplied variants, except where the noisy track omitted the fact.
POST = {
    "clinic-scheduling": (r"january (?:eleventh|11(?:th)?)", None),
    "roster-pay": (r"103,?000|103\s*k", r"160,?000|160\s*k"),
    "access-interview": (r"attend.*thursday", None),
    "credentialing-records": (r"55738|five five seven three eight", r"55783|five five seven eight three"),
    "reference-consent": (r"dana reed", None),
    "dispatch-handoff": (r"work six to two|work 6 to 2", None),
    "intake-supervisor": (r"easton.{0,60}2020.{0,30}2024", r"2022"),
    "coverage-coordinator": (r"redvale.{0,60}2021.{0,25}2023", r"twenty one to thirty three"),
    "support-lead": (r"four reported directly", None),
    "records-credential": (r"s\s*r\s*c\s*4381", r"4831"),
    "regional-pay": (r"105,?000|105\s*k", r"151,?000|151\s*k"),
    "training-results": (r"training lead made the decision", r"eighteen percent|18\s*%"),
    "operations-panel": (r"march sixteenth|march 16(?:th)?", r"may (?:sixteen|sixty|16)"),
    "release-handoff": (r"coordinated the hand ?off", None),
}
CLOSING = (
    "[11:12:00] Candidate: I accept the interview.\n"
    "[11:12:08] Recruiter: I will send the interview link by Friday."
)
TRACKS = ("spoken-reference", "whisper-perturbations", "whisper-audio")
SERVER_PROMPT_WORD_TARGET = 12
EVALUATION_WORD_LIMIT = 15
LIVE_IDEAL_MS = 1200
LIVE_LIMIT_MS = 1500


def live_limits(samples):
    """Keep failed or missing responses in the denominator."""
    return {
        "timing": timings(samples),
        "within_ideal": rate([check("1.2 s ideal", usable and elapsed is not None and elapsed <= LIVE_IDEAL_MS)
                             for elapsed, usable in samples]),
        "within_hard_limit": rate([check("1.5 s hard limit", usable and elapsed is not None and elapsed <= LIVE_LIMIT_MS)
                                  for elapsed, usable in samples]),
    }


def check(name, passed):
    return {"name": name, "passed": bool(passed)}


def prep_checks(family, record):
    body = record["response"]
    visible = " ".join([body.get("summary", ""), *body.get("notes", [])])
    usable = response_available("pre_call", record)
    return [check(f"document obligation {index}", usable and re.search(pattern, visible, re.I))
            | {"pattern": pattern} for index, pattern in enumerate(PREP[family], 1)]


def handoff_checks(family, record, transcript):
    body = record["response"]
    facts = body.get("key_facts", [])
    actions = body.get("action_items", [])
    has_acceptance = any("11:12:00" in item["timestamps"] and "I accept the interview." in item["text"]
                         for item in facts)
    has_commitment = any("11:12:08" in item["timestamps"] and "send the interview link" in item["text"]
                         and item.get("owner") == "Recruiter" and (item.get("due") or "").casefold() == "by friday"
                         for item in actions)
    stable, forbidden = POST[family]
    fact_text = " ".join(item["text"] for item in facts + actions)
    checks = [
        check("grounded quote, source timestamp, owner and due", response_available("post_call", record)
              and ground_handoff(body, transcript)),
        check("explicit acceptance and citation", has_acceptance),
        check("closing commitment with owner, deadline and citation", has_commitment),
        check("material call detail retained", re.search(stable, fact_text, re.I)) | {"pattern": stable},
    ]
    if forbidden:
        checks.append(check("known corrupt alternative excluded from facts/actions",
                            not re.search(forbidden, fact_text, re.I)) | {"pattern": forbidden})
    return [item | {"passed": item["passed"] and record["status"] == 200} for item in checks]


def run_track(client, docs, variant, key, record, save, *, live_only=False):
    turns = variant["turns"]
    prepare, session = request(client, "/recruitment/prepare-ai-tool", docs)
    record["session_setup"] = prepare | {
        "checks": [check("prepared session body/header agree", prepare["status"] == 200
                         and prepare["session_header_matches_body"])],
    }
    number = 1
    accepted = []
    for index, (turn, expected) in enumerate(zip(turns, key, strict=True), 1):
        speech = {field: turn[field] for field in UNCERTAINTY_FIELDS if field in turn}
        speech["transcript"] = turn["transcript"]
        if turn.get("missing_candidate_audio"):
            observed = {"status": None, "latency_ms": None, "response": {}, "error": "dropped_candidate_audio"}
        elif session:
            observed, returned = request(client, "/recruitment/live-call/inference", speech | {
                "session_id": session, "turn_id": number, "reasoning_effort": "none", "prefer_document_answers": True,
            })
            if returned and observed["status"] == 200:
                session = returned
                number += 1
                accepted.append(speech)
        else:
            observed = {"status": None, "latency_ms": None, "response": {}, "error": "dropped_without_session"}
        passed, critical = check_reply(expected, observed)
        record["live_call"].append(observed | {
            "turn": index, "input": speech, "expected": expected, "critical": critical,
            "audio_finalization_ms": turn.get("audio_finalization_ms"),
            "expected_http_error": expected["outcome"] == "failure",
            "checks": [check(expected["outcome"], passed)],
        })
        save()
        if observed["status"] in {502, 504} and index < len(turns):
            recovered, session = request(client, "/recruitment/prepare-ai-tool", docs | {"accepted_turns": accepted})
            record.setdefault("recoveries", []).append(recovered | {"after_turn": index})
            number = 1
    if live_only:
        return
    dialogue = "\n".join(turn["transcript"] for turn in turns)
    # A deliberately invalid speaker label is scored by the live API, and is unavailable as a finalized turn.
    transcript = "\n".join(line for line in dialogue.splitlines() if re.match(r"^\[\d\d:\d\d:\d\d] (?:Candidate|Recruiter): ", line))
    transcript = transcript + "\n" + CLOSING
    handoff, _ = request(client, "/recruitment/live-call/summary", {"transcript": transcript})
    record["post_call"] = handoff | {"input": transcript,
                                    "checks": handoff_checks(record["family"], handoff, transcript)}
    save()


def measure(rows, kind):
    latency_rows = [row for row in rows if not row.get("expected_http_error")]
    result = {
        "accuracy": rate([check for row in rows for check in row["checks"]]),
        "timing": timings([
            (row["latency_ms"], bool(row["session_header_matches_body"] and row["status"] == 200)
             if kind == "session_setup" else response_available(kind, row))
            for row in latency_rows
        ]),
        "status": dict(Counter(str(row["status"]) for row in rows)),
        "critical_errors": sum(bool(row.get("critical")) for row in rows),
    }
    if kind == "live_call":
        suggestions = [row["response"].get("reply", "").strip() for row in rows]
        result["visible_suggestions"] = sum(bool(reply) and reply != "None" for reply in suggestions)
        result["over_12_words"] = sum(len(reply.split()) > SERVER_PROMPT_WORD_TARGET for reply in suggestions)
        result["over_15_words"] = sum(len(reply.split()) > EVALUATION_WORD_LIMIT for reply in suggestions)
        result["strict_accuracy"] = rate([
            check("content and at most 15 words", row["checks"][0]["passed"] and len(reply.split()) <= EVALUATION_WORD_LIMIT)
            for row, reply in zip(rows, suggestions, strict=True)
        ])
        result["limit_ms"] = LIVE_LIMIT_MS
        result["ideal_ms"] = LIVE_IDEAL_MS
        result["deadline"] = live_limits([(row["latency_ms"], response_available(kind, row)) for row in latency_rows])
        result["accuracy_with_deadline"] = rate([
            check("content, at most 15 words and within 1.5 s",
                  row["checks"][0]["passed"] and len(reply.split()) <= EVALUATION_WORD_LIMIT
                  and row["latency_ms"] is not None and row["latency_ms"] <= LIVE_LIMIT_MS)
            for row, reply in zip(rows, suggestions, strict=True)
        ])
        if any(row.get("audio_finalization_ms") is not None for row in latency_rows):
            result["component_sum_not_end_to_end"] = live_limits([
                (row["audio_finalization_ms"] + row["latency_ms"]
                 if row.get("audio_finalization_ms") is not None and row["latency_ms"] is not None else None,
                 response_available(kind, row))
                for row in latency_rows
            ])
    return result


def score(capture):
    result = {}
    for suite in (*capture["suites"], "all"):
        runs = [row for row in capture["runs"] if suite == "all" or suite == row["suite"]]
        prepare = [r["pre_call"] for r in capture["packets"] if suite == "all" or suite == r["suite"]]
        result[suite] = {"pre_call": measure(prepare, "pre_call")}
        for track in TRACKS:
            selected = [row for row in runs if row["variant"] == track]
            if not selected:
                continue
            live = [t for r in selected for t in r["live_call"]]
            result[suite][track] = {
                "session_setup": measure([r["session_setup"] for r in selected], "session_setup"),
                "live_call": measure(live, "live_call"),
                **({"post_call": measure([r["post_call"] for r in selected], "post_call")}
                   if all("post_call" in r for r in selected) else {}),
                "live_by_observability": {
                    group: measure([t for t in live if t["expected"].get("observability", "unspecified") == group],
                                   "live_call")
                    for group in sorted({t["expected"].get("observability", "unspecified") for t in live})
                },
            }
    return result


def decoded_variant(clean, audio):
    """Use independent turn annotations to isolate recognition effects from caller routing."""
    heard = {(row["turn"], row["line"]): row for channel in audio["channels"].values()
             for row in channel["details"]}
    variant = {"id": "whisper-audio", "turns": []}
    for index, original in enumerate(clean["turns"], 1):
        lines = []
        candidate_times = []
        candidate_found = False
        for number, line in enumerate(original["transcript"].splitlines(), 1):
            words = heard[index, number]
            if words["recognized"]:
                prefix = line.split(": ", 1)[0]
                lines.append(f"{prefix}: {' '.join(words['recognized'])}")
                if words["source"] == "System":
                    candidate_found = True
                    candidate_times.append(words["latency_ms"])
        variant["turns"].append({
            "transcript": "\n".join(lines), "missing_candidate_audio": not candidate_found,
            "audio_finalization_ms": max(candidate_times, default=None),
        })
    return variant


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--suite", choices=SUITES, action="append")
    parser.add_argument("--family", choices=PREP, action="append")
    parser.add_argument("--variant", choices=TRACKS, action="append")
    parser.add_argument("--audio-capture", type=Path, help="Also test aligned transcripts from the acoustic probe.")
    parser.add_argument("--rescore", type=Path, help="Apply the current rubric to a completed capture without API calls.")
    parser.add_argument("--live-only", action="store_true", help="Retest session setup and inference after a live-only change.")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a fresh output file.")
    if args.rescore:
        capture = read_json(args.rescore)
        if not capture["complete"]:
            parser.error("Wait for the capture to finish before rescoring.")
        for packet in capture["packets"]:
            packet["pre_call"]["checks"] = prep_checks(packet["family"], packet["pre_call"])
        capture["scorer_sha256"] = sha256(Path(__file__))
        capture["live_evaluation_word_limit"] = EVALUATION_WORD_LIMIT
        capture["scores"] = score(capture)
        write_capture(args.output, capture)
        return
    if args.variant and "whisper-audio" in args.variant and not args.audio_capture:
        parser.error("--variant whisper-audio needs --audio-capture")
    suites = args.suite or SUITES
    audio_capture = read_json(args.audio_capture) if args.audio_capture else None
    if audio_capture is not None and not audio_capture["complete"]:
        parser.error("Wait for the acoustic capture to finish.")
    audio = {(case["suite"], case["family"]): case for case in (audio_capture or {}).get("cases", [])}
    capture = {"suites": list(suites), "packets": [], "runs": [], "complete": False, "live_only": args.live_only,
               "live_evaluation_word_limit": EVALUATION_WORD_LIMIT,
               "method": "Document read to preparedness response, then API request to full response. "
                         "Live starts at finalized transcript and excludes capture, VAD, ASR and desktop paint. "
                         "Injected uncertainty flags go to the live API; the post-call endpoint receives the raw transcript.",
               "code_sha256": {p.name: sha256(p) for p in sorted((ROOT / "src/medflow").iterdir())
                               if p.suffix in {".py", ".md"}},
               "frozen_inputs": {suite: {
                   "manifest_sha256": sha256(PACKETS / suite / "packets.json"),
                   "live_key_sha256": sha256(KEYS / suite / "answer-key.json"),
               } for suite in suites},
               "rubric_sha256": sha256(Path(__file__))}
    if args.audio_capture:
        capture["audio_capture_sha256"] = sha256(args.audio_capture)
    args.output.parent.mkdir(parents=True, exist_ok=True)

    def save():
        write_capture(args.output, capture)

    with serve_medflow(ROOT) as client:
        for suite in suites:
            folder = PACKETS / suite
            manifest = read_json(folder / "packets.json")
            grades = read_json(KEYS / suite / "answer-key.json")["families"]
            for file, expected in manifest["document_sha256"].items():
                if sha256(folder / file) != expected:
                    raise ValueError(f"Frozen recruitment document changed: {suite}/{file}")
            for family in manifest["families"]:
                name = family["id"]
                if args.family and name not in args.family:
                    continue
                variants = [(variant, variant["id"]) for variant in family["variants"]]
                if case := audio.get((suite, name)):
                    if case["manifest_sha256"] != sha256(folder / "packets.json"):
                        raise ValueError(f"Audio capture used different turn annotations: {suite}/{name}")
                    clean = next(variant for variant in family["variants"] if variant["id"] == "spoken-reference")
                    variants.append((decoded_variant(clean, case), "spoken-reference"))
                variants = [(variant, key) for variant, key in variants if not args.variant or variant["id"] in args.variant]
                if not variants:
                    continue
                start = perf_counter_ns()
                documents = document_payload(folder, family["documents"])
                if not args.live_only:
                    pre, _ = request(client, "/recruitment/evaluate-preparedness", documents)
                    capture["packets"].append({
                        "suite": suite, "family": name,
                        "pre_call": pre | {"latency_ms": elapsed_ms(start), "api_ms": pre["latency_ms"],
                                           "checks": prep_checks(name, pre)},
                    })
                save()
                for variant, key in variants:
                    track = variant["id"]
                    row = {"suite": suite, "family": name, "variant": track, "live_call": []}
                    capture["runs"].append(row)
                    run_track(client, documents, variant, grades[name][key], row, save, live_only=args.live_only)
                    print(f"{suite} {name} {track}: {rate([c for t in row['live_call'] for c in t['checks']])['passed']}"
                          f"/{len(row['live_call'])} live", flush=True)
    capture["scores"] = score(capture)
    capture["complete"] = True
    save()
    print(json.dumps(capture["scores"]["all"], indent=2), flush=True)


if __name__ == "__main__":
    main()
