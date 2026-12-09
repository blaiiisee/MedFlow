"""Score recruiter replay evidence without sending any requests."""

import argparse
import json
from math import ceil
from pathlib import Path
from statistics import median

from recruiter_benchmark import score
from recruiter_release_capture import read_json, sha256
from recruiter_workflow_benchmark import grade_checks, ground_handoff


GATES = {"pre_call": (30_000, 0.99), "live_call": (1_200, 0.96), "post_call": (30_000, 0.99)}


def response_available(stage, record):
    if record.get("status") != 200:
        return False
    body = record.get("response", {})
    if stage == "pre_call":
        return isinstance(body.get("rating"), int) and bool(body.get("summary")) and isinstance(body.get("notes"), list)
    if stage == "post_call":
        return bool(body.get("summary")) and all(
            isinstance(body.get(field), list) for field in ("key_facts", "open_questions", "action_items")
        )
    return (
        isinstance(body.get("reply"), str) and bool(body["reply"].strip())
        and record.get("session_returned", False)
    )


def timings(samples):
    observed = sorted(elapsed for elapsed, _ in samples if elapsed is not None)
    completed = sorted(elapsed for elapsed, usable in samples if elapsed is not None and usable)
    ranks = ceil(len(samples) * .95)
    gate_values = completed + [float("inf")] * (len(samples) - len(completed))
    p50 = median(gate_values) if gate_values else None
    return {
        "scheduled": len(samples),
        "timed": len(observed),
        "usable": len(completed),
        "p50_ms": p50 if p50 != float("inf") else None,
        "p95_ms": completed[ranks - 1] if 0 < ranks <= len(completed) else None,
        "p95_no_finite_completion": ranks > len(completed),
        "observed_p95_lower_bound_ms": sorted(
            0 if elapsed is None else elapsed for elapsed, _ in samples
        )[ranks - 1] if ranks else None,
        "observed_failed_ms": [elapsed for elapsed, usable in samples if not usable],
        "successful_only_p50_ms": median(completed) if completed else None,
        "successful_only_p95_ms": completed[ceil(len(completed) * .95) - 1] if completed else None,
    }


def rate(checks):
    passed = sum(check["passed"] for check in checks)
    return {"passed": passed, "total": len(checks), "rate": passed / len(checks) if checks else None}


def status_counts(rows):
    return {
        "timeouts": sum(row.get("status") == 504 or row.get("error") == "client_timeout" for row in rows),
        "dropped": sum(str(row.get("error", "")).startswith("dropped_") for row in rows),
        "http_error": sum(row.get("status") not in (None, 200, 504) for row in rows),
        "transport_error": sum(row.get("status") is None and row.get("error") not in (None, "client_timeout")
                               and not row["error"].startswith("dropped_") for row in rows),
    }


def stage_metrics(stage, rows, *, full_live_timing=False):
    limit, floor = GATES[stage]
    checks = [check for row in rows for check in row["checks"]]
    first_checks = [check for row in rows if row["round"] == 1 for check in row["checks"]]
    timing = timings([(row["gate_ms"], row["usable"]) for row in rows])
    accuracy = rate(first_checks)
    repeated = rate(checks)
    timing_pass = timing["p95_ms"] is not None and timing["p95_ms"] < limit
    accuracy_pass = accuracy["rate"] is not None and accuracy["rate"] >= floor
    live_timing_incomplete = stage == "live_call" and not full_live_timing
    return {
        "timing": timing, "api_timing": timings([(row.get("latency_ms"), row["usable"]) for row in rows]),
        "accuracy_primary": accuracy, "accuracy_all_runs": repeated, "accuracy_pass": accuracy_pass,
        "latency_pass": (False if not timing_pass else None) if live_timing_incomplete else timing_pass,
        "latency_scope": "transcript-only lower bound" if live_timing_incomplete else "defined replay boundary",
        "gate": "fail" if not timing_pass or not accuracy_pass else "unverified" if live_timing_incomplete else "pass",
        "status_counts": status_counts(rows),
        "diagnostic_critical_flags": [row["critical"] for row in rows if row.get("critical")],
        "by_phase": {
            phase: timings([(row["gate_ms"], row["usable"]) for row in rows if row["phase"] == phase])
            for phase in sorted({row["phase"] for row in rows})
        },
    }


def scored_row(run, record, checks, stage, gate_ms, **details):
    usable = response_available(stage, record)
    if not usable:
        checks = [check | {"passed": False} for check in checks]
    return (
        {key: run[key] for key in ("case", "round", "phase")}
        | {key: record.get(key) for key in ("status", "error", "latency_ms")}
        | {"checks": checks, "usable": usable, "gate_ms": gate_ms}
        | details
    )


