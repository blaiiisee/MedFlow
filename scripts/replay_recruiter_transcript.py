"""Replay a saved synthetic screen in order, using the desktop live HTTP contract."""

import argparse
import json
import re
from math import ceil
from pathlib import Path

from recruiter_benchmark import ROOT, serve_medflow
from recruiter_release_capture import document_payload, request


def candidate_turns(text):
    """Preserve the original recognition errors. Never include future dialogue."""
    pending = []
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        match = re.fullmatch(r"\[\d\d:\d\d:\d\d\] (Recruiter|Candidate): .+", line)
        if not match:
            raise ValueError(f"Expected a timestamped speaker on line {number}")
        pending.append(line)
        if match[1] == "Candidate":
            yield "\n".join(pending)
            pending.clear()


def replay(client, documents, turns):
    accepted = []
    session = None
    for position, transcript in enumerate(turns, 1):
        if not session:
            prepared, session = request(client, "/recruitment/prepare-ai-tool", {
                **documents, "accepted_turns": accepted,
            })
            if not session or prepared["status"] != 200:
                raise RuntimeError(f"Preparation failed before turn {position}")
            number = 1
        response, updated = request(client, "/recruitment/live-call/inference", {
            "session_id": session, "turn_id": number, "reasoning_effort": "none",
            "prefer_document_answers": True, "transcript": transcript,
        })
        reply = (response.get("response", {}).get("reply") or "").strip()
        if response["status"] == 200 and updated and reply:
            session = updated
            number += 1
            accepted.append({"transcript": transcript})
            outcome = "silent" if reply == "None" else "shown"
        else:
            session = None
            outcome = "error"
        yield {"turn": position, "ms": response["latency_ms"], "status": response["status"],
               "outcome": outcome, "reply": reply}


def summarize(rows):
    counts = {key: sum(row["outcome"] == key for row in rows) for key in ("shown", "silent", "error")}
    for name, group in (("all", rows), ("shown", [r for r in rows if r["outcome"] == "shown"])):
        timings = sorted(r["ms"] for r in group)
        counts[name + "_p95_ms"] = timings[ceil(.95 * len(timings)) - 1] if timings else None
        counts[name + "_at_or_above_1200_ms"] = sum(ms >= 1200 for ms in timings)
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("transcript", "resume", "listing", "playbook"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--show", action="store_true", help="Print replies for manual review")
    args = parser.parse_args()
    turns = list(candidate_turns(args.transcript.read_text(encoding="utf-8-sig")))
    if not turns:
        parser.error("No candidate turns found")
    documents = document_payload(Path.cwd(), {
        "resume": args.resume, "job_listing": args.listing, "recruitment_flow": args.playbook,
    })
    with serve_medflow(ROOT) as client:
        rows = list(replay(client, documents, turns))
    if args.show:
        for row in rows:
            print(json.dumps(row))
    print(json.dumps(summarize(rows)))
    if any(row["outcome"] == "error" for row in rows):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
