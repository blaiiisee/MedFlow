"""One headset recording, paired model comparisons, and a held-out desktop check."""

import ctypes as ct
import json
import os
import subprocess
import tkinter as tk
from contextlib import ExitStack, contextmanager
from dataclasses import asdict, replace
from difflib import SequenceMatcher
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic
from tkinter import ttk
from unittest.mock import patch

import pyaudiowpatch as pa
from benchmark_desktop_live_suggestions import build_harness
from benchmark_whisper_context import MODELS
from whisper_headset import Cancelled, Window, interview
from whisper_headset_audio import (
    DEVICE_RATE,
    Headset,
    HeadsetError,
    calibration,
    candidate_audio,
    devices,
)
from whisper_headset_engine import pipeline, replay
from whisper_headset_score import (
    assess,
    evaluate,
    ranking,
    recognized_questions,
    summary,
)
from whisper_v3_audio import INTERVIEW, SCRIPT, Processor, Trial

from medflow import live_transcription as live

TRAIN = len(SCRIPT)


class Memory(ct.Structure):
    _fields_ = [("size", ct.c_ulong), ("faults", ct.c_ulong)] + [
        (key, ct.c_size_t)
        for key in ("peak", "current", "pp", "p", "np", "n", "page", "peakpage")
    ]


def counters(processes):
    cpu = peak = 0
    for p in processes:
        handle = ct.c_void_p(int(p._handle))
        times = [ct.c_ulonglong() for _ in range(4)]
        memory = Memory()
        memory.size = ct.sizeof(memory)
        if not ct.windll.kernel32.GetProcessTimes(handle, *map(ct.byref, times)):
            raise ct.WinError()
        if not ct.windll.psapi.GetProcessMemoryInfo(
            handle, ct.byref(memory), memory.size
        ):
            raise ct.WinError()
        cpu += (times[2].value + times[3].value) / 1e7
        peak += memory.peak
    return cpu, round(peak / 1048576, 1)


@contextmanager
def servers(args, models, ui):
    exe = (
        Path(os.environ["LOCALAPPDATA"])
        / "MedFlow/whisper.cpp/bin/Release/whisper-server.exe"
    )
    clients = {}
    processes = []
    spawn = subprocess.Popen

    def observe(*args, **kwargs):
        process = spawn(*args, **kwargs)
        processes.append(process)
        return process

    with ExitStack() as stack:
        for model in sorted(set(models)):
            ui.check()
            with patch.object(live.subprocess, "Popen", observe):
                clients[model] = stack.enter_context(
                    live.whisper_server(
                        exe, args.models / MODELS[model], "en", live.STAFFING_THREADS
                    )
                )
        yield clients, processes


def screen(takes, clients, cal, ui):
    """Use staged screening to avoid exhaustive recombination of equivalent audio."""
    if len(takes) != TRAIN:
        raise ValueError("Screening requires only the twelve tuning turns.")
    cache = {}
    rows = {}

    def test(c):
        if c not in rows:
            ui.check()
            if len(rows) % 3 == 0:
                ui.show(
                    "Screening",
                    f"Compared {len(rows)} settings on the first twelve exchanges.",
                )
            pred = Processor(c, cal, clients, cache).screen(takes, ui.check)
            rows[c] = assess(takes, pred)
        return c

    def score(c):
        r = rows[c]
        return (
            -r["facts_correct"],
            -r["correct"],
            r["extra_answers"],
            max(r["mic_wer"], r["system_wer"]),
            r["mic_wer"] + r["system_wer"],
            c.system_ms + c.brief_ms + c.extend + c.mic_ms,
        )

    start = Trial()
    test(start)
    test(replace(start, mode="calibrated", floor=cal["calibrated_floor_dbfs"]))
    for mode, margin in product(("adaptive", "gain"), (6, 9, 12)):
        test(
            replace(start, mode=mode, margin=margin, floor=cal["calibrated_floor_dbfs"])
        )
    mic = min(rows, key=lambda c: (rows[c]["mic_wer"], score(c)))
    for silence, roll, minimum in product((450, 600, 750), (250, 350), (80, 120)):
        test(replace(mic, mic_ms=silence, preroll=roll, minimum=minimum))
    best = min(rows, key=score)
    for i, (silence, brief, extension) in enumerate(
        product((400, 500, 600), (500, 650), (700, 800, 900))
    ):
        test(
            replace(
                best,
                system_ms=silence,
                brief_ms=brief,
                extend=extension,
                speculate=(120, 180)[i % 2],
            )
        )
    best = min(rows, key=score)
    for model in MODELS:
        for prompt in range(3):
            test(
                replace(
                    best,
                    mic_model=model,
                    system_model=model,
                    mic_prompt=prompt,
                    system_prompt=prompt,
                )
            )
    # Combine the best prompt per side, and also compare the same prompt across all pairs.
    singles = list(rows)
    for m, s in product(MODELS, repeat=2):
        mp = min(
            (c for c in singles if c.mic_model == m), key=lambda c: rows[c]["mic_wer"]
        ).mic_prompt
        sp = min(
            (c for c in singles if c.system_model == s),
            key=lambda c: rows[c]["system_wer"],
        ).system_prompt
        test(replace(best, mic_model=m, system_model=s))
        test(
            replace(best, mic_model=m, system_model=s, mic_prompt=mp, system_prompt=sp)
        )
    ordered = sorted(rows, key=score)
    return shortlist(ordered, rows), [
        {"settings": asdict(c), **rows[c]} for c in ordered
    ]


