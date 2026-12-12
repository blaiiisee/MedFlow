"""Measure end-of-speech to the actual WPF result on a synthetic call from each suite."""

import argparse
from collections import defaultdict
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

import httpx2

from benchmark_desktop_live_suggestions import build_harness
from benchmark_desktop_recruiter_workflow import BOOTSTRAP, OBSERVE, SCRIPTS, capture_desktop_call, revision
from benchmark_whisper_audio import mix
from recruiter_benchmark import ROOT, serve_medflow
from recruiter_desktop_fixtures import SCENARIOS, fixture, make_documents
from recruiter_desktop_ocr import replay_ocr
from recruiter_desktop_score import LINE, match_reference, readings
from recruiter_live_resilience_capture import write_capture
from recruiter_live_resilience_score import check_reply
from recruiter_release_capture import document_payload, read_json, sha256
from recruiter_release_score import rate
from recruiter_transcription_audio_probe import SAMPLES
from recruiter_transcription_workflow import CLOSING, EVALUATION_WORD_LIMIT, KEYS, LIVE_LIMIT_MS, PACKETS, check, live_limits
from recruiter_whisper_cpp_replay import split_line


def pdf_packet(folder, documents):
    from reportlab.lib.utils import simpleSplit
    from reportlab.pdfgen.canvas import Canvas

    files = {}
    for field, document in documents.items():
        path = folder / f"{field}.pdf"
        page = Canvas(str(path), invariant=1)
        text = page.beginText(54, 780)
        text.setFont("Helvetica", 12)
        text.setLeading(18)
        for line in document.splitlines():
            if line.startswith("[") and line.endswith("]"):
                continue
            for wrapped in simpleSplit(line, "Helvetica", 12, 490) or [""]:
                text.textLine(wrapped)
        page.drawText(text)
        page.save()
        files[field] = str(path)
    return files


def seed_audio(folder, variant, index):
    dialogue, labels, gaps = [], [], []
    turns = [turn["transcript"] for turn in variant["turns"]] + [CLOSING]
    for number, turn in enumerate(turns, 1):
        for line in turn.splitlines():
            _, speaker, words = split_line(line)
            source = "System" if speaker == "Candidate" else "Microphone"
            overlap = source == "System" and number % 4 == 0 and dialogue and dialogue[-1][0] == "Microphone"
            gaps.append(-90 if overlap else 900 if source == "System" and dialogue and dialogue[-1][0] == "Microphone"
                        else 2000)
            dialogue.append((source, words))
            labels.append(number if source == "System" and number <= len(variant["turns"]) else None)
    pcm, references = mix(dialogue, seed=2230 + index, gap_ms=gaps)
    for reference, number in zip(references, labels, strict=True):
        reference["turn"] = number
    for channel, frames in pcm.items():
        (folder / f"{channel}.pcm").write_bytes(frames)
    return references


def grade(call, expected):
    epoch = call["epoch_ms"]
    candidate = [ref for ref in call["references"] if ref["source"] == "System"]
    completions = {d["turn"]: d for d in call["desktop"] if d["kind"] == "completion"}
    lines = [(start, words) for start, _, role, words in readings(call) if role == "Candidate"]
    cursor = 0
    by_turn = defaultdict(list)
    extras = []
    for request in call["requests"]:
        if not request["path"].endswith("/inference"):
            continue
        transcript = request["transcript"].splitlines()
        last = LINE.fullmatch(transcript[-1]) if transcript else None
        match = next((i for i in range(cursor, len(lines)) if last and lines[i][1] == last[3]), None)
        if match is not None:
            cursor = match + 1
        ref = match_reference(candidate, lines[match][0], "System", last[3]) if match is not None else None
        completion = completions.get(request["turn_id"])
        text = request.get("response", {}).get("reply", "").strip()
        visible = completion["text"] if completion else None
        usable = bool(visible is not None and text and visible == ("" if text == "None" else text))
        delta = completion["ms"] - epoch - ref["end_ms"] if epoch is not None and completion and ref else None
        observation = request | {"visible": visible, "usable": usable, "speech_to_result_ms": delta}
        if ref and ref.get("turn") is not None:
            by_turn[ref["turn"]].append(observation)
        elif visible:
            extras.append(observation)
    rows = []
    for number, truth in enumerate(expected, 1):
        observations = by_turn[number]
        replies = [obs for obs in observations if obs["visible"]]
        last = observations[-1] if observations else {}
        premature = any(obs["speech_to_result_ms"] is not None and obs["speech_to_result_ms"] < 0 for obs in replies)
        usable = bool(last.get("usable") and last.get("speech_to_result_ms") is not None
                      and last["speech_to_result_ms"] >= 0 and len(replies) <= 1 and not premature)
        content, critical = check_reply(truth, last)
        words = len((last.get("visible") or "").split())
        delay = last.get("speech_to_result_ms")
        passed = bool(usable and content and words <= EVALUATION_WORD_LIMIT)
        rows.append({"turn": number, "truth": truth, "observations": observations, "critical": critical,
                     "passed": passed, "usable": usable, "speech_to_result_ms": delay,
                     "passed_with_hard_limit": bool(passed and delay <= LIVE_LIMIT_MS)})
    return {"turns": rows, "unmatched_visible": extras, **metrics(rows)}