def workflow_rows(run, fixture, rubric):
    turns = [turn for turn in fixture["turns"] if turn["trigger"] == "automatic"]
    if "live_call" in rubric:
        turns = [turn | expected for turn, expected in zip(turns, rubric["live_call"], strict=True)]
    transcript = "\n".join(turn["transcript"] for turn in turns)
    if fixture.get("post_call_tail"):
        transcript += "\n" + fixture["post_call_tail"]
    pre = run.get("pre_call", {})
    yield "pre_call", scored_row(
        run, pre, grade_checks(rubric["pre_call"], {"status": pre.get("status"), "response": pre.get("response", {})}),
        "pre_call", run.get("document_processing_to_result_ms"),
    )
    for index, turn in enumerate(turns):
        records = run.get("live_call", [])
        live = records[index] if index < len(records) else {"error": "dropped_without_prepared_session"}
        reply = live.get("response", {}).get("reply")
        facts, formatting = score(turn, reply)
        words = len(reply.split()) if reply and reply.strip() != "None" else 0
        passed = facts and formatting and words <= 12 and live.get("session_continued", False)
        candidate = turn["transcript"].splitlines()[-1].split("Candidate: ", 1)[-1]
        cue = ("unfinished" if candidate.endswith(("...", "…")) else
               "question" if candidate.endswith("?") else
               "request" if candidate.casefold().startswith("please ") else
               "silence" if turn["expect"] == "None" else "other")
        yield "live_call", scored_row(
            run, live, [{"name": turn["name"], "passed": passed}],
            "live_call", live.get("latency_ms"),
            turn=index + 1, cue=cue, expected=turn["expect"], reply=reply, words=words,
            facts_pass=facts, formatting_pass=formatting, continuity_pass=live.get("session_continued", False),
        )
    post = run.get("post_call", {})
    output = post.get("response", {})
    checks = grade_checks(rubric["post_call"], {"status": post.get("status"), "response": output})
    try:
        grounded = response_available("post_call", post) and ground_handoff(output, transcript)
    except (KeyError, TypeError, ValueError):
        grounded = False
    checks.append({"name": "Verifiable handoff evidence", "passed": grounded})
    yield "post_call", scored_row(run, post, checks, "post_call", run.get("end_of_call_to_result_ms"))


def holdout_claims(key, run):
    case = key["case_key"][run["case"]]
    claims = {item["id"]: item for item in key["family_claims"][case["family"]]}
    for section in ("overrides", "additional"):
        claims.update((item["id"], item) for item in case.get(section, []))
    track = None
    if "tracks" in case:
        provenance = run["extraction_provenance"]
        source = "resume" if "rasterized" in case["change"] else "job_listing"
        pages = provenance[source]
        track = "no_usable_ocr" if pages["native_empty_pages"] and pages["ocr"] == "off" else "usable_ocr"
        for section in ("overrides", "additional"):
            claims.update((item["id"], item) for item in case["tracks"][track].get(section, []))
    return case, list(claims.values()), track


def score_pre_call(data, key, judgments):
    rows = []
    for run in data["runs"]:
        case, claims, track = holdout_claims(key, run)
        adjudication = judgments["cases"][run["case"]]
        round_key = str(run["round"])
        misses = adjudication.get("both", {}) | adjudication.get(round_key, {})
        expected_ids = {claim["id"] for claim in claims}
        if not misses.keys() <= expected_ids:
            raise ValueError(f"Unknown claim for {run['case']}: {misses.keys() - expected_ids}")
        checks = [
            {"name": claim["id"], "passed": claim["id"] not in misses, "reason": misses.get(claim["id"])}
            for claim in claims
        ]
        row = scored_row(
            run, run["pre_call"], checks, "pre_call", run.get("document_processing_to_result_ms"),
            family=case["family"], case_change=case["change"], ocr_track=track,
            critical=adjudication.get("critical", {}).get(round_key, []),
        )
        rows.append(row)
    metrics = stage_metrics("pre_call", rows)
    metrics["failure_types"] = {
        case_id: {
            "description": run_rows[0]["case_change"],
            "accuracy_primary": rate(run_rows[0]["checks"]),
            "timing": timings([(row["gate_ms"], row["usable"]) for row in run_rows]),
        } for case_id in sorted({row["case"] for row in rows})
        if (run_rows := [row for row in rows if row["case"] == case_id])
    }
    metrics["extraction"] = timings([(run.get("extraction_ms"), "extraction_error" not in run) for run in data["runs"]])
    metrics["initialization"] = timings([
        (run.get("preparation", {}).get("latency_ms"), run.get("preparation", {}).get("session_header_matches_body"))
        for run in data["runs"]
    ])
    metrics["live_ready"] = timings([
        (run.get("document_processing_to_live_ready_ms"), run.get("preparation", {}).get("session_header_matches_body"))
        for run in data["runs"]
    ])
    return {"pre_call": metrics}, {"pre_call": rows}