def shortlist(ordered, rows):
    choices = [ordered[0]]
    mic = min(ordered, key=lambda c: rows[c]["mic_wer"])
    if mic != choices[0]:
        choices.append(mic)

    def distinct(c):
        return (c.mic_model, c.system_model) not in {
            (x.mic_model, x.system_model) for x in choices
        }

    # Include the larger model on the user's voice and a mixed-model replay.
    if len(choices) == 2 and all(
        c.mic_model == c.system_model == "base" for c in choices
    ):
        choices.append(
            next(
                c for c in ordered if (c.mic_model, c.system_model) == ("small", "base")
            )
        )
    for condition in (
        lambda c: c.mic_model == "small",
        lambda c: c.mic_model != c.system_model,
    ):
        if len(choices) == 3:
            break
        if any(condition(c) for c in choices):
            continue
        options = [c for c in ordered if distinct(c) and condition(c)]
        if options:
            choices.append(options[0])
    for c in ordered:
        if len(choices) == 3:
            break
        if distinct(c):
            choices.append(c)
    return choices


def validation(takes, data, config, name):
    # Preserve original session and sequence checks, even when the split follows extra requests.
    full = evaluate(takes, data, config, name, INTERVIEW)
    boundary = takes[TRAIN].start
    index = sum(ms < boundary for ms in data["starts"])
    tail = dict(
        data,
        segments=[s for s in data["segments"] if s["started_ms"] >= boundary],
        starts=data["starts"][index:],
        requests=[],
    )
    for r in data["requests"][index:]:
        body = dict(r["body"], turn_id=r["body"].get("turn_id", 0) - index)
        tail["requests"].append(dict(r, body=body))
    held = evaluate(takes[TRAIN:], tail, config, name, INTERVIEW)
    full["holdout"] = {
        k: held[k]
        for k in (
            "correct",
            "facts_correct",
            "p95_ms",
            "passed",
            "mic_wer",
            "system_wer",
        )
    }
    full["original_correct"] = sum(t["correct"] for t in full["turns"][:TRAIN])
    full["original_facts"] = sum(t["facts_correct"] for t in full["turns"][:TRAIN])
    full["passed"] = full["passed"] and held["passed"]
    return full


def measure(args, ui, harness, takes, cal, config, name, clips=None):
    with servers(args, (config.mic_model, config.system_model), ui) as (
        clients,
        processes,
    ):
        processor = Processor(config, cal, clients) if config.extend else None
        with pipeline(
            clients[config.mic_model],
            harness,
            args.dotnet,
            config,
            ui.check,
            processor=processor,
        ) as (feed, data):
            if clips:
                with pa.PyAudio() as audio, Headset(audio, devices(audio)) as headset:
                    cal.update(calibration(headset, ui, extended=True))
                    before, _ = counters(processes)
                    start = monotonic()
                    captured, interrupted = interview(
                        headset,
                        clips,
                        ui,
                        feed,
                        cal["calibrated_floor_dbfs"],
                        INTERVIEW,
                    )
                    takes.extend(captured)
                ui.show("Capture complete", "Headset closed. Preparing your review.")
                ui.meter(-100)
            else:
                before, _ = counters(processes)
                start = monotonic()
                replay(
                    takes,
                    feed,
                    lambda n: ui.show(
                        name,
                        "Real-time desktop replay. You can leave the headset off.",
                        number=n,
                    ),
                )
                interrupted = False
            after, peak = counters(processes)
            data["resources"] = {
                "decoder_cpu_pct": round(
                    (after - before)
                    * 100
                    / ((monotonic() - start) * (os.cpu_count() or 1)),
                    2,
                ),
                "decoder_peak_mb": peak,
            }
        return data, interrupted


