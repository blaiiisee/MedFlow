"""Measure real two-channel Whisper finalization on a noisy sample from each suite."""

import argparse
import os
from pathlib import Path

from benchmark_whisper_audio import PROFILES, mix, realtime, score
from medflow.live_transcription import STAFFING_PROFILE, whisper_server
from recruiter_live_resilience_capture import write_capture
from recruiter_release_capture import read_json, sha256
from recruiter_transcription_workflow import PACKETS
from recruiter_whisper_cpp_replay import split_line


SAMPLES = {
    "v1": "access-interview",
    "v2-tenure-dates": "intake-supervisor",
    "v3-scope-credentials": "records-credential",
    "v4-numbers-authority": "regional-pay",
    "v5-context-recovery": "release-handoff",
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--suite", choices=SAMPLES, action="append")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a fresh output file.")
    install = Path(os.environ["LOCALAPPDATA"]) / "MedFlow/whisper.cpp"
    model = install / "models/ggml-base.en-q8_0.bin"
    server = install / "bin/Release/whisper-server.exe"
    profile = PROFILES[STAFFING_PROFILE]
    capture = {
        "profile": STAFFING_PROFILE, "model": model.name, "model_sha256": sha256(model),
        "boundary": "Independent synthetic audio speech end to finalized Whisper text. "
                    "Uses the Windows helper capture queues, resampler, VAD and Whisper with real-time PCM. "
                    "Excludes physical devices, Meet, model suggestion inference and desktop display.",
        "cases": [], "complete": False,
    }
    with whisper_server(server, model, "en", profile.threads) as client:
        for index, suite in enumerate(args.suite or SAMPLES, 1):
            name = SAMPLES[suite]
            manifest = PACKETS / suite / "packets.json"
            family = next(family for family in read_json(manifest)["families"] if family["id"] == name)
            clean = next(variant for variant in family["variants"] if variant["id"] == "spoken-reference")
            dialogue = []
            origins = []
            gaps = []
            for turn_number, turn in enumerate(clean["turns"], 1):
                for line_number, line in enumerate(turn["transcript"].splitlines(), 1):
                    stamp, role, words = split_line(line)
                    source = "System" if role == "Candidate" else "Microphone"
                    dialogue.append((source, words))
                    origins.append({"turn": turn_number, "line": line_number, "stamp": stamp})
                    interleaved = len(dialogue) > 1 and dialogue[-2][0] != source
                    gaps.append(-140 if interleaved and len(dialogue) % 5 == 0 else 820)
            pcm, references = mix(dialogue, seed=1650 + index, gap_ms=gaps)
            events = realtime(client, pcm, references, profile, production=True, profile_name=STAFFING_PROFILE)
            for ref, origin in zip(references, origins, strict=True):
                ref.update(origin)
            capture["cases"].append({"suite": suite, "family": name, "manifest_sha256": sha256(manifest),
                                     "events": events, "references": references,
                                     "channels": score(references, events, profile)})
            args.output.parent.mkdir(parents=True, exist_ok=True)
            write_capture(args.output, capture)
            print(f"{suite} {name}: {len(events)} finalized audio segments", flush=True)
    capture["complete"] = True
    write_capture(args.output, capture)


if __name__ == "__main__":
    main()
