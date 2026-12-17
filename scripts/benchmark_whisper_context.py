"""Measure two-channel speech accuracy at the desktop inference request boundary."""

import argparse
from collections import Counter
from contextlib import contextmanager
from dataclasses import replace
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from math import ceil
import os
from pathlib import Path
import re
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic_ns
from uuid import uuid4

import httpx2

from benchmark_desktop_live_suggestions import (
    build_harness,
    record_requests,
    SPEAKER_LINE,
)
from benchmark_desktop_recruiter_workflow import BOOTSTRAP, OBSERVE, SCRIPTS, json_lines
from benchmark_whisper_audio import (
    DEVICE_RATE,
    HOLDOUT,
    UNSEEN,
    VALIDATION,
    SOURCES,
    PROFILES,
    mix,
    score,
    tokens,
)
from medflow.live_transcription import STAFFING_PROFILE

PAIRS = [
    ("I am calling from Xenon Health.", "Thank you for calling."),
    ("How much experience do you have?", "Fifteen years in anesthesia."),
    ("What is your specialty?", "I am a certified registered nurse anesthetist."),
    ("When does your ACLS expire?", "My ACLS expires in September."),
    ("What hourly rate are you seeking?", "Two hundred twenty five dollars per hour."),
    ("When can you start?", "January fifteenth."),
    ("Are you available on weekends?", "No, only on weekdays."),
    ("How long at your last facility?", "Three years, not thirteen."),
    ("Is your Florida license active?", "Yes."),
    ("Where did you last practice?", ("I worked in", 180, "Florida.")),
    ("Do you need travel reimbursement?", "Only for overnight travel."),
    ("What questions do you have?", "Does that include malpractice coverage?"),
]
QUICK = [(source, line) for pair in PAIRS for source, line in zip(SOURCES, pair)]
# Each critical claim is checked in its designated request line. A full-line meaning
# match also guards against contradictory additions ("not fifteen years").
CRITICAL = {
    "I am calling from Xenon Health.": "employer identity",
    "Fifteen years in anesthesia.": "experience",
    "I am a certified registered nurse anesthetist.": "specialty",
    "My ACLS expires in September.": "credential and expiry",
    "Two hundred twenty five dollars per hour.": "hourly rate and currency",
    "January fifteenth.": "start date",
    "No, only on weekdays.": "weekend availability",
    "Three years, not thirteen.": "corrected tenure",
    "Is your Florida license active?": "license question",
    "Yes.": "affirmation",
    "I worked in Florida.": "location",
    "Only for overnight travel.": "travel restriction",
    "Does that include malpractice coverage?": "coverage question",
    "Four reported directly. Fourteen used the same queue.": "direct versus shared reports",
    "I collected the data but the program manager signed every release.": "approval authority",
    "I cannot start before seven on Thursdays.": "earliest Thursday start",
    "My target is ninety two thousand per year.": "annual compensation",
    "I can start April eleventh.": "start date",
    "I can work Fridays but I cannot come in before eight.": "Friday availability",
    "The shift begins at seven.": "shift start",
    "I tracked each request while the compliance team signed off.": "credential approval authority",
    "I can start on April ninth.": "start date",
    "They reported to the operations director. I handled the referral backlog.": "reporting authority",
    "I expect to hear by next Tuesday but I cannot promise a start date today.": "unconfirmed availability",
    "Please bring your license. The recruiter can verify references separately.": "credential requirements",
    "The listing shows gross pay before taxes and deductions.": "gross pay",
}

MODELS = {"base": "ggml-base.en-q8_0.bin", "small": "ggml-small-q5_1.bin"}
SESSION_ROUTE = "/recruitment/prepare-ai-tool"
TURN_ROUTE = "/recruitment/live-call/inference"