def save(path, cal, takes, screened, runs):
    best = min(runs, key=ranking)
    report = {
        "calibration": cal,
        "measurements": [t.diagnostics for t in takes],
        "screened": screened,
        "runs": runs,
        "best_measured": best["name"],
        "passed": best["passed"],
        "recommended_settings": best["settings"] if best["passed"] else None,
    }
    md = summary(runs) + "\n## Four held-out exchanges and decoder resources\n\n"
    md += "| Run | Original context | Original facts | Held-out context | CPU | Peak memory | Mic / system model |\n|---|---:|---:|---:|---:|---:|---|\n"
    for r in runs:
        c = r["settings"]
        md += f"| {r['name']} | {r['original_correct']}/12 | {r['original_facts']}/12 | {r['holdout']['correct']}/4 | {r['decoder_cpu_pct']}% | {r['decoder_peak_mb']} MiB | {c['mic_model']} / {c['system_model']} |\n"
    md += "\nCPU is the share of total logical CPU capacity. Peak memory sums the decoder processes’ peak working sets.\n"
    md += "\nPrompt IDs are 0 for production, 1 for healthcare vocabulary and 2 for the synthetic role description and playbook. Adaptive floors show their starting value.\n"
    md += (
        "\n## Calibration\n\n"
        + "\n".join(f"- {k.replace('_', ' ')} = {v}" for k, v in cal.items())
        + "\n"
    )
    path.parent.mkdir(exist_ok=True, parents=True)
    with path.open("x", encoding="utf-8") as output:
        output.write(json.dumps(report, indent=2, allow_nan=False))
    with path.with_suffix(".md").open("x", encoding="utf-8") as output:
        output.write(md)
    return report


def run(args, ui):
    if args.output.exists() or args.output.with_suffix(".md").exists():
        raise HeadsetError("Choose an unused report filename.")
    for f in [
        args.desktop,
        args.dotnet,
        *(args.models / file for file in MODELS.values()),
    ]:
        if not f.is_file():
            raise HeadsetError(
                "Check the desktop build, .NET 10 and both local Whisper models."
            )
    ui.show(
        "Preparing",
        "Loading the desktop, interview and decoder. Calibration starts with five seconds of quiet.",
    )
    with TemporaryDirectory(prefix="medflow-v3-") as directory:
        harness = build_harness(Path(directory), args.desktop.resolve(), args.dotnet)
        ui.check()
        clips = candidate_audio(INTERVIEW)
        cal = {}
        takes = []
        baseline = replace(
            Trial(),
            mic_prompt=0,
            system_prompt=0,
            mode="fixed",
            mic_ms=370,
            system_ms=300,
            brief_ms=460,
            preroll=200,
            minimum=0,
            extend=0,
        )
        data, interrupted = measure(
            args, ui, harness, takes, cal, baseline, "Production", clips
        )
        if interrupted:
            ui.show(
                "Baseline replay",
                "Rebuilding the production baseline from the accepted takes.",
            )
            data, _ = measure(
                args, ui, harness, takes, cal, baseline, "Baseline replay"
            )
        ui.takes = takes
        ui.review(takes, recognized_questions(takes, data))
        base = validation(
            takes, data, baseline, "Baseline replay" if interrupted else "Live baseline"
        )
        runs = [base | data["resources"]]
        ui.show("Screening", "Comparing Base and Small on your first twelve exchanges.")
        with servers(args, MODELS, ui) as (clients, _):
            choices, screened = screen(takes[:TRAIN], clients, cal, ui)
        for i, trial in enumerate(choices, 1):
            name = f"Trial {i}"
            ui.show(
                name,
                f"Loading {trial.mic_model} for recruiter and {trial.system_model} for candidate.",
            )
            measured, _ = measure(args, ui, harness, takes, cal, trial, name)
            runs.append(
                validation(takes, measured, trial, name) | measured["resources"]
            )
        ui.check()
        return save(args.output, cal, takes, screened, runs)


