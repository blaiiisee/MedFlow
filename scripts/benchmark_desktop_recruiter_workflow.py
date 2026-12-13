"""Replay PDF preparation, live audio and the editable handoff in the Windows app."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from benchmark_desktop_live_suggestions import build_harness, record_requests
from benchmark_staffing_frontend import BOOTSTRAP
from benchmark_whisper_audio import DEVICE_RATE, mix
from recruiter_benchmark import ROOT, serve_medflow
from recruiter_desktop_fixtures import SCENARIOS, fixture, make_documents
from recruiter_desktop_ocr import replay_ocr
from recruiter_live_resilience_capture import write_capture
from recruiter_release_capture import sha256


SCRIPTS = Path(__file__).parent.resolve()
OBSERVE = """
from ctypes import Structure, byref, c_size_t, sizeof, windll
from ctypes.wintypes import DWORD, HANDLE

class Counters(Structure):
    _fields_ = [("size", DWORD), ("faults", DWORD)] + [
        (name, c_size_t) for name in ("peak", "current", "peak_paged", "paged", "peak_nonpaged",
                                     "nonpaged", "pagefile", "peak_pagefile")
    ]

record_emit = live.emit_event
def record(kind, **data):
    record_emit(kind, **data)
    event = {"kind": kind, "ms": monotonic_ns() / 1e6, **data}
    if kind in {"ready", "stopped", "error"}:
        tally = Counters()
        tally.size = sizeof(tally)
        if windll.psapi.GetProcessMemoryInfo(HANDLE(-1), byref(tally), tally.size):
            event["helper_peak_bytes"] = tally.peak
    with (root / "segments.jsonl").open("a", encoding="utf-8") as output:
        output.write(json.dumps(event) + "\\n")
live.emit_event = record

read_jobs = ReplayInput.read_jobs
def branch_read(self):
    path = root / (self.speech.source + ".branch.pcm")
    if not getattr(self, "branch_loaded", False) and (root / "use-branch").exists() and path.is_file():
        self.data = path.read_bytes()
        self.branch_loaded = True
    yield from read_jobs(self)
