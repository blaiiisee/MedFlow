"""Replay paired recruiter transcript inputs without loading evaluator data."""

import argparse
import hashlib
import json
from pathlib import Path
from time import perf_counter_ns, sleep

from medflow.document_text import extract_pdf_pages
from recruiter_benchmark import ROOT, serve_medflow
from recruiter_release_capture import document_payload, elapsed_ms, read_json, request, sha256


LIVE_ENDPOINT = "/recruitment/live-call/inference"
UNCERTAINTY_FIELDS = ("transcript_uncertain", "recruiter_transcript_uncertain")


def write_capture(path, result):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for attempt in range(10):
        try:
            temporary.replace(path)
            return
        except PermissionError:
            if attempt == 9:
                raise
            sleep(.05 * (attempt + 1))


def run_variant(client, manifest_dir, family, variant, run, *, legacy, recover_session, save):
    documents = document_payload(manifest_dir, family["documents"], extractor=extract_pdf_pages)
    preparation, session = request(client, "/recruitment/prepare-ai-tool", documents)
    run["preparation"] = preparation
    save()
    next_turn = 1
    accepted_turns = []
    for index, turn in enumerate(variant["turns"], 1):
        started = perf_counter_ns()
        # Explicit allowlist. The manifest can carry replay metadata, but no evaluator data goes on the wire.
        payload = {"session_id": session, "transcript": turn["transcript"], "reasoning_effort": "none"}
        if not legacy:
            payload["turn_id"] = turn.get("turn_id", next_turn)
            payload.update({key: turn[key] for key in UNCERTAINTY_FIELDS if key in turn})
        dispatch_ms = elapsed_ms(started)
        if session:
            result, returned = request(client, LIVE_ENDPOINT, payload)
            if returned and result["status"] == 200:
                result["session_changed"] = returned != session
                session = returned
                if not legacy:
                    next_turn = max(next_turn, payload["turn_id"] + 1)
                if recover_session:
                    accepted_turns.append({
                        "transcript": payload["transcript"],
                        **{key: payload[key] for key in UNCERTAINTY_FIELDS if key in payload},
                    })
            total_ms = elapsed_ms(started)
        else:
            result = {"status": None, "latency_ms": None, "error": "dropped_without_prepared_session"}
            total_ms = None
        # Keep enough information to reproduce the caller timing and input without logging session identifiers.
        public_input = {key: value for key, value in payload.items() if key != "session_id"}
        run["live_call"].append({
            **result,
            "turn": index,
            "scheduler_queue_ms": dispatch_ms if total_ms is not None else None,
            "finalized_to_result_ms": total_ms,
            "request_fields": sorted(public_input),
            "input_sha256": hashlib.sha256(json.dumps(public_input, sort_keys=True).encode()).hexdigest(),
        })
        save()
        if recover_session and index < len(variant["turns"]) and result.get("status") in {502, 504}:
            # The failed turn remains in the score. Recover the session for the following turn, never replay the failed request.
            recovered, session = request(client, "/recruitment/prepare-ai-tool", {**documents, "accepted_turns": accepted_turns})
            run.setdefault("session_recoveries", []).append({
                "after_turn": index, "acknowledged_turns": len(accepted_turns), **recovered,
            })
            next_turn = 1
            save()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--source", type=Path, default=ROOT)
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--legacy", action="store_true", help="Send only fields available on the unchanged API.")
    parser.add_argument("--recover-session", action="store_true", help="Recover a timed-out session using only acknowledged turns.")
    parser.add_argument("--family", action="append")
    args = parser.parse_args()
    if args.rounds < 1 or args.output.exists():
        parser.error("Use a positive round count and a fresh output path.")
    if args.legacy and args.recover_session:
        parser.error("Recovery requires numbered live turns.")
    manifest = read_json(args.manifest)
    root = args.manifest.parent
    for relative_path, digest in manifest["document_sha256"].items():
        if sha256(root / relative_path) != digest:
            parser.error(f"Document hash mismatch: {relative_path}")
    variants = [
        (family, variant) for family in manifest["families"]
        if not args.family or family["id"] in args.family
        for variant in family["variants"]
    ]
    if not variants:
        parser.error("No variants selected.")
    keys = [(family["id"], variant["id"]) for family, variant in variants]
    if len(set(keys)) != len(keys) or any(not variant["turns"] for _, variant in variants):
        parser.error("Variant IDs must be unique within each family and include turns.")
    capture = {
        "state": "running", "schema_version": 1, "suite": str(args.manifest),
        "manifest_sha256": sha256(args.manifest), "legacy_request": args.legacy,
        "recover_session": args.recover_session,
        "planned_case_runs": len(variants) * args.rounds,
        "planned_turns": sum(len(variant["turns"]) for _, variant in variants) * args.rounds,
        "source_sha256": {
            path.name: sha256(path) for path in sorted((args.source / "src" / "medflow").iterdir())
            if path.suffix in {".py", ".md"}
        },
        "timing_scope": "Finalized transcript available to synchronous dispatch and parsed reply; no audio, VAD or ASR.",
        "runs": [],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)

    def save():
        write_capture(args.output, capture)

    def run(client, family, variant, repeat):
        trial = {
            "case": family["id"], "variant": variant["id"], "round": repeat,
            "phase": "cold" if repeat == 1 else "warm", "live_call": [],
        }
        capture["runs"].append(trial)
        run_variant(client, root, family, variant, trial, legacy=args.legacy, recover_session=args.recover_session, save=save)
        statuses = [result.get("status") for result in trial["live_call"]]
        print(f"{trial['case']} {trial['variant']} {repeat}: {statuses}", flush=True)

    save()
    for family, variant in variants:
        with serve_medflow(args.source.resolve()) as client:
            run(client, family, variant, 1)
    if args.rounds > 1:
        with serve_medflow(args.source.resolve()) as client:
            for repeat in range(2, args.rounds + 1):
                offset = (repeat - 1) % len(variants)
                for family, variant in variants[offset:] + variants[:offset]:
                    run(client, family, variant, repeat)
    capture["state"] = "complete"
    save()


if __name__ == "__main__":
    main()