# Inject only into the temporary replay helper. Record decoder work on its own clock.
OBSERVE_DECODER = """
import sys
from ctypes import c_ulonglong
tuning = json.loads(os.environ["MEDFLOW_REPLAY_TUNING"])
context_padding_ms = tuning.pop("context_padding_ms", None)
if context_padding_ms is not None:
    def replay_context(pcm_bytes):
        audio_ms = pcm_bytes * 1000 / (2 * live.RATE)
        return min(1500, max(320, live.ceil((audio_ms + context_padding_ms) / 20)))
    live.dialogue_audio_context = replay_context
if tuning.pop("suppress_noise", False):
    transcribe = live.transcribe
    def suppress_noise(client, pcm, **options):
        return transcribe(client, pcm, **(options | {"suppress_noise": True}))
    live.transcribe = suppress_noise
for name, value in tuning.items():
    setattr(live, name, value)
resources = {}
spawn = live.subprocess.Popen
def measured_spawn(command, *args, **kwargs):
    process = spawn(command, *args, **kwargs)
    if Path(command[0]).name.lower() == "whisper-server.exe":
        resources["decoder"] = process
    return process
live.subprocess.Popen = measured_spawn
emit_resources = live.emit_event
def measure_resources(kind, **fields):
    if kind == "stopped":
        measured = {}
        for name, handle in [("helper", -1), ("decoder", resources["decoder"]._handle)]:
            times = [c_ulonglong() for _ in range(4)]
            counters = Counters()
            counters.size = sizeof(counters)
            if windll.kernel32.GetProcessTimes(HANDLE(handle), *[byref(t) for t in times]):
                measured[name+"_cpu_s"] = (times[2].value + times[3].value) / 1e7
            if windll.psapi.GetProcessMemoryInfo(HANDLE(handle), byref(counters), counters.size):
                measured[name+"_peak_bytes"] = counters.peak
        (root/"resources.json").write_text(json.dumps(measured))
    emit_resources(kind, **fields)
live.emit_event = measure_resources
sys.argv.extend(["--model", os.environ["MEDFLOW_REPLAY_MODEL"]])
decode = live.transcribe_job
def observed_decode(client, job, **kwargs):
    start = monotonic_ns() / 1e6
    try:
        return decode(client, job, **kwargs)
    finally:
        with (root / "decoder.jsonl").open("a", encoding="utf-8") as output:
            output.write(json.dumps(dict(source=job.source, boundary=job.boundary, start_ms=start,
                                         end_ms=monotonic_ns()/1e6)) + "\\n")
live.transcribe_job = observed_decode
"""


@contextmanager
def local_backend():
    session = str(uuid4())
    captured = []

    class Recorder(BaseHTTPRequestHandler):
        def do_POST(self):
            received = monotonic_ns() / 1e6
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.path == SESSION_ROUTE:
                reply = {"session_id": session}
            elif self.path == TURN_ROUTE:
                captured.append({"received_ms": received, "body": body})
                reply = {"session_id": session, "reply": "None"}
            elif self.path == "/recruitment/live-call/summary":
                reply = {
                    "summary": "Synthetic call complete.",
                    "key_facts": [],
                    "open_questions": [],
                    "action_items": [],
                }
            else:
                self.send_error(404)
                return
            data = json.dumps(reply).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"status":"ok"}')

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Recorder) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with httpx2.Client(
                base_url=f"http://127.0.0.1:{server.server_port}", trust_env=False
            ) as backend:
                prepared = backend.post(
                    SESSION_ROUTE,
                    json={
                        "resume": "Synthetic",
                        "job_listing": "Synthetic",
                        "recruitment_flow": "Synthetic",
                    },
                ).json()["session_id"]
                yield backend, prepared, captured
        finally:
            server.shutdown()
            thread.join()


# Preserve polarity and units when accepting equivalent wording.
def meaning(text):
    words = " ".join(normalized(text))
    for old, new in (
        ("thank you", "thanks"),
        ("how much experience do you have", "how many years of experience do you have"),
        ("dollars an hour", "dollars per hour"),
        ("crna", "certified registered nurse anesthetist"),
        ("all right", "alright"),
    ):
        words = re.sub(r"\b" + old + r"\b", new, words)
    return words


def normalized(text):
    text = re.sub(r"\$(\d+)", r"\1 dollars", text.lower()).replace("-", " ")
    text = re.sub(r"\bxenonhealth\b", "xenon health", text)
    text = re.sub(r"\bmyacls\b", "my acls", text)
    text = re.sub(r"two hundred (and )?twenty five", "225", text)
    text = re.sub(r"\ba[. ]*c[. ]*l[. ]*s\b", "acls", text)
    text = text.replace("fifteenth", "15").replace("i'm", "i am")
    return tokens(text)


def word_errors(reference, hypothesis):
    """Minimum edit alignment, preferring substitutions in a tie."""
    row = [(0, 0, j, 0) for j in range(len(hypothesis) + 1)]
    for i, word in enumerate(reference, 1):
        following = [(i, 0, 0, i)]
        for j, other in enumerate(hypothesis, 1):
            if word == other:
                following.append(row[j - 1])
                continue
            candidates = []
            for prior, operation in ((row[j - 1], 1), (following[-1], 2), (row[j], 3)):
                counts = list(prior)
                counts[0] += 1
                counts[operation] += 1
                candidates.append(tuple(counts))
            following.append(min(candidates, key=lambda item: item[0]))
        row = following
    return dict(
        zip(("word_errors", "substitutions", "insertions", "deletions"), row[-1])
    )


