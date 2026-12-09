"""Compare Whisper encoder windows on the same synthetic clips without calling MedFlow."""

import argparse
import json
from functools import lru_cache
from math import ceil
from pathlib import Path
from time import perf_counter_ns

from faster_whisper import WhisperModel

from recruiter_release_audio import LINE, RATE, short_window_decoder, synthesize
from recruiter_release_capture import read_json, sha256
from recruiter_release_score import timings


def candidate_clips(root, families):
    for family in families:
        path = root / family / "replay.json"
        fixture_hash = sha256(path)
        turns = [turn for turn in read_json(path)["turns"] if turn["trigger"] == "automatic"]
        candidate = [LINE.fullmatch(turn["transcript"].splitlines()[-1]).groups() for turn in turns]
        for index, (line, samples) in enumerate(zip(candidate, synthesize(candidate), strict=True), 1):
            yield family, index, fixture_hash, line[-1], samples


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixtures", type=Path, required=True)
    parser.add_argument("--families", nargs="+", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--window-seconds", type=int, default=12)
    parser.add_argument("--minimum-seconds", type=int, nargs="+", default=[4, 6, 8])
    parser.add_argument("--cpu-threads", type=int, default=8)
    parser.add_argument("--beam-size", type=int, default=3)
    args = parser.parse_args()
    if args.output.exists() or not all(2 <= n < args.window_seconds < 30 for n in args.minimum_seconds):
        parser.error("Use a fresh output path and adaptive minima below the fixed window.")

    profiles = [args.window_seconds, *sorted(set(args.minimum_seconds))]
    clips = list(candidate_clips(args.fixtures, args.families))
    if not clips:
        parser.error("No automatic candidate turns were found.")
    model = WhisperModel("tiny.en", device="cpu", compute_type="int8", cpu_threads=args.cpu_threads)

    @lru_cache(maxsize=None)
    def decoder(seconds):
        return short_window_decoder(model, args.beam_size, seconds)

    decoder(args.window_seconds)(clips[0][-1])
    rows = []
    for clip_index, (family, number, fixture_hash, intended, samples) in enumerate(clips):
        required = ceil((len(samples) + 3 * RATE // 10) / RATE)
        results = {}
        offset = clip_index % len(profiles)
        for minimum in profiles[offset:] + profiles[:offset]:
            seconds = min(args.window_seconds, max(minimum, required))
            started = perf_counter_ns()
            transcript = decoder(seconds)(samples)
            results[minimum] = {"window_seconds": seconds, "text": transcript,
                                "decode_ms": (perf_counter_ns() - started) / 1_000_000}
        fixed = results[args.window_seconds]["text"].strip().casefold()
        for result in results.values():
            result["matches_fixed"] = result["text"].strip().casefold() == fixed
        rows.append({"family": family, "turn": number, "fixture_sha256": fixture_hash,
                     "duration_ms": len(samples) * 1_000 / RATE, "intended": intended, "results": results})
    stats = {
        p: {"timing": timings([(row["results"][p]["decode_ms"], True) for row in rows]),
            "matching_fixed_transcripts": sum(row["results"][p]["matches_fixed"] for row in rows)}
        for p in profiles
    }
    capture = {"scope": "Offline decoding from complete synthetic utterances. No VAD, HTTP, or display timing.",
               "fixed_window": args.window_seconds, "model": "tiny.en", "cpu_threads": args.cpu_threads,
               "beam_size": args.beam_size, "clips": len(clips), "profiles": stats, "rows": rows}
    args.output.write_text(json.dumps(capture, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(stats, indent=2))


if __name__ == "__main__":
    main()