def score_audio(data, fixture, rubric, *, word_cap=12):
    expected = [turn for turn in fixture["turns"] if turn["trigger"] == "automatic"]
    if rubric and "live_call" in rubric:
        expected = [turn | check for turn, check in zip(expected, rubric["live_call"], strict=True)]
    records = []
    for run in data["runs"]:
        for result in run["live_call"]:
            expected_turn = expected[result["turn"] - 1]
            reply = result.get("response", {}).get("reply")
            facts, formatting = score(expected_turn, reply)
            words = len(reply.split()) if reply and reply.strip() != "None" else 0
            premature = result.get("premature_suggestion_visible", False)
            continuity = result.get("session_continued", False)
            passed = facts and formatting and (word_cap is None or words <= word_cap) and continuity and not premature
            records.append(scored_row(
                {"case": data["case"], "round": run["round"], "phase": "cold" if run["round"] == 1 else "warm"},
                result, [{"name": expected_turn["name"], "passed": passed}], "live_call",
                result.get("speech_end_to_display_ready_ms"),
                turn=result["turn"], words=words, reply=reply, expected=expected_turn["expect"],
                facts_pass=facts, formatting_pass=formatting, continuity_pass=continuity,
                premature_suggestion_visible=premature, scheduled_segments=len(result.get("segments", [])),
                api_segment_attempts=sum("latency_ms" in seg for seg in result.get("segments", [])),
                **{key: value for key, value in result.items() if key.endswith("_ms") and key != "latency_ms"},
            ))
    return records


def audio_metrics(records):
    metrics = stage_metrics("live_call", records, full_live_timing=True)
    metrics["latency_scope"] = "reference audio caller"
    if any(row.get("scheduled_segments", 0) for row in records):
        metrics["scheduled_segments"] = sum(row.get("scheduled_segments", 0) for row in records)
        metrics["api_segment_attempts"] = sum(row.get("api_segment_attempts", 0) for row in records)
        metrics["candidate_turns_with_multiple_segments"] = sum(row.get("scheduled_segments", 0) > 1 for row in records)
        metrics["candidate_turns_with_premature_suggestion"] = sum(
            bool(row.get("premature_suggestion_visible")) for row in records
        )
    for dimension in ("speech_end_to_trigger", "transcription_finalization", "vad_trigger_to_display_ready",
                      "dispatch_parse_delivery", "dispatch_queue", "transcript_finalize_to_dispatch",
                      "transcript_finalize_to_display_ready", "asr_started_before_trigger"):
        values = [(row[f"{dimension}_ms"], True) for row in records if f"{dimension}_ms" in row]
        if values:
            metrics[dimension] = timings(values)
    metrics["reference_no_asr_lower_bound"] = timings([
        (row["speech_end_to_trigger_ms"] + row["latency_ms"], row["usable"])
        for row in records if "speech_end_to_trigger_ms" in row and row["latency_ms"] is not None
    ])
    return metrics


def add_turn_breakdown(live_metrics, live_rows):
    live_metrics["by_turn_type"] = {
        cue: {
            "accuracy_primary": rate([check for row in cue_rows if row["round"] == 1 for check in row["checks"]]),
            "api_timing": timings([(row["latency_ms"], row["usable"]) for row in cue_rows]),
            "status_counts": status_counts(cue_rows),
        } for cue in sorted({row["cue"] for row in live_rows})
        if (cue_rows := [row for row in live_rows if row["cue"] == cue])
    }
    live_metrics["by_session_position"] = {
        position: timings([(row["latency_ms"], row["usable"]) for row in live_rows if (row["turn"] == 1) == first])
        for position, first in (("first", True), ("following", False))
    }


def apply_review(row, review):
    overrides = review.get("checks", {})
    names = {item["name"] for item in row["checks"]}
    if not overrides.keys() <= names:
        raise ValueError(f"Review references an unknown check in {row['case']}: {overrides.keys() - names}")
    for check in row["checks"]:
        if override := overrides.get(check["name"]):
            check.update(override)
            check["passed"] = check["passed"] and row["usable"]
    if review.get("critical"):
        row["critical"] = review["critical"]