ReplayInput.read_jobs = branch_read
"""


def audio(directory, turns, closing, adaptive):
    if adaptive:
        dialogue = [
            ("System", "Which platform will you use for the interview?"),
            ("Microphone", "We will use Google Meet for the interview."),
            ("System", "Will I need a Google Meet link for that interview?"),
            *closing,
        ]
        gaps = [0, 3800, 1400, 2000, 160]
        live_keys = ["platform", "used-follow-up"]
    else:
        dialogue = []
        gaps = []
        live_keys = []
        for key, candidate, _, recruiter in turns:
            if recruiter:
                dialogue.append(("Microphone", recruiter))
                gaps.append(1800)
            dialogue.append(("System", candidate))
            gaps.append(-100 if key == "credential" else 2000)
            live_keys.append(key)
        dialogue.extend(closing)
        gaps.extend([2300, 160])

    pcm, references = mix(dialogue, seed=923, gap_ms=gaps)
    candidate = iter(live_keys)
    for reference in references[:-2]:
        if reference["source"] == "System":
            reference["key"] = next(candidate)
    for reference, closing_role in zip(references[-2:], ("candidate", "recruiter"), strict=True):
        reference["closing"] = closing_role

    for stream, data in pcm.items():
        if adaptive:
            (directory / f"{stream}.branch.pcm").write_bytes(data)
            # Before selection both variants are byte-identical through the candidate's first turn.
            frame = int((references[1]["start_ms"] - 100) * DEVICE_RATE / 1000)
            split = frame * (4 if stream == "System" else 2)
            data = data[:split] + bytes(len(data) - split)
        (directory / f"{stream}.pcm").write_bytes(data)
    return references


def json_lines(lines):
    return [json.loads(line) for line in lines if line.startswith("{")]


def replay(root, backend, harness, dotnet, helper, scenario, spec, files, adaptive, copy):
    directory = root / (scenario + ("-adaptive" if adaptive else ""))
    directory.mkdir()
    _, turns, closing = fixture(spec)
    references = audio(directory, turns, closing, adaptive)
    control = {
        "files": files,
        "epoch_path": str(directory / "epoch.txt"),
        "stop_offset_ms": references[-1]["end_ms"] + 50,
        "verify_copy": copy,
    }
    if adaptive:
        control.update(branch_path=str(directory / "use-branch"),
                       branch_pattern=r"^(?!.*\b(?:not|instead|maybe|check|teams|zoom)\b).*\bgoogle meet\b",
                       branch_deadline_ms=references[1]["start_ms"] - 150)
    return capture_desktop_call(root, backend, harness, dotnet, helper, directory, scenario, adaptive, references, control)


def capture_desktop_call(root, backend, harness, dotnet, helper, directory, scenario, adaptive, references, control):
    control_path = directory / "settings.json"
    control_path.write_text(json.dumps(control), encoding="utf-8")
    with record_requests(backend, workflow=True) as (address, recorded):
        (harness.parent / "appsettings.json").write_text(json.dumps({
            "BackendBaseUrl": address, "TranscriptionExecutable": str(helper),
        }), encoding="utf-8")
        result = subprocess.run(
            [dotnet, harness, control_path],
            env=os.environ | {"DOTNET_ROOT": str(dotnet.resolve().parent), "PYTHONPATH": os.pathsep.join([str(root), str(SCRIPTS)]),
                              "MEDFLOW_STAFFING_REPLAY": str(directory)},
            capture_output=True, encoding="utf-8", errors="replace", timeout=750,
        )
    segments = directory / "segments.jsonl"
    epoch = directory / "epoch.txt"
    return {"scenario": scenario, "adaptive": adaptive, "references": references,
            "fixture_pdf_sha256": {field: sha256(Path(path)) for field, path in control["files"].items()},
            "epoch_ms": int(epoch.read_text()) / 1e6 if epoch.exists() and epoch.read_text().strip() else None,
            "desktop": json_lines(result.stdout.splitlines()),
            "helper": json_lines(segments.read_text(encoding="utf-8").splitlines()) if segments.exists() else [],
            "requests": recorded, "returncode": result.returncode, "error": result.stderr.strip() or None}


def revision():
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    changes = subprocess.check_output(["git", "diff", "--binary", "HEAD"], cwd=ROOT)
    return {"head": head, "worktree_diff_sha256": hashlib.sha256(changes).hexdigest(),
            "backend_files_sha256": {path.name: sha256(path) for path in sorted((ROOT / "src/medflow").glob("*.py"))},
            "replay_files_sha256": {name: sha256(SCRIPTS / name) for name in (
                Path(__file__).name, "recruiter_desktop_fixtures.py", "recruiter_desktop_runner.cs",
                "recruiter_desktop_ocr.py", "recruiter_desktop_score.py")}}


def main():
    from recruiter_desktop_score import score_report

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--desktop", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path, help="New JSON results file.")
    parser.add_argument("--case", choices=SCENARIOS, action="append", help="Replay selected cases for diagnosis.")
    parser.add_argument("--paddle-url", default="http://192.168.1.95:8001")
    parser.add_argument("--local-ocr", action="store_true")
    parser.add_argument("--dotnet", type=Path, default=Path(os.environ["LOCALAPPDATA"]) / "Microsoft/dotnet/dotnet.exe")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a fresh output file.")
    helper = Path(shutil.which("medflow-transcribe") or ROOT / ".venv/Scripts/medflow-transcribe.exe")
    if not helper.is_file():
        parser.error("Install the Windows audio helper with uv sync --extra windows-audio.")
    selected = args.case or list(SCENARIOS)
    capture = {"revision": revision(), "desktop_sha256": sha256(args.desktop), "calls": [], "complete": False}
    with TemporaryDirectory(prefix="medflow-recruiter-workflow-") as temporary:
        root = Path(temporary)
        packets = {}
        for name, spec in SCENARIOS.items():
            folder = root / f"packet-{name}"
            folder.mkdir()
            packets[name] = make_documents(folder, spec, fixture(spec)[0])
        harness = build_harness(root, args.desktop.resolve(), args.dotnet,
                                (SCRIPTS / "recruiter_desktop_runner.cs").read_text(encoding="utf-8"))
        (root / "sitecustomize.py").write_text(BOOTSTRAP + OBSERVE, encoding="utf-8")
        scan = Path(packets["sterile-processing"]["job_listing"])
        with replay_ocr(args.paddle_url, scan, force_local=args.local_ocr) as ocr, serve_medflow(ROOT) as backend:
            capture["ocr"] = ocr
            print(f"OCR: {ocr['engine']} ({ocr['probe']})", flush=True)
            for idx, (name, adaptive) in enumerate([(name, False) for name in selected] + [("imaging-access", True)]):
                print(f"Replaying {name}{' (adaptive)' if adaptive else ''}", flush=True)
                try:
                    result = replay(root, backend, harness, args.dotnet, helper, name, SCENARIOS[name], packets[name],
                                    adaptive, copy=idx == 0)
                except subprocess.TimeoutExpired:
                    result = {"scenario": name, "adaptive": adaptive, "error": "desktop subprocess timed out",
                              "desktop": [], "helper": [], "requests": [], "references": [], "epoch_ms": None}
                capture["calls"].append(result)
                write_capture(args.output, capture)
    capture["complete"] = len(capture["calls"]) == len(selected) + 1
    capture["full_suite"] = not args.case
    capture["scores"] = score_report(capture)
    write_capture(args.output, capture)
    print(json.dumps(capture["scores"]["gates"], indent=2), flush=True)


if __name__ == "__main__":
    main()
