"""Generate a replay manifest from actual whisper.cpp decoding of both synthetic speakers."""

import argparse
from base64 import b64decode
import json
import os
from pathlib import Path
import subprocess

from medflow.live_transcription import transcribe, whisper_server
from recruiter_live_resilience_capture import UNCERTAINTY_FIELDS, write_capture
from recruiter_release_capture import read_json, sha256


REPO = Path(__file__).resolve().parents[1]


def synthesize(lines):
    script = REPO / "scripts" / "recruiter_replay_speech.ps1"
    clips = [{"speaker": speaker, "text": text} for speaker, text in lines]
    output = subprocess.run(
        ["powershell.exe", "-NoProfile", "-File", str(script)],
        input=json.dumps(clips).encode(), capture_output=True, check=True,
    ).stdout
    for clip in output.splitlines():
        pcm = b64decode(clip, validate=True)
        if not pcm or len(pcm) % 2:
            raise ValueError("The speech generator returned invalid 16-bit PCM.")
        yield pcm


def split_line(line):
    timestamp, labeled = line.split("] ", 1)
    speaker, words = labeled.split(": ", 1)
    if speaker not in {"Recruiter", "Candidate"}:
        raise ValueError(f"Unknown speaker {speaker!r}")
    return timestamp + "]", speaker, words


def main():
    install = Path(os.environ.get("LOCALAPPDATA", "")) / "MedFlow" / "whisper.cpp"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--whisper-server", type=Path, default=install / "bin/Release/whisper-server.exe")
    parser.add_argument("--model", type=Path, default=install / "models/ggml-base.en-q8_0.bin")
    parser.add_argument("--threads", type=int, default=4)
    args = parser.parse_args()
    if args.output.exists() or args.threads < 1:
        parser.error("Use a fresh output path and at least one decoding thread.")

    source = read_json(args.manifest)
    source_root = args.manifest.resolve().parent
    documents = {str(source_root / relative): digest for relative, digest in source["document_sha256"].items()}
    if any(sha256(Path(path)) != digest for path, digest in documents.items()):
        parser.error("The source documents do not match the manifest hashes.")
    families = []
    cached_clips = {}
    for family in source["families"]:
        variants = [variant for variant in family["variants"] if variant["id"] == "spoken-reference"]
        if not variants:
            continue
        copied = {"id": family["id"], "variants": variants,
                  "documents": {field: str(source_root / path) for field, path in family["documents"].items()}}
        families.append(copied)
        for variant in variants:
            for turn in variant["turns"]:
                for line in turn["transcript"].splitlines():
                    _, speaker, words = split_line(line)
                    cached_clips[speaker, words] = ""
    if not cached_clips:
        parser.error("No spoken-reference turns in the input manifest.")

    with whisper_server(args.whisper_server.resolve(), args.model.resolve(), "en", args.threads) as client:
        for key, audio in zip(cached_clips, synthesize(list(cached_clips)), strict=True):
            cached_clips[key] = transcribe(client, audio)

    decodes = []
    flags_for = dict(zip(("Candidate", "Recruiter"), UNCERTAINTY_FIELDS, strict=True))
    for family in families:
        for variant in family["variants"]:
            for index, turn in enumerate(variant["turns"], 1):
                decoded = []
                for line in turn["transcript"].splitlines():
                    timestamp, speaker, spoken = split_line(line)
                    text = cached_clips[speaker, spoken]
                    if not text:
                        turn[flags_for[speaker]] = True
                    decoded.append(f"{timestamp} {speaker}: {text or '[inaudible]'}")
                    decodes.append({"family": family["id"], "turn": index, "speaker": speaker,
                                    "spoken": spoken, "decoded": text})
                turn["transcript"] = "\n".join(decoded)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    write_capture(args.output, {
        "version": source["version"], "families": families, "document_sha256": documents,
        "asr": {"model": args.model.name, "reference_sha256": sha256(args.manifest), "lines": decodes},
    })
    print(f"Decoded {len(cached_clips)} unique clips for {len(decodes)} speaker lines.")


if __name__ == "__main__":
    main()
