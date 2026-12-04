"""Compare VAD and ASR settings offline using earlier audio replays."""

import argparse
import json
from math import ceil
from pathlib import Path
from time import perf_counter_ns

import numpy as np
from faster_whisper import WhisperModel
from faster_whisper.vad import get_vad_model

from recruiter_release_audio import LINE, RATE, recognize, synthesize, vad_endpoint
from recruiter_release_capture import elapsed_ms, read_json, sha256
from recruiter_release_score import timings


def load_cases(captures, fixture_root, workflow):
    cases = []
    substituted = []
    transcript_ms = {
        (run["case"], run["round"], turn["turn"]): turn["latency_ms"]
        for run in workflow.get("runs", [])
        for turn in run.get("live_call", [])
        if turn["status"] == 200
    }
    for path in captures:
        capture = read_json(path)
        name = capture["case"]
        fixture_path = fixture_root / name / "replay.json"
        if capture["state"] != "complete" or sha256(fixture_path) != capture["replay_sha256"]:
            raise ValueError(f"Capture or fixture changed: {path}")
        if workflow and (
            workflow["state"] != "complete"
            or workflow["source_sha256"] != capture["source_sha256"]
            or workflow["fixture_sha256"].get(name) != capture["replay_sha256"]
        ):
            raise ValueError(f"Workflow and audio capture differ: {path}")
        lines_by_turn = [
            LINE.fullmatch(turn["transcript"].splitlines()[-1]).groups()
            for turn in read_json(fixture_path)["turns"]
            if turn["trigger"] == "automatic"
        ]
        turn_ids = sorted({turn["turn"] for run in capture["runs"] for turn in run["live_call"]})
        lines = [lines_by_turn[turn_id - 1] for turn_id in turn_ids]
        durations = {turn_id: [] for turn_id in turn_ids}
        for run in capture["runs"]:
            for turn in run["live_call"]:
                key = name, run["round"], turn["turn"]
                value = turn.get("latency_ms") if turn["status"] == 200 else None
                if turn.get("error") == "dropped_premature_vad" and key in transcript_ms:
                    value = transcript_ms[key]
                    substituted.append({"case": name, "round": key[1], "turn": key[2], "latency_ms": value})
                durations[key[2]].append(value)
        for turn_id, audio in zip(turn_ids, synthesize(lines), strict=True):
            cases.append((name, turn_id, audio, durations[turn_id]))
    return cases, substituted


def sweep_vad(cases, max_silence_ms):
    results = []
    for mode in range(4):
        for frame_ms in (10, 20, 30):
            for silence_ms in range(120, max_silence_ms + 1, 20):
                deltas = []
                paired = []
                for name, turn, audio, durations in cases:
                    clip = vad_endpoint(audio, silence_ms, lambda _: None, mode=mode, frame_ms=frame_ms)
                    delta = (len(clip) - len(audio)) * 1000 / RATE if clip is not None else None
                    deltas.append({"case": name, "turn": turn, "offset_ms": delta})
                    for duration in durations:
                        usable = delta is not None and delta >= 0 and duration is not None
                        paired.append((delta + duration if usable else None, usable))
                failures = sum(row["offset_ms"] is None or row["offset_ms"] < 0 for row in deltas)
                results.append({
                    "mode": mode, "frame_ms": frame_ms, "silence_ms": silence_ms,
                    "early_or_missing_endpoints": failures, "offsets": deltas,
                    "paired_without_asr_or_delivery": timings(paired),
                })
    return results


def silero_end(speech_probabilities, threshold, silence_frames):
    quiet = 0
    heard_speech = False
    for index, probability in enumerate(speech_probabilities, 1):
        if probability >= threshold:
            heard_speech = True
            quiet = 0
        elif heard_speech:
            quiet += 1
            if quiet >= silence_frames:
                return index
    return None