def grade(
    refs, segments, requests, starts, epoch, session, profile=PROFILES[STAFFING_PROFILE]
):
    events = [
        dict(
            source=s["source"],
            text=s["text"],
            start_ms=s["started_ms"] - epoch,
            commit_ms=(s["paused_ms"] or s["ms"]) - epoch,
            finished_ms=s["ms"] - epoch,
        )
        for s in segments
        if s["kind"] == "segment"
    ]
    by_source = score(refs, events, profile)
    for source, metrics in by_source.items():
        want = normalized(
            " ".join(r["reference"] for r in refs if r["source"] == source)
        )
        got = normalized(" ".join(e["text"] for e in events if e["source"] == source))
        metrics.update(word_errors(want, got))
        metrics.update(
            reference_words=len(want), wer_pct=100 * metrics["word_errors"] / len(want)
        )
    turns, pending = [], []
    for r in refs:
        pending.append(r)
        if r["source"] == "System":
            turns.append(pending)
            pending = []
    rows = []
    seen = Counter()
    latest_index = -1
    for i, request in enumerate(requests):
        start = starts[i] - epoch if i < len(starts) else None
        index = next(
            (
                n
                for n, t in enumerate(turns)
                if start is not None
                and t[-1]["start_ms"] - 160 <= start <= t[-1]["end_ms"] + 100
            ),
            None,
        )
        expected = turns[index] if index is not None else []
        seen[index] += 1
        body = request["body"]
        lines = [
            SPEAKER_LINE.fullmatch(line) for line in body["transcript"].splitlines()
        ]
        correct = (
            bool(expected)
            and len(expected) == len(lines)
            and all(
                line
                and line[1]
                == ("Candidate" if ref["source"] == "System" else "Recruiter")
                and meaning(line[2]) == meaning(ref["reference"])
                for ref, line in zip(expected, lines)
            )
        )
        stamps = [line[0][1:9] for line in lines if line]
        correct = correct and stamps == sorted(stamps)
        end = expected[-1]["end_ms"] if expected else None
        latency = request["received_ms"] - epoch - end if expected else None
        segment = next(
            (
                s
                for s in segments
                if start is not None
                and s.get("source") == "System"
                and s.get("boundary") == "pause"
                and s.get("started_ms") == starts[i]
            ),
            None,
        )
        rows.append(
            dict(
                expected_turn=index,
                correct=bool(
                    correct
                    and index >= latest_index
                    and body.get("turn_id") == i + 1
                    and body.get("session_id") == session
                    and latency is not None
                    and latency >= 0
                ),
                expected=expected,
                request=request,
                latency_ms=latency,
                candidate_meaning_correct=bool(
                    expected
                    and lines
                    and lines[-1]
                    and lines[-1][1] == "Candidate"
                    and meaning(lines[-1][2]) == meaning(expected[-1]["reference"])
                ),
                endpoint_ms=segment["paused_ms"] - epoch - end
                if segment and expected
                else None,
                finalization_ms=segment["ms"] - segment["paused_ms"]
                if segment
                else None,
                dispatch_ms=request["received_ms"] - segment["ms"] if segment else None,
            )
        )
        if index is not None:
            latest_index = max(latest_index, index)
    for row in rows:
        if seen[row["expected_turn"]] != 1:
            row["correct"] = False
    missing = [i for i in range(len(turns)) if i not in seen]
    times = sorted(row["latency_ms"] for row in rows if row["latency_ms"] is not None)
    p95 = times[ceil(0.95 * len(times)) - 1] if times else None
    accurate = (
        len(requests) == len(turns) == len(starts)
        and not missing
        and all(r["correct"] for r in rows)
        and all(
            v["wer_pct"] <= 5
            and not any(v[k] for k in ("missed", "split", "merged", "extra"))
            for v in by_source.values()
        )
    )
    facts = []
    for index, group in enumerate(turns):
        matching = [row for row in rows if row["expected_turn"] == index]
        lines = (
            matching[0]["request"]["body"]["transcript"].splitlines()
            if len(matching) == 1
            else []
        )
        for pos, ref in enumerate(group):
            if ref["reference"] not in CRITICAL:
                continue
            actual = SPEAKER_LINE.fullmatch(lines[pos]) if pos < len(lines) else None
            facts.append(
                dict(
                    turn=index,
                    fact=CRITICAL[ref["reference"]],
                    correct=bool(
                        actual
                        and actual[1]
                        == (
                            "Recruiter"
                            if ref["source"] == "Microphone"
                            else "Candidate"
                        )
                        and meaning(actual[2]) == meaning(ref["reference"])
                    ),
                )
            )
    return dict(
        critical_facts=facts,
        channels=by_source,
        turns=rows,
        missing=missing,
        duplicates=sum(n - 1 for index, n in seen.items() if index is not None),
        unexpected_requests=seen[None],
        expected_requests=len(turns),
        accuracy_pass=accurate,
        p50_ms=median(times) if times else None,
        p95_ms=p95,
        max_ms=max(times, default=None),
        passed=bool(accurate and p95 is not None and p95 <= 1000),
    )