def workflow_metrics(data, args):
    rows = {stage: [] for stage in GATES}
    review = read_json(args.judgments) if args.judgments else {}
    if review and review["capture_sha256"] != sha256(args.capture[0]):
        raise ValueError("Adjudications do not match this capture hash.")
    for run in data["runs"]:
        directory = args.fixtures / run["case"]
        rubric_directory = args.rubrics / run["case"] if args.rubrics else directory
        fixture = read_json(directory / "replay.json")
        rubric = read_json(rubric_directory / "workflow-checks.json")
        reviewed = review.get("cases", {}).get(run["case"], {}).get(str(run["round"]), {})
        for stage, row in workflow_rows(run, fixture, rubric):
            stage_review = reviewed.get(stage, {})
            if stage == "live_call":
                stage_review = stage_review.get(str(row["turn"]), {})
            apply_review(row, stage_review)
            row["case_type"] = rubric.get("failure_type", run["case"])
            rows[stage].append(row)
    metrics = {stage: stage_metrics(stage, items) for stage, items in rows.items()}
    add_turn_breakdown(metrics["live_call"], rows["live_call"])
    for stage, stage_rows in rows.items():
        metrics[stage]["by_case_type"] = {
            kind: stage_metrics(stage, [row for row in stage_rows if row["case_type"] == kind])
            for kind in sorted({row["case_type"] for row in stage_rows})
        }
    metrics["pre_call"]["extraction"] = timings([
        (run.get("extraction_ms"), "extraction_error" not in run) for run in data["runs"]
    ])
    for name, key in (("initialization", "latency_ms"), ("live_ready", "document_processing_to_live_ready_ms")):
        metrics["pre_call"][name] = timings([
            (
                run.get("preparation", {}).get(key) if name == "initialization" else run.get(key),
                run.get("preparation", {}).get("session_header_matches_body", False),
            ) for run in data["runs"]
        ])
    return metrics, rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", type=Path, action="append", required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--fixtures", type=Path)
    mode.add_argument("--answer-key", type=Path)
    mode.add_argument("--audio-fixture", type=Path)
    parser.add_argument("--rubrics", type=Path)
    parser.add_argument("--judgments", type=Path)
    parser.add_argument("--brevity-separate", action="store_true", help="Record audio reply lengths without applying the legacy cap.")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    captures = [read_json(path) for path in args.capture]
    if any(
        data["state"] != "complete" or len(data["runs"]) != data.get("planned_case_runs", len(data["runs"]))
        for data in captures
    ):
        parser.error("Finish raw capture before grading.")
    if not args.audio_fixture and len(captures) != 1:
        parser.error("Score one non-audio capture at a time.")
    data = captures[0]
    if args.answer_key:
        if not args.judgments:
            parser.error("Supply source adjudications for the exact captured responses.")
        judgments = read_json(args.judgments)
        if judgments["capture_sha256"] != sha256(args.capture[0]):
            parser.error("Adjudications do not match this capture hash.")
        metrics, rows = score_pre_call(data, read_json(args.answer_key), judgments)
    elif args.audio_fixture:
        audio_rows = []
        review = read_json(args.judgments) if args.judgments else {}
        for path, data in zip(args.capture, captures, strict=True):
            if review and review["capture_sha256"][data["case"]] != sha256(path):
                parser.error(f"Audio adjudications do not match the capture for {data['case']}.")
            rubric_file = args.rubrics / data["case"] / "workflow-checks.json" if args.rubrics else None
            fixture = args.audio_fixture
            if fixture.is_dir():
                fixture = fixture / data["case"] / "replay.json"
            if sha256(fixture) != data["replay_sha256"]:
                parser.error(f"Audio fixture hash differs for {data['case']}.")
            case_rows = score_audio(
                data, read_json(fixture), read_json(rubric_file) if rubric_file else None,
                word_cap=None if args.brevity_separate else 12,
            )
            case_review = review.get("cases", {}).get(data["case"], {})
            for row in case_rows:
                turn_review = case_review.get(str(row["round"]), {}).get(str(row["turn"]), {})
                apply_review(row, turn_review)
            audio_rows.extend(case_rows)
        metrics, rows = {"live_call": audio_metrics(audio_rows)}, {"live_call": audio_rows}
    else:
        metrics, rows = workflow_metrics(data, args)
    data = {"captures": [str(path) for path in args.capture], "metrics": metrics, "rows": rows}
    args.output.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({stage: {
        "accuracy": metric["accuracy_primary"],
        "p50_ms": metric["timing"]["p50_ms"], "p95_ms": metric["timing"]["p95_ms"],
        "scope": metric["latency_scope"], "gate": metric["gate"],
    } for stage, metric in metrics.items()}, indent=2))


if __name__ == "__main__":
    main()