def sweep_silero(cases, max_silence_ms):
    model = get_vad_model()
    frame_samples = 512
    frame_ms = 1000 * frame_samples / RATE
    waveforms = []
    for name, turn, audio, durations in cases:
        tail = RATE + ceil(max_silence_ms * RATE / 1000)
        padding = tail + (-(len(audio) + tail) % frame_samples)
        samples = np.pad(audio, (0, padding)).astype(np.float32) / 32768
        probabilities = model(samples).ravel()
        if len(probabilities) != len(samples) // frame_samples:
            raise ValueError("Expected one speech probability per audio frame.")
        waveforms.append((name, turn, len(audio), durations, probabilities))
    results = []
    for threshold in (.3, .4, .5, .6, .7):
        for silence_frames in range(ceil(120 / frame_ms), ceil(max_silence_ms / frame_ms) + 1):
            deltas = []
            paired = []
            for name, turn, samples, durations, probabilities in waveforms:
                frame = silero_end(probabilities, threshold, silence_frames)
                delta = (frame * frame_samples - samples) * 1000 / RATE if frame is not None else None
                deltas.append({"case": name, "turn": turn, "offset_ms": delta})
                for duration in durations:
                    usable = delta is not None and delta >= 0 and duration is not None
                    paired.append((delta + duration if usable else None, usable))
            results.append({
                "threshold": threshold, "frame_ms": frame_ms, "silence_ms": frame_ms * silence_frames,
                "early_or_missing_endpoints": sum(row["offset_ms"] is None or row["offset_ms"] < 0 for row in deltas),
                "offsets": deltas, "paired_without_asr_or_delivery": timings(paired),
            })
    return results


def compare_asr(cases):
    # Fixed spread of lengths. Time all configurations on exactly the same waveforms.
    by_length = sorted(cases, key=lambda case: len(case[2]))
    selection = by_length[::max(1, len(by_length) // 8)]
    results = []
    for thread_count in (1, 2, 4, 8):
        start = perf_counter_ns()
        model = WhisperModel("tiny.en", device="cpu", compute_type="int8", cpu_threads=thread_count)
        load_ms = elapsed_ms(start)
        rows = []
        for round_ in range(1, 3):
            for name, turn, audio, _ in selection:
                start = perf_counter_ns()
                transcript = recognize(model, audio)
                rows.append({
                    "case": name, "turn": turn, "round": round_, "latency_ms": elapsed_ms(start),
                    "transcript": transcript,
                })
        results.append({
            "threads": thread_count, "model_load_ms": load_ms, "runs": rows,
            "timing": timings([(row["latency_ms"], bool(row["transcript"])) for row in rows]),
        })
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", type=Path, action="append", required=True)
    parser.add_argument("--fixture-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--skip-asr", action="store_true")
    parser.add_argument("--silero", action="store_true", help="Sweep bundled Silero probabilities alongside WebRTC.")
    parser.add_argument("--max-silence-ms", type=int, default=400)
    parser.add_argument("--workflow-capture", type=Path,
                        help="Use matched transcript HTTP times where an early trigger prevented an audio request.")
    args = parser.parse_args()
    if args.output.exists() or args.max_silence_ms < 120:
        parser.error("Use a fresh output file and a maximum silence of at least 120 ms.")
    workflow = read_json(args.workflow_capture) if args.workflow_capture else {}
    cases, substituted = load_cases(args.capture, args.fixture_root, workflow)
    report = {
        "scope": "Offline diagnostic on regenerated TTS. Historical per-turn API times are paired with "
                 "counterfactual endpoint offsets. These estimates exclude transcription finalization, "
                 "delivery, and any change in the API distribution. They do not score the release gate.",
        "capture_sha256": {str(path): sha256(path) for path in args.capture},
        "distinct_turns": len(cases),
        "transcript_http_substitutions": substituted,
        "vad": sweep_vad(cases, args.max_silence_ms),
    }
    if not args.skip_asr:
        report["asr"] = compare_asr(cases)
    if args.silero:
        report["silero"] = sweep_silero(cases, args.max_silence_ms)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