def replay(root, harness, args, model, case, pcm, refs):
    folder = root / f"{case}-{model}"
    folder.mkdir()
    hashes = {}
    for source, data in pcm.items():
        if len(data) > DEVICE_RATE * 90 * (4 if source == "System" else 2):
            raise ValueError("Synthetic call exceeds 90 seconds")
        data = data.ljust(DEVICE_RATE * 90 * (4 if source == "System" else 2), b"\0")
        (folder / f"{source}.pcm").write_bytes(data)
        hashes[source] = sha256(data).hexdigest()
    env = os.environ | {
        "PYTHONPATH": os.pathsep.join((str(root), str(SCRIPTS))),
        "DOTNET_ROOT": str(args.dotnet.parent),
        "MEDFLOW_STAFFING_REPLAY": str(folder),
        "MEDFLOW_REPLAY_TUNING": json.dumps(args.tuning),
        "MEDFLOW_REPLAY_MODEL": str(args.models / MODELS[model]),
    }
    helper = Path(sys.executable).with_name("medflow-transcribe.exe")
    with (
        local_backend() as (backend, session, requests),
        record_requests(backend) as (address, _),
    ):
        (harness.parent / "appsettings.json").write_text(
            json.dumps(
                {"BackendBaseUrl": address, "TranscriptionExecutable": str(helper)}
            )
        )
        launch = monotonic_ns() / 1e6
        result = subprocess.run(
            [args.dotnet, harness, session, folder / "epoch.txt", "90000"],
            env=env,
            capture_output=True,
            encoding="utf-8",
            timeout=160,
            check=False,
        )
        if result.returncode or not (folder / "epoch.txt").exists():
            raise RuntimeError(
                result.stderr or result.stdout or "Desktop did not start replay"
            )
    epoch = int((folder / "epoch.txt").read_text()) / 1e6
    actual_profile = json.loads((folder / "profile.json").read_text())
    profile = replace(
        PROFILES[STAFFING_PROFILE],
        mic_ms=actual_profile["Microphone"],
        system_ms=actual_profile["System"],
    )
    decoder_path = folder / "decoder.jsonl"
    segments = json_lines((folder / "segments.jsonl").read_text().splitlines())
    starts = [
        e["candidate_started_ms"]
        for e in json_lines(result.stdout.splitlines())
        if "candidate_started_ms" in e
    ]
    return dict(
        model=model,
        case=case,
        segments=segments,
        candidate_starts=starts,
        epoch_ms=epoch,
        tuning=args.tuning,
        session_id=session,
        profile=actual_profile,
        resources=json.loads((folder / "resources.json").read_text()),
        pcm_sha256=hashes,
        startup_ms=epoch - launch,
        peak_helper_bytes=max(
            (s.get("helper_peak_bytes", 0) for s in segments), default=0
        ),
        decoder=json_lines(decoder_path.read_text().splitlines())
        if decoder_path.exists()
        else [],
        references=refs,
        **grade(refs, segments, requests, starts, epoch, session, profile),
    )


