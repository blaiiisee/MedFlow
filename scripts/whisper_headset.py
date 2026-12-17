"""Guided, local headset benchmark for the Windows desktop app."""

import json
import os
import tkinter as tk
from pathlib import Path
from queue import Empty, Queue
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import monotonic
from tkinter import ttk

import pyaudiowpatch as pa
import webrtcvad
from benchmark_desktop_live_suggestions import build_harness
from whisper_headset_audio import (
    BLOCK,
    CAPTURE_MS,
    SCRIPT,
    Headset,
    HeadsetError,
    Pacer,
    Take,
    calibration,
    candidate_audio,
    devices,
    speech_frame,
)
from whisper_headset_engine import Settings, pipeline, replay, screen
from whisper_headset_score import (
    assess,
    evaluate,
    ranking,
    recognized_questions,
    summary,
    words,
)

from medflow import live_transcription as live


class Cancelled(Exception):
    pass


class Controls:
    def __init__(self):
        self.stop = Event()
        self.pause = Event()
        self.repeat = Event()
        self.events = Queue()
        self.confirmed = Queue()
        self.db = -100

    def check(self):
        if self.stop.is_set():
            raise Cancelled()

    def meter(self, db):
        self.db = db

    def show(self, phase, text, seconds=None, number=0):
        self.events.put(("show", (phase, text, seconds, number)))

    def review(self, takes, recognized):
        self.events.put(("review", ([t.question for t in takes], recognized)))
        while True:
            self.check()
            try:
                corrected = self.confirmed.get(timeout=0.1)
                break
            except Empty:
                pass
        for t, question in zip(takes, corrected, strict=True):
            t.question = question


def interview(headset, clips, ui, feed, floor, script=None):
    takes = []
    interrupted = False
    for number, ((question, answer), clip) in enumerate(
        zip(script or SCRIPT, clips, strict=True), 1
    ):
        attempts = 0
        while True:
            attempts += 1
            if attempts > 1:
                interrupted = True
                headset.playback.clear()
                ui.show("Resetting line", "Wait for the recruiter line to appear.")
                for _ in range(30):
                    ui.check()
                    headset.read()
            ui.repeat.clear()
            while ui.pause.is_set():
                ui.check()
                headset.read()
            ui.show("Your turn", question, number=number)
            take = Take(number, question, answer, start=monotonic() * 1000)
            pacer = Pacer()
            vad = webrtcvad.Vad(2)
            quiet = 0
            playback_index = None
            while not (ui.pause.is_set() or ui.repeat.is_set()):
                ui.check()
                pair = headset.read()
                take.blocks.append(pair)
                feed(pair)
                db, voiced = speech_frame(pair[0], vad, floor)
                ui.meter(db)
                if playback_index is None:
                    quiet += int(voiced and db < live.DEFAULT_MIC_MIN_DBFS) * CAPTURE_MS
                    was_waiting = pacer.first is None
                    ready = pacer.observe(voiced, take.duration)
                    if was_waiting and pacer.first is not None:
                        ui.show("Listening", question, number=number)
                    if ready:
                        playback_index = len(take.blocks)
                        headset.play(clip)
                        ui.show(
                            "Candidate responding",
                            "Listen to the reply. The next line will appear automatically.",
                            number=number,
                        )
                    elif take.duration >= 30000:
                        raise HeadsetError(
                            "No clear end of speech within 30 seconds. Check microphone levels and retry."
                        )
                elif (
                    not headset.playback
                    and len(take.blocks) - playback_index
                    >= len(clip) / BLOCK + 1300 / CAPTURE_MS
                ):
                    take.finish(clip, playback_index, pacer)
                    take.diagnostics.update(quiet_ms=quiet, attempts=attempts)
                    takes.append(take)
                    break
            if len(takes) == number:
                break
    return takes, interrupted


def report_results(path, cal, takes, results, screened):
    best = min(results, key=ranking)
    # Explicit allowlist. Never serialize a Take, decoder event, HTTP payload or user-entered text.
    data = {
        "calibration": cal,
        "measurements": [t.diagnostics for t in takes],
        "runs": results,
        "screening": screened,
        "best_measured": best["name"],
        "recommended_settings": best["settings"] if best["passed"] else None,
        "passed": best["passed"],
    }
    md = summary(results) + "\n## Microphone calibration\n\n"
    md += "\n".join(f"- {k.replace('_', ' ')} = {v}" for k, v in cal.items())
    md += f"\n\nScreened {len(screened)} configurations. Full desktop results determine the recommendation.\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as output:
        output.write(json.dumps(data, indent=2, allow_nan=False))
    with path.with_suffix(".md").open("x", encoding="utf-8") as output:
        output.write(md)
    return best


