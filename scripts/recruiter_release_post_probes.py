"""Replay the focused post-call tuning transcripts against the configured backend."""

import argparse
import json
from pathlib import Path

from recruiter_benchmark import ROOT, serve_medflow
from recruiter_release_capture import read_json, request


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--source", type=Path, default=ROOT)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Use a fresh output file.")
    results = {}
    probes = read_json(args.inputs)
    with serve_medflow(args.source.resolve()) as client:
        for case, probe in probes.items():
            transcript = probe["transcript"]
            response, _ = request(client, "/recruitment/live-call/summary", {"transcript": transcript})
            results[case] = {"transcript": transcript, "result": response}
            print(f"{case}: {response['status']} at {response['latency_ms']} ms", flush=True)
    args.output.write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
