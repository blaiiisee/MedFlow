"""Compare reference VAD candidates on known speech clips without making API requests."""

import argparse
import json
from math import ceil
from pathlib import Path

import numpy as np
import webrtcvad

from medflow.audio_turns import PauseScheduler
from recruiter_audio_continuations import frame_has_speech
from recruiter_release_audio import LINE, RATE, synthesize
from recruiter_release_capture import read_json, sha256
from recruiter_release_score import timings


FRAME_MS = 10
VAD_PROFILES = [(220, None), (200, None), (180, None), (160, None)] + [
    (silence, floor) for floor in (-64, -58) for silence in (140, 160, 180, 200, 220)
]


def measure(audio, silence_ms, floor_dbfs):
    vad = webrtcvad.Vad(2)
    scheduler = PauseScheduler(ceil(silence_ms / FRAME_MS), None)
    step = RATE * FRAME_MS // 1_000
    padded = np.pad(audio, (0, RATE // 2))
    floor = 32768 * 10 ** (floor_dbfs / 20) if floor_dbfs is not None else None
    commits = []
    for start in range(0, len(padded) - step + 1, step):
        end = start + step
        if scheduler.observe(frame_has_speech(vad, padded[start:end], RATE, floor)) == "commit":
            commits.append(round((end - len(audio)) * 1_000 / RATE, 3))
    return commits


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixtures", type=Path, required=True)
    parser.add_argument("--families", nargs="+")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Use a fresh output path.")
    hashes, clips = {}, []
    for fixture in sorted(args.fixtures.glob("*/replay.json")):
        case = fixture.parent.name
        if args.families and case not in args.families:
            continue
        hashes[case] = sha256(fixture)
        numbered = []
        for index, turn in enumerate(read_json(fixture)["turns"], 1):
            if turn["trigger"] != "automatic":
                continue
            candidate = LINE.fullmatch(turn["transcript"].splitlines()[-1]).groups()
            numbered.append((index, candidate))
        encoded = synthesize([line for _, line in numbered])
        clips.extend((case, index, clip) for (index, _), clip in zip(numbered, encoded, strict=True))
    if not clips:
        parser.error("No reference clips selected.")
    profiles = []
    for silence, floor in VAD_PROFILES:
        rows = [{"case": case, "turn": turn, "commits_relative_to_speech_end_ms": measure(clip, silence, floor)}
                for case, turn, clip in clips]
        commits = [row["commits_relative_to_speech_end_ms"] for row in rows]
        metric = {
            "silence_ms": silence, "floor_dbfs": floor,
            "early_segments": sum(any(t < 0 for t in times) for times in commits),
            "no_committed_final_segment": sum(not times or times[-1] < 0 for times in commits),
            "multiple_segments": sum(len(times) > 1 for times in commits),
            "speech_end_to_last_trigger": timings([(times[-1] if times else None, bool(times and times[-1] >= 0))
                                                  for times in commits]),
        }
        profiles.append(metric | {"rows": rows})
        print(silence, floor, "early", metric["early_segments"], "missed", metric["no_committed_final_segment"],
              "p95", metric["speech_end_to_last_trigger"]["p95_ms"], flush=True)
    args.output.write_text(json.dumps({
        "scope": "Offline synthetic PCM and reference VAD only. No measured transcription, inference or delivery.",
        "fixture_hashes": hashes, "turns": len(clips), "profiles": profiles,
    }, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