def run(args, ui):
    if args.output.exists() or args.output.with_suffix(".md").exists():
        raise HeadsetError(
            "Choose a fresh --output filename. The previous results are already saved."
        )
    executable = (
        Path(os.environ["LOCALAPPDATA"])
        / "MedFlow/whisper.cpp/bin/Release/whisper-server.exe"
    )
    model = args.models / "ggml-base.en-q8_0.bin"
    if not all(
        path.is_file() for path in (args.dotnet, args.desktop, model, executable)
    ):
        raise HeadsetError(
            "Check the desktop build, .NET 10, whisper-server and base.en-q8_0 installation."
        )
    ui.show(
        "Preparing interview",
        "Preparing the desktop and candidate voice. Recording starts at room calibration.",
    )
    with TemporaryDirectory(prefix="medflow-headset-") as directory:
        harness = build_harness(Path(directory), args.desktop.resolve(), args.dotnet)
        ui.check()
        clips = candidate_audio()
        ui.check()
        with live.whisper_server(
            executable, model, "en", live.STAFFING_THREADS
        ) as client:

            def measure(config, index):
                ui.show("Starting replay", f"Loading desktop configuration {index}.")
                with pipeline(client, harness, args.dotnet, config, ui.check) as (
                    feed,
                    run_data,
                ):
                    replay(
                        takes,
                        feed,
                        lambda n: ui.show(
                            index,
                            "Replaying your captured interview in memory.",
                            number=n,
                        ),
                    )
                return run_data

            ui.check()
            with pipeline(client, harness, args.dotnet, Settings(), ui.check) as (
                feed,
                baseline,
            ):
                with pa.PyAudio() as audio:
                    endpoints = devices(audio)
                    ui.check()
                    with Headset(audio, endpoints) as headset:
                        cal = calibration(headset, ui)
                        takes, interrupted = interview(
                            headset, clips, ui, feed, cal["calibrated_floor_dbfs"]
                        )
                ui.show(
                    "Capture complete", "Microphone closed. Finalizing your transcript."
                )
            ui.meter(-100)
            if interrupted:
                # A partial line may already be in the desktop's pending transcript.
                # Rebuild the baseline from just the retained attempts.
                baseline = measure(Settings(), "Baseline replay")
            ui.review(takes, recognized_questions(takes, baseline))
            results = [
                evaluate(
                    takes,
                    baseline,
                    Settings(),
                    "Baseline replay" if interrupted else "Live baseline",
                )
            ]
            ui.show(
                "Screening settings",
                "Checking acoustic thresholds and decoding options.",
            )
            finalists, screened = screen(
                takes, client, cal["calibrated_floor_dbfs"], ui, assess
            )
            for i, config in enumerate(finalists, 1):
                name = f"Alternative {i}"
                measured = measure(config, name)
                results.append(evaluate(takes, measured, config, name))
            ui.check()
            best = report_results(args.output, cal, takes, results, screened)
            return best


def worker(args, ui):
    try:
        best = run(args, ui)
        ui.events.put(("finished", best))
    except Cancelled:
        ui.events.put(("cancelled", None))
    except HeadsetError as error:
        ui.events.put(("error", str(error)))
    except Exception as error:  # noqa: BLE001 - Tk must recover without printing exception contents
        # Avoid exception strings containing transcripts or response bodies.
        ui.events.put(
            (
                "error",
                f"{type(error).__name__} during the benchmark. Check audio devices and local services.",
            )
        )