def worker(args, ui):
    try:
        event = ("finished", run(args, ui))
    except Cancelled:
        event = ("cancelled", None)
    except HeadsetError as error:
        event = ("error", str(error))
    except Exception as error:  # noqa: BLE001
        event = (
            "error",
            f"{type(error).__name__} during the headset benchmark. Check devices and local services.",
        )
    finally:
        ui.takes = []
    ui.events.put(event)


class V3Window(Window):
    start_worker = staticmethod(worker)
    script = INTERVIEW

    def __init__(self, root, args):
        super().__init__(root, args)
        root.geometry("940x700")
        root.minsize(860, 640)
        self.progress.configure(maximum=len(INTERVIEW))
        self.text.configure(wraplength=795)
        self.hint.configure(wraplength=795)
        self.diff = tk.Text(
            self.text.master,
            height=4,
            wrap="word",
            font=("Segoe UI", 12),
            relief="flat",
            bg="#eff6f7",
            fg="#18364a",
            padx=10,
            pady=6,
        )
        self.diff.tag_configure("changed", foreground="#993f12", background="#ffe8ce")
        self.diff.tag_configure("removed", foreground="#952734", overstrike=True)
        self.play = ttk.Button(self.stop.master, text="Play mic", command=self.play_mic)
        self.all = ttk.Button(
            self.stop.master, text="Use remaining lines", command=self.confirm_all
        )
        self.player = None

    def idle(self):
        super().idle()
        self.root.title("MedFlow   •   Headset benchmark v3")
        self.phase.configure(text="16 exchanges   ·   One recording, four desktop runs")
        self.hint.configure(
            text="Start with 5 seconds of quiet. Read at normal, quiet and conversational levels when prompted. "
            "Close unrelated playback. Only metrics are saved."
        )
        if hasattr(self, "diff"):
            self.clear_review()

    def clear_review(self):
        self.diff.configure(state="normal")
        self.diff.delete("1.0", "end")
        self.diff.pack_forget()
        self.play.pack_forget()
        self.all.pack_forget()

    def meter_warning(self):
        if self.active and self.ui.db >= -3:
            self.level.configure(
                text="Near clipping   ·   Move the mic slightly farther away"
            )
        elif self.active and -95 < self.ui.db < -56:
            self.level.configure(text=f"Low input   ·   {self.ui.db:.0f} dBFS")

    def poll(self):
        super().poll()
        if not self.closing:
            self.meter_warning()
            if self.player and not self.player.is_alive():
                self.player = None
                self.play.configure(state="normal")

    def play_mic(self):
        if self.player:
            return
        take = self.ui.takes[self.index]
        ui = self.ui

        def play():
            try:
                with (
                    pa.PyAudio() as audio,
                    audio.open(
                        output=True,
                        format=pa.paInt16,
                        channels=2,
                        rate=DEVICE_RATE,
                        output_device_index=devices(audio)["Output"]["index"],
                    ) as out,
                ):
                    for mic, _ in take.blocks:
                        if (
                            ui.stop.is_set()
                            or self.review_data is None
                            or self.index != take.number - 1
                        ):
                            break
                        out.write(mic)
            except (OSError, HeadsetError):
                ui.events.put(
                    (
                        "show",
                        (
                            "Playback unavailable",
                            "Check your headset connection.",
                            None,
                            0,
                        ),
                    )
                )

        self.play.configure(state="disabled")
        self.player = Thread(target=play, daemon=True)
        self.player.start()

    def review(self, index):
        super().review(index)
        take = self.ui.takes[index]
        expected, observed = self.review_data
        a = expected[index].split()
        b = observed[index].split()
        self.diff.configure(state="normal")
        self.diff.delete("1.0", "end")
        for kind, i, j, start, end in SequenceMatcher(None, a, b).get_opcodes():
            if kind in ("replace", "delete"):
                self.diff.insert("end", " ".join(a[i:j]) + " ", "removed")
            if start < end:
                self.diff.insert(
                    "end", " ".join(b[start:end]) + " ", "changed" if kind != "equal" else ""
                )
        self.diff.configure(state="disabled")
        self.diff.pack(fill="x", before=self.hint, pady=8)
        pauses = take.diagnostics["internal_pauses_ms"]
        warnings = []
        if take.diagnostics["clipped_samples"]:
            warnings.append("clipping")
        if take.diagnostics["quiet_ms"] > 400:
            warnings.append("quiet speech")
        if take.diagnostics["possible_leakage"]:
            warnings.append("possible headset leakage")
        self.hint.configure(
            text=f"Longest pause {max(pauses, default=0)} ms   ·   "
            + (", ".join(warnings) or "No level warnings")
            + "\nCrossed out = missing from Whisper. Orange = recognized change. Edit what you actually said below."
        )
        self.play.pack(side="left", padx=8)
        self.all.pack(side="left")
        self.all.configure(text="Confirm all as shown")

    def confirm_all(self):
        if not self.review_data:
            return
        self.advance(len(INTERVIEW) - self.index)

    def advance(self, direction):
        super().advance(direction)
        if self.review_data is None:
            self.clear_review()
            self.text.configure(text="Preparing the model comparison…")
            self.hint.configure(
                text="You can leave your headset off during the replays."
            )

    def dashboard(self, report):
        self.code = 0 if report["passed"] else 1
        self.root.title("MedFlow   •   Headset benchmark v3   |   Results")
        self.phase.configure(
            text="All targets met" if report["passed"] else "Further tuning needed"
        )
        self.progress["value"] = len(INTERVIEW)
        self.text.pack_forget()
        panel = self.text.master
        self.hint.configure(
            text=f"Best measured run · {report['best_measured']}    |    Metrics saved to {self.args.output}"
        )
        table = ttk.Treeview(
            panel,
            columns=(
                "run",
                "models",
                "context",
                "facts",
                "held",
                "mic",
                "sys",
                "p95",
                "cpu",
                "peak",
            ),
            show="headings",
            height=4,
        )
        for key, label, width in zip(
            table["columns"],
            (
                "Run",
                "Mic / System",
                "Context",
                "Facts",
                "Held out",
                "Mic WER",
                "Sys WER",
                "p95 ms",
                "CPU",
                "MiB",
            ),
            (107, 108, 65, 58, 66, 75, 75, 62, 55, 52),
        ):
            table.heading(key, text=label)
            table.column(key, width=width, anchor="center", stretch=True)
        table.pack(fill="x", before=self.hint, pady=(0, 15))
        details = tk.Text(
            panel,
            height=9,
            wrap="word",
            font=("Segoe UI", 11),
            relief="flat",
            bg="#eff6f7",
            padx=10,
            pady=8,
        )
        details.pack(fill="both", expand=True, before=self.hint, pady=5)

        def select(_):
            if not table.selection():
                return
            row = report["runs"][int(table.selection()[0])]
            details.configure(state="normal")
            details.delete("1.0", "end")
            details.insert(
                "end",
                f"{row['name']}    ·    {row['premature']} premature requests    ·    {row['extra_answers']} extra answers\n",
            )
            for turn in row["turns"]:
                if turn["issues"]:
                    details.insert(
                        "end",
                        f"Turn {turn['turn']}    " + ", ".join(turn["issues"]) + "\n",
                    )
            details.configure(state="disabled")

        table.bind("<<TreeviewSelect>>", select)
        for i, r in enumerate(report["runs"]):
            c = r["settings"]
            table.insert(
                "",
                "end",
                iid=str(i),
                values=(
                    r["name"],
                    c["mic_model"] + " / " + c["system_model"],
                    f"{r['correct']}/16",
                    f"{r['facts_correct']}/16",
                    f"{r['holdout']['correct']}/4",
                    f"{r['mic_wer']:.1f}%",
                    f"{r['system_wer']:.1f}%",
                    round(r["p95_ms"]) if r["p95_ms"] else "—",
                    f"{r['decoder_cpu_pct']:.1f}%",
                    round(r["decoder_peak_mb"]),
                ),
            )
            if r["name"] == report["best_measured"]:
                table.selection_set(str(i))
        self.primary.configure(text="Close", command=self.close)


def launch(args):
    root = tk.Tk()
    window = V3Window(root, args)
    root.mainloop()
    return window.code