def metrics(rows):
    return {"accuracy": rate(rows), "accuracy_with_hard_limit": rate([
        check("accurate, concise and within the hard limit", row["passed_with_hard_limit"]) for row in rows
    ]), **live_limits([(row["speech_to_result_ms"], row["usable"]) for row in rows])}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--desktop", required=True, type=Path)
    parser.add_argument("--dotnet", type=Path, default=Path(os.environ["LOCALAPPDATA"]) / "Microsoft/dotnet/dotnet.exe")
    parser.add_argument("--paddle-url", default="http://192.168.1.95:8001")
    parser.add_argument("--suite", choices=SAMPLES, action="append", help="Replay only selected suites for diagnosis.")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a fresh output file.")
    helper = Path(shutil.which("medflow-transcribe") or ROOT / ".venv/Scripts/medflow-transcribe.exe")
    if not helper.is_file():
        parser.error("Install the Windows audio helper with uv sync --extra windows-audio.")
    suites = args.suite or list(SAMPLES)
    capture = {"complete": False, "cases": [], "suites": suites, "revision": revision(),
               "desktop_sha256": sha256(args.desktop),
               "method": "Synthetic two-channel PCM through the normal Windows helper, real Whisper, API, and WPF. "
                         "Measured from independently annotated speech end to suggestion text update or confirmed None."}
    with TemporaryDirectory(prefix="medflow-deadline-") as temporary:
        root = Path(temporary)
        harness = build_harness(root, args.desktop.resolve(), args.dotnet,
                                (SCRIPTS / "recruiter_desktop_runner.cs").read_text(encoding="utf-8"))
        (root / "sitecustomize.py").write_text(BOOTSTRAP + OBSERVE, encoding="utf-8")
        probe = root / "ocr-probe"
        probe.mkdir()
        spec = SCENARIOS["sterile-processing"]
        scan = Path(make_documents(probe, spec, fixture(spec)[0])["job_listing"])
        with replay_ocr(args.paddle_url, scan) as ocr, serve_medflow(ROOT) as backend:
            capture["ocr"] = ocr
            try:
                ready = backend.post("/hermes", json={"prompt": "Synthetic service check. Reply READY.",
                                                      "reasoning_effort": "none"}, timeout=8)
                capture["hermes_preflight_status"] = ready.status_code
            except httpx2.RequestError:
                capture["hermes_preflight_status"] = None
            if capture["hermes_preflight_status"] != 200:
                write_capture(args.output, capture)
                parser.exit(1, "Hermes preflight failed. No desktop latency samples were taken.\n")
            for suite in suites:
                index = list(SAMPLES).index(suite) + 1
                family = SAMPLES[suite]
                packet = PACKETS / suite
                manifest = read_json(packet / "packets.json")
                source = next(f for f in manifest["families"] if f["id"] == family)
                clean = next(v for v in source["variants"] if v["id"] == "spoken-reference")
                expected = read_json(KEYS / suite / "answer-key.json")["families"][family][clean["id"]]
                directory = root / family
                directory.mkdir()
                files = pdf_packet(directory, document_payload(packet, source["documents"]))
                refs = seed_audio(directory, clean, index)
                control = {"files": files, "epoch_path": str(directory / "epoch.txt"),
                           "stop_offset_ms": refs[-1]["end_ms"] + 50, "verify_copy": False}
                call = capture_desktop_call(root, backend, harness, args.dotnet, helper, directory, family, False, refs, control)
                scored = grade(call, expected)
                capture["cases"].append({"suite": suite, "family": family, "call": call, "scores": scored})
                write_capture(args.output, capture)
                print(f"{family}: {scored['accuracy']} accuracy, {scored['within_hard_limit']} within 1.5 s", flush=True)
    capture["scores"] = metrics([turn for case in capture["cases"] for turn in case["scores"]["turns"]])
    capture["complete"] = True
    write_capture(args.output, capture)


if __name__ == "__main__":
    main()