def report(calls):
    lines = [
        "# Whisper.cpp desktop context benchmark",
        "",
        "| Call | Model | Correct requests | Mic WER | System WER | p95 | Passed |",
        "|---|---|---:|---:|---:|---:|---|",
    ]
    for call in calls:
        mic, system = (call["channels"][source]["wer_pct"] for source in SOURCES)
        correct = sum(r["correct"] for r in call["turns"])
        latency = (
            "unavailable" if call["p95_ms"] is None else f"{call['p95_ms']:.0f} ms"
        )
        lines.append(
            f"| {call['case']} | {call['model']} | {correct}/{call['expected_requests']} "
            f"| {mic:.1f}% | {system:.1f}% | {latency} | {call['passed']} |"
        )
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["quick", "compare", "validate", "live-mic", "live-v3"])
    parser.add_argument("--model", choices=MODELS, default="base")
    local = Path(os.environ["LOCALAPPDATA"])
    parser.add_argument(
        "--models", type=Path, default=local / "MedFlow/whisper.cpp/models"
    )
    parser.add_argument(
        "--dotnet", type=Path, default=local / "Microsoft/dotnet/dotnet.exe"
    )
    parser.add_argument(
        "--desktop",
        type=Path,
        default=SCRIPTS.parents[1]
        / "MedFlow Frontend/MedFlow.Desktop/bin/MedFlow-Windows/MedFlow.Desktop.dll",
    )
    parser.add_argument("--output", type=Path, required=True)
    knobs = {
        "threads": "STAFFING_THREADS",
        "mic-ms": "STAFFING_MIC_SILENCE_MS",
        "system-ms": "STAFFING_SYSTEM_SILENCE_MS",
        "prompt": "STAFFING_VOCABULARY",
        "speculate-ms": "STAFFING_SPECULATE_MS",
    }
    for option in knobs:
        parser.add_argument("--" + option, type=str if option == "prompt" else int)
    parser.add_argument(
        "--context-padding-ms", type=int, help="Extra encoder context around each clip."
    )
    parser.add_argument(
        "--suppress-noise",
        action="store_true",
        help="Enable decoder non-speech token suppression.",
    )
    args = parser.parse_args()
    args.tuning = {
        field: getattr(args, option.replace("-", "_"))
        for option, field in knobs.items()
        if getattr(args, option.replace("-", "_")) is not None
    }
    if args.context_padding_ms is not None:
        args.tuning["context_padding_ms"] = args.context_padding_ms
    if args.suppress_noise:
        args.tuning["suppress_noise"] = True
    for knob, value in args.tuning.items():
        if isinstance(value, int) and (
            value < 1 or knob.endswith("_MS") and value % 10
        ):
            parser.error(
                "Use positive thread counts and silence thresholds in multiples of 10 ms."
            )
    if args.mode == "compare" and args.tuning:
        parser.error(
            "Use quick or validate to measure an override on the selected model."
        )
    if args.output.suffix.lower() != ".json":
        parser.error("Choose a .json output file")
    if args.mode in ("live-mic","live-v3"):
        if args.tuning or args.model != "base":
            parser.error("live-mic compares the standard base model and its built-in tuning grid.")
        if args.mode == "live-v3":
            from whisper_v3 import launch
        else:
            from whisper_headset import launch

        return launch(args)
    if args.output.exists() or args.output.with_suffix(".md").exists():
        parser.error("Choose a fresh report path")
    models = list(MODELS) if args.mode == "compare" else [args.model]
    cases = (
        [("quick", QUICK)]
        if args.mode != "validate"
        else [("holdout", HOLDOUT), ("validation", VALIDATION), ("unseen", UNSEEN)]
    )
    profiles = {model: (args.models / MODELS[model]).resolve() for model in models}
    for path in [args.dotnet, args.desktop, *profiles.values()]:
        if not path.is_file():
            parser.error(f"Missing required file: {path}")
    calls = []
    with TemporaryDirectory(prefix="medflow-context-") as directory:
        root = Path(directory)
        harness = build_harness(root, args.desktop.resolve(), args.dotnet)
        (root / "sitecustomize.py").write_text(BOOTSTRAP + OBSERVE + OBSERVE_DECODER)
        for i, (case, dialogue) in enumerate(cases):
            gaps = [550] * len(dialogue)
            if case == "quick":
                gaps[21] = -120
            pcm, refs = mix(dialogue, seed=973 + i, gap_ms=gaps)
            for model in models:
                print(f"Replaying {case} with {model}", flush=True)
                calls.append(replay(root, harness, args, model, case, pcm, refs))
                args.output.write_text(
                    json.dumps(
                        {
                            "mode": args.mode,
                            "complete": len(calls) == len(cases) * len(models),
                            "calls": calls,
                        },
                        indent=2,
                    ),
                    encoding="utf-8",
                )
                args.output.with_suffix(".md").write_text(
                    report(calls), encoding="utf-8"
                )
                call = calls[-1]
                print(
                    f"{model} | correct requests {sum(r['correct'] for r in call['turns'])}/{call['expected_requests']} "
                    f"| p95 {call['p95_ms']} ms | pass {call['passed']}",
                    flush=True,
                )
    return 0 if all(c["passed"] for c in calls) else 1


if __name__ == "__main__":
    sys.exit(main())
