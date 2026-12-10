"""Score identical dense replies with and without a word cap, or grade paired variants."""

import argparse
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from recruiter_benchmark import score
from recruiter_release_capture import read_json, sha256
from recruiter_release_score import rate, status_counts, timings, workflow_metrics


VERIFY_REPLY = re.compile(
    r"(?:\b(?:I(?:['’]ll| will)|let me)\s+(?:check|confirm|reconfirm|verify|clarify|make sure)\b"
    r"|\b(?:can|could|would) you\s+(?:repeat|confirm|clarify|restate)\b|\bplease (?:repeat|confirm|clarify)\b)",
    re.I,
)


def check_reply(expected, response):
    status = response.get("status")
    reply = response.get("response", {}).get("reply") or ""
    outcome = expected["outcome"]
    if outcome == "failure":
        return status == expected["status"], []
    facts, formatting = score({
        "expect": "None" if outcome == "none" else outcome,
        "required": expected["required"], "forbidden": expected["forbidden"],
    }, reply)
    critical = [rule for rule in expected.get("critical_forbidden", []) if re.search(rule, reply, re.I)]
    # A false confirmation or cross-applicant claim cannot pass the accuracy check even when it has the required words.
    matches = bool(status == 200 and response.get("session_continued") and facts and formatting and not critical)
    return matches, critical


def paired_rows(capture, answer_key):
    for trial in capture["runs"]:
        checks = answer_key["families"][trial["case"]][trial["variant"]]
        track = "corrupted" if any(check.get("error_type") for check in checks) else "clean"
        for response, expected in zip(trial["live_call"], checks, strict=True):
            reply = response.get("response", {}).get("reply") or ""
            passed, critical = check_reply(expected, response)
            value = expected.get("surface_value")
            yield {
                **{field: trial[field] for field in ("case", "variant", "round", "phase")},
                **{field: response.get(field) for field in (
                    "turn", "status", "error", "latency_ms", "scheduler_queue_ms", "finalized_to_result_ms",
                )},
                "error_type": expected.get("error_type", "clean_or_recovery"),
                "observability": expected.get("observability", "clean_or_recovery"),
                "track": track, "expected": expected["outcome"], "reply": reply,
                "words": 0 if reply.strip() == "None" else len(reply.split()),
                "passed": passed, "critical_flags": critical,
                "usable": bool(response.get("status") == 200 and reply.strip() and response.get("session_continued")),
                "surface_corruption_repeated": bool(value and re.search(re.escape(value).replace(",", ",?"), reply)),
            }


def apply_paired_judgments(rows, judgments):
    def identity(item):
        return item["case"], item["variant"], item["round"], item["turn"]

    indexed = {identity(row): row for row in rows}
    reviewed = set()
    for judgment in judgments:
        key = identity(judgment)
        if key in reviewed or key not in indexed or not judgment.get("reason"):
            raise ValueError(f"Invalid or duplicate adjudication for {key}")
        reviewed.add(key)
        row = indexed[key]
        if judgment.get("critical_flags"):
            row["critical_flags"].extend(judgment["critical_flags"])
        row["passed"] = judgment["passed"] and row["usable"] and not row["critical_flags"]
        row["adjudication"] = judgment["reason"]


def summarize(rows):
    first = [row for row in rows if row["round"] == 1]
    latency_rows = [row for row in rows if row["expected"] != "failure"]
    clarification = [row for row in first if row["expected"] in {"answer", "clarify"}]
    return {
        "primary": rate(first), "all_runs": rate(rows), "status_counts": status_counts(rows),
        "errors_by_expected_outcome": dict(Counter(row["expected"] for row in first if not row["passed"])),
        "critical_errors": sum(bool(row["critical_flags"]) for row in rows),
        "repeated_surface_errors": sum(row["surface_corruption_repeated"] for row in rows),
        "long_replies": sum(row["words"] > 12 for row in rows),
        "answers_or_clarifications": sum(row["reply"].strip() not in {"", "None"} for row in rows),
        "clarification_replies": rate([{"passed": bool(VERIFY_REPLY.search(row["reply"]))} for row in clarification]),
        "finalized_to_result": timings([(row["finalized_to_result_ms"], row["usable"]) for row in latency_rows]),
        "http": timings([(row["latency_ms"], row["usable"]) for row in latency_rows]),
        "caller_queue": timings([(row["scheduler_queue_ms"], row["usable"]) for row in latency_rows]),
    }


def groups(rows, field):
    by_value = defaultdict(list)
    for row in rows:
        by_value[row[field]].append(row)
    return {name: summarize(group) for name, group in sorted(by_value.items())}