class Window:
    def __init__(self, root, args):
        self.root, self.args = root, args
        self.active = False
        self.closing = False
        self.code = 1
        self.ui = Controls()
        root.title("MedFlow   •   Headset benchmark")
        root.geometry("790x560")
        root.minsize(720, 520)
        root.configure(bg="#f4f7f8")
        style = ttk.Style()
        style.theme_use("clam")
        style.configure(
            "TProgressbar", background="#087c76", troughcolor="#dce7eb", borderwidth=0
        )
        style.configure("TButton", font=("Segoe UI", 11), padding=(15, 8))
        style.configure(
            "Primary.TButton", background="#006962", foreground="white", borderwidth=0
        )
        style.map(
            "Primary.TButton",
            background=[("active", "#00514d"), ("disabled", "#688583")],
        )
        frame = tk.Frame(root, bg="#f4f7f8")
        frame.pack(fill="both", expand=True, padx=32, pady=24)

        def label(parent, size, bold=False, color="#18364a", **kwargs):
            return tk.Label(
                parent,
                bg=parent["bg"],
                fg=color,
                anchor="w",
                justify="left",
                font=("Segoe UI", size, "bold" if bold else "normal"),
                **kwargs,
            )

        self.step = label(
            frame, 11, True, "#006962", text="MEDFLOW     /     LOGI USB HEADSET"
        )
        self.step.pack(fill="x")
        self.progress = ttk.Progressbar(frame, maximum=len(SCRIPT))
        self.progress.pack(fill="x", pady=(10, 20))
        self.phase = label(frame, 15, True)
        self.phase.pack(fill="x")
        panel = tk.Frame(frame, bg="white", padx=22, pady=14)
        panel.pack(fill="both", expand=True, pady=(10, 12))
        self.text = label(panel, 18, True, wraplength=650)
        self.text.pack(fill="both", expand=True)
        self.hint = label(panel, 11, False, "#3c5c68", wraplength=650)
        self.hint.pack(fill="x")
        self.edit = ttk.Entry(panel, font=("Segoe UI", 13))
        self.level = label(frame, 10, text="Microphone idle")
        self.level.pack(fill="x")
        self.meter = ttk.Progressbar(frame, maximum=75)
        self.meter.pack(fill="x", pady=(5, 18))
        buttons = tk.Frame(frame, bg=frame["bg"])
        buttons.pack(fill="x")
        self.primary = ttk.Button(
            buttons, text="Start", command=self.start, style="Primary.TButton"
        )
        self.primary.pack(side="right")
        self.back = ttk.Button(buttons, text="Repeat line", command=self.repeat)
        self.back.pack(side="left", padx=(0, 8))
        self.pause = ttk.Button(buttons, text="Pause", command=self.toggle)
        self.pause.pack(side="left")
        self.stop = ttk.Button(buttons, text="Stop", command=self.cancel)
        self.stop.pack(side="left", padx=8)
        self.idle()
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(60, self.poll)

    def idle(self):
        self.root.title("MedFlow   •   Headset benchmark")
        self.active = False
        self.edit.pack_forget()
        self.edit.delete(0, "end")
        self.review_data = None
        self.primary.configure(text="Start", state="normal", command=self.start)
        self.back.configure(text="Repeat line", state="disabled", command=self.repeat)
        self.pause.configure(text="Pause", state="disabled")
        self.stop.configure(state="disabled")
        self.phase.configure(text="12 exchanges   ·   About 2 minutes of speaking")
        self.text.configure(
            text="Read each recruiter line naturally. Pause or correct yourself as you normally would."
        )
        self.hint.configure(
            text="Start with 5 seconds of quiet, then read the calibration sentence. "
            "The candidate answers after 1.2 seconds of quiet. Close unrelated playback. Only metrics are saved."
        )
        self.progress["value"] = 0

    def start(self):
        self.ui = self.controls()
        self.active = True
        self.primary.configure(state="disabled")
        self.stop.configure(state="normal")
        self.hint.configure(text="Audio and transcripts stay in memory.")
        Thread(target=self.start_worker, args=(self.args, self.ui), daemon=False).start()

    controls = Controls
    start_worker = staticmethod(worker)
    script = SCRIPT

    def repeat(self):
        self.ui.repeat.set()

    def toggle(self):
        if self.ui.pause.is_set():
            self.ui.pause.clear()
            self.pause.configure(text="Pause")
        else:
            self.ui.pause.set()
            self.pause.configure(text="Resume")
            self.phase.configure(text="Paused")
            self.text.configure(text="Resume to restart this line.")
            self.hint.configure(text="Paused audio is discarded.")

    def cancel(self):
        self.ui.stop.set()
        self.phase.configure(text="Stopping and releasing audio…")
        self.stop.configure(state="disabled")
        self.primary.configure(state="disabled")
        self.back.configure(state="disabled")
        self.pause.configure(state="disabled")

    def close(self):
        if self.active:
            self.closing = True
            self.cancel()
        else:
            self.root.destroy()

    def show(self, phase, text, seconds, number):
        if self.ui.pause.is_set() or self.ui.stop.is_set():
            return
        self.root.title(f"MedFlow   •   Headset benchmark   |   {phase}")
        self.step.configure(
            text=f"MEDFLOW     /     {number} OF {len(self.script)}"
            if number
            else "MEDFLOW     /     LOGI USB HEADSET"
        )
        self.progress["value"] = number
        self.phase.configure(
            text=phase if seconds is None else f"{phase}   ·   {seconds:.1f} s"
        )
        self.text.configure(text=text)
        listening = phase in ("Listening", "Your turn", "Candidate responding")
        self.back.configure(state="normal" if listening else "disabled")
        self.pause.configure(state="normal" if listening else "disabled")
        self.hint.configure(
            text="Speak naturally. The candidate will answer automatically."
            if listening
            else "Audio and transcripts stay in memory. Only metrics are saved."
        )

    def review(self, index):
        self.root.title("MedFlow   •   Headset benchmark   |   Review")
        self.index = index
        expected, observed = self.review_data
        self.phase.configure(
            text=f"Review your wording   ·   {index + 1} of {len(expected)}"
        )
        self.text.configure(text=self.script[index][0])
        self.hint.configure(
            text="Whisper heard “"
            + (observed[index][:170] or "No words detected")
            + "”\nEdit the line below to match what you actually said."
        )
        self.edit.pack(fill="x", pady=8)
        self.edit.delete(0, "end")
        self.edit.insert(0, expected[index])
        self.edit.focus_set()
        self.primary.configure(
            text="Compare settings" if index == len(expected) - 1 else "Confirm line",
            command=lambda: self.advance(1),
            state="normal",
        )
        self.back.configure(
            text="Previous",
            state="normal" if index else "disabled",
            command=lambda: self.advance(-1),
        )
        self.pause.configure(state="disabled")
        self.progress["value"] = index + 1

    def advance(self, direction):
        value = self.edit.get().strip()
        if not words(value) or len(value) > 500:
            self.hint.configure(text="Enter the words you spoke, up to 500 characters.")
            return
        self.review_data[0][self.index] = value
        index = self.index + direction
        if index < len(self.review_data[0]):
            self.review(index)
        else:
            self.ui.confirmed.put(self.review_data[0])
            self.review_data = None
            self.edit.delete(0, "end")
            self.edit.pack_forget()
            self.primary.configure(state="disabled")
            self.back.configure(state="disabled")

    def poll(self):
        while not self.ui.events.empty():
            event, value = self.ui.events.get()
            if event == "show":
                self.show(*value)
            elif event == "review":
                self.review_data = value
                self.review(0)
            else:
                self.idle()
                self.ui = Controls()
                if self.closing:
                    self.root.destroy()
                    return
                if event == "finished":
                    if hasattr(self,"dashboard"):
                        self.dashboard(value)
                        continue
                    self.root.title("MedFlow   •   Headset benchmark   |   Results")
                    self.code = 0 if value["passed"] else 1
                    self.phase.configure(
                        text="All targets met"
                        if value["passed"]
                        else "Further tuning needed"
                    )
                    latency = value["p95_ms"]
                    delay = "unavailable" if latency is None else f"{latency:.0f} ms"
                    self.text.configure(
                        text=f"Best run · {value['name']}\n{value['correct']}/12 correct requests   ·   p95 {delay}\n"
                        f"Mic WER {value['mic_wer']:.1f}%   ·   Candidate WER {value['system_wer']:.1f}%"
                    )
                    self.hint.configure(
                        text=f"Metrics saved to {self.args.output} and its Markdown summary."
                    )
                    self.primary.configure(text="Close", command=self.close)
                    self.progress["value"] = len(SCRIPT)
                elif event == "error":
                    self.root.title("MedFlow   •   Headset benchmark   |   Retry")
                    self.phase.configure(text="Unable to complete the test")
                    self.text.configure(text=value)
                else:
                    self.phase.configure(text="Stopped   ·   Recording discarded")
        db = self.ui.db
        self.meter["value"] = max(0, 75 + db)
        self.level.configure(
            text=f"Microphone   {db:.0f} dBFS"
            if self.active and db > -100
            else "Microphone idle"
        )
        self.root.after(60, self.poll)


def launch(args):
    root = tk.Tk()
    window = Window(root, args)
    root.mainloop()
    return window.code