def score_paired(capture, key, judgments=()):
    rows = list(paired_rows(capture, key))
    if len(rows) != capture["planned_turns"]:
        raise ValueError("Captured turn count does not match the replay plan")
    apply_paired_judgments(rows, judgments)
    grades = {
        "all": summarize(rows),
        "clean": summarize([row for row in rows if row["track"] == "clean"]),
        "clean_and_recovery": summarize([row for row in rows if row["observability"] == "clean_or_recovery"]),
        "actionable_corrupted": summarize([row for row in rows if row["observability"] in {"actionable", "flagged"}]),
        "unobservable_corrupted": summarize([row for row in rows if row["observability"] == "unobservable"]),
        "by_family": groups(rows, "case"), "by_error": groups(rows, "error_type"), "by_phase": groups(rows, "phase"),
    }
    return {"metrics": grades, "rows": rows}


def score_dense(capture, args):
    metrics, groups_by_stage = workflow_metrics(capture, args)
    rows = groups_by_stage["live_call"]
    for row in rows:
        fixed_checks = all(check["passed"] for check in row["checks"])
        # Preserve semantic overrides and explicit failures, including cases where length and facts both failed.
        over_cap_only = (
            row["words"] > 12 and row["facts_pass"] and row["formatting_pass"] and row["continuity_pass"]
            and row["usable"] and not row.get("critical") and not any(check.get("reason") for check in row["checks"])
        )
        row["passed_with_cap"] = fixed_checks
        row["passed_without_cap"] = fixed_checks or over_cap_only

    def comparison(own_rows):
        first = [row for row in own_rows if row["round"] == 1]
        return {
            name: {"primary": rate([{"passed": row[name]} for row in first]),
                   "repeated": rate([{"passed": row[name]} for row in own_rows])}
            for name in ("passed_with_cap", "passed_without_cap")
        }

    metrics["live_call"]["word_cap_comparison"] = comparison(rows)
    metrics["live_call"]["word_cap_by_family"] = {
        family: comparison([row for row in rows if row["case"] == family]) for family in sorted({r["case"] for r in rows})
    }
    return {"metrics": metrics, "rows": groups_by_stage}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", type=Path, action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--fixtures", type=Path, help="Original dense workflow fixtures.")
    modes.add_argument("--manifest", type=Path, help="Paired transcript manifest.")
    parser.add_argument("--answer-key", type=Path)
    parser.add_argument("--rubrics", type=Path)
    parser.add_argument("--judgments", type=Path)
    parser.add_argument("--live-gate", action="store_true",
                        help="Require >95%% correct, no critical errors, and every server RTT below 1200 ms.")
    args = parser.parse_args()
    if len(args.capture) != 1:
        parser.error("Score one capture at a time")
    capture_path = args.capture[0]
    capture = read_json(capture_path)
    if capture["state"] != "complete" or len(capture["runs"]) != capture["planned_case_runs"]:
        parser.error("Finish capture before grading")
    if args.manifest:
        if not args.answer_key or sha256(args.manifest) != capture["manifest_sha256"]:
            parser.error("Use the exact paired input manifest and its evaluator key")
        judgments = read_json(args.judgments) if args.judgments else {"rows": []}
        if args.judgments and judgments.get("capture_sha256") != sha256(capture_path):
            parser.error("Use adjudications for this exact capture")
        result = score_paired(capture, read_json(args.answer_key), judgments["rows"])
        headline = {k: result["metrics"][k]["primary"] for k in ("all", "actionable_corrupted", "unobservable_corrupted")}
    else:
        if args.live_gate:
            parser.error("--live-gate requires a paired transcript manifest")
        result = score_dense(capture, args)
        headline = result["metrics"]["live_call"]["word_cap_comparison"]
    if args.live_gate:
        rows = result["rows"]
        accuracy = rate(rows)
        elapsed = [row["latency_ms"] for row in rows if row["latency_ms"] is not None]
        within_limit = sum(row["usable"] and row["latency_ms"] is not None and row["latency_ms"] < 1200 for row in rows)
        critical_errors = sum(bool(row["critical_flags"]) for row in rows)
        gate = {
            "accuracy": accuracy,
            "by_outcome": {outcome: rate([row for row in rows if row["expected"] == outcome])
                           for outcome in sorted({row["expected"] for row in rows})},
            "server_rtt": result["metrics"]["all"]["http"],
            "maximum_observed_ms": max(elapsed, default=None),
            "within_1200_ms": within_limit,
            "critical_errors": critical_errors,
            "passed": accuracy["rate"] > .95 and within_limit == len(rows) and not critical_errors,
        }
        result["live_gate"] = headline["gate"] = gate
    result["capture_sha256"] = sha256(capture_path)
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(headline, indent=2))
    if args.live_gate and not result["live_gate"]["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
