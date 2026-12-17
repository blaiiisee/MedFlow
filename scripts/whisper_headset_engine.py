"""Run the live benchmark with the production decoder and desktop HTTP client."""

import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from itertools import product
from threading import Event, Thread
from time import monotonic, sleep
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from benchmark_desktop_live_suggestions import record_requests
from benchmark_whisper_context import local_backend
from whisper_headset_audio import DEVICE_RATE, MIC, SYSTEM, HeadsetError

from medflow import live_transcription as live
from medflow.recruiter_audio import ENHANCED


@dataclass(frozen=True)
class Settings:
    floor: float = live.DEFAULT_MIC_MIN_DBFS
    mic_ms: int = live.STAFFING_MIC_SILENCE_MS
    system_ms: int = live.STAFFING_SYSTEM_SILENCE_MS
    brief_ms: int = live.STAFFING_BRIEF_SILENCE_MS
    vocabulary: bool = False
    suppression: bool = False

    @property
    def prompt(self):
        return ENHANCED if self.vocabulary else live.STAFFING_VOCABULARY


def grid(floor):
    for values in product(
        dict.fromkeys([-42, floor]),
        (370, 500, 650),
        (300, 450, 600),
        (460, 600),
        (False, True),
        (False, True),
    ):
        yield Settings(*values)


def make_input(source, settings):
    options = SimpleNamespace(
        mic_min_dbfs=settings.floor,
        silence_ms=None,
        partial_ms=0,
        profile=live.STAFFING_PROFILE,
        json_lines=True,
    )
    device = {
        "defaultSampleRate": DEVICE_RATE,
        "maxInputChannels": 2,
        "isLoopbackDevice": source == SYSTEM,
    }
    with (
        patch.object(live, "STAFFING_MIC_SILENCE_MS", settings.mic_ms),
        patch.object(live, "STAFFING_SYSTEM_SILENCE_MS", settings.system_ms),
        patch.object(live, "STAFFING_BRIEF_SILENCE_MS", settings.brief_ms),
    ):
        return live.WindowsAudioInput(None, device, source, options)


@contextmanager
def decoder_options(settings):
    original = live.transcribe

    def transcribe(client, data, **kwargs):
        return original(
            client, data, **(kwargs | {"suppress_noise": settings.suppression})
        )

    with (
        patch.object(live, "transcribe", transcribe),
        patch.object(live, "STAFFING_VOCABULARY", settings.prompt),
    ):
        yield


@contextmanager
def desktop(harness, dotnet, check):
    """Stream JSON via stdin and an owner-only pipe. Files contain only harness settings."""
    with (
        local_backend() as (backend, session, requests),
        record_requests(backend) as (address, _),
    ):
        (harness.parent / "appsettings.json").write_text(
            json.dumps(
                {
                    "BackendBaseUrl": address,
                    "TranscriptionExecutable": str(harness.with_suffix(".exe")),
                }
            )
        )
        process = subprocess.Popen(
            [dotnet, harness, session],
            env=os.environ
            | {
                "DOTNET_ROOT": str(dotnet.resolve().parent),
                "MEDFLOW_BENCH_PIPE": uuid4().hex,
            },
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        ready = Event()
        starts = []

        def read():
            for line in process.stdout:
                if line.startswith("{"):
                    row = json.loads(line)
                    if row.get("bridge_ready"):
                        ready.set()
                    if "candidate_started_ms" in row:
                        starts.append(row["candidate_started_ms"])

        reader = Thread(target=read, daemon=True)
        reader.start()
        try:
            deadline = monotonic() + 30
            while not ready.wait(0.05):
                check()
                if process.poll() is not None or monotonic() > deadline:
                    raise HeadsetError(
                        "Desktop bridge failed to start. Check the desktop build and .NET 10."
                    )

            def send(event):
                process.stdin.write(json.dumps(event) + "\n")
                process.stdin.flush()

            yield send, requests, session, starts
            process.stdin.close()
            if process.wait(timeout=20):
                raise HeadsetError(
                    "The desktop did not finish processing the interview."
                )
        finally:
            if not process.stdin.closed:
                try:
                    process.stdin.close()
                except BrokenPipeError:
                    pass
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            reader.join(timeout=2)
            process.stdout.close()


@contextmanager
def pipeline(client, harness, dotnet, settings, check, *, processor=None):
    """Feed each native stereo packet to the actual capture queues in real time."""
    with (
        desktop(harness, dotnet, check) as (send, requests, session, starts),
        (processor.options() if processor else decoder_options(settings)),
    ):
        stopped = Event()
        inputs = [make_input(source, settings) for source in (MIC, SYSTEM)]
        if processor:
            processor.configure(*inputs)
        segments = []

        def deliver(kind, **fields):
            if kind == "segment":
                segments.append(fields | {"finished": monotonic() * 1000})
            send(dict(type=kind, **fields))

        def emit(kind, **fields):
            if processor:
                processor.dispatch(deliver,kind,fields)
            else:
                deliver(kind,**fields)

        for item in inputs:
            item.speech.on_start = lambda source, started: emit(
                "speech_started", source=source, started_ms=started
            )
        streams = [
            SimpleNamespace(is_active=lambda: True, stop_stream=lambda: None)
            for _ in inputs
        ]
        with patch.object(live, "emit_event", emit), ThreadPoolExecutor(1) as pool:
            task = pool.submit(
                live.listen,
                client,
                inputs[::-1],
                streams,
                stopped,
                json_lines=True,
                profile=live.STAFFING_PROFILE,
                finish_requested=stopped,
            )

            def feed(pair):
                check()
                if task.done():
                    task.result()
                    raise HeadsetError("The live decoder stopped early.")
                for device, data in zip(inputs, pair, strict=True):
                    device.capture(data, 0, None, 0)

            try:
                yield (
                    feed,
                    {
                        "segments": segments,
                        "requests": requests,
                        "session": session,
                        "starts": starts,
                    },
                )
            finally:
                stopped.set()
                task.result()
            # Allow the final HTTP round trip to finish before WPF cancels its writer.
            count = sum(
                s["source"] == SYSTEM and s["boundary"] == "pause" and bool(s["text"])
                for s in segments
            )
            deadline = monotonic() + 2
            while len(requests) < count and monotonic() < deadline:
                check()
                sleep(0.02)
            sleep(0.08)


def replay(takes, feed, progress):
    epoch = monotonic()
    offset = 0.0
    for take in takes:
        take.start = (epoch + offset) * 1000
        progress(take.number)
        for pair in take.blocks:
            offset += live.CAPTURE_MS / 1000
            sleep(max(0, epoch + offset - monotonic()))
            feed(pair)


def screen_channel(takes, settings, source, check):
    """Accelerated capture with no physical devices and no clock-based idle flush."""
    device = make_input(source, settings)
    channel = int(source == SYSTEM)
    jobs = []
    for index, take in enumerate(takes):
        for pair in take.blocks:
            check()
            device.capture(pair[channel], 0, None, 0)
            device.read_chunks(1)
            for job in device.consume_frames():
                if job.final:
                    jobs.append((index, job))
    jobs.extend((len(takes) - 1, job) for job in device.finish_jobs())
    return jobs


def screen(takes, client, floor, ui, assess):
    """Reuse identical segment decodes across threshold and pause combinations."""
    from dataclasses import asdict
    from hashlib import sha256

    boundaries, decoded, results = {}, {}, []
    for settings in grid(floor):
        predictions = [[[], []] for _ in takes]
        for channel, source in enumerate((MIC, SYSTEM)):
            key = (
                (source, settings.floor, settings.mic_ms)
                if channel == 0
                else (source, settings.system_ms, settings.brief_ms)
            )
            if key not in boundaries:
                boundaries[key] = screen_channel(takes, settings, source, ui.check)
            with decoder_options(settings):
                for index, job in boundaries[key]:
                    ui.check()
                    k = (
                        sha256(job.pcm).digest(),
                        settings.vocabulary,
                        settings.suppression,
                    )
                    if k not in decoded:
                        decoded[k] = live.transcribe_job(
                            client, job, prompt=settings.prompt
                        )[0]
                    if decoded[k]:
                        predictions[index][channel].append(decoded[k])
        metrics = assess(takes, predictions)
        results.append((settings, metrics))
        if len(results) % 4 == 0:
            ui.show(
                "Screening settings",
                f"Checked {len(results)} configurations using your recorded interview.",
            )

    def rank(pair):
        config, m = pair
        return (
            -m["facts_correct"],
            -m["correct"],
            m["extra_answers"],
            max(m["mic_wer"], m["system_wer"]),
            m["mic_wer"] + m["system_wer"],
            config.system_ms + config.brief_ms + config.mic_ms,
            sum(
                a != b
                for a, b in zip(asdict(config).values(), asdict(Settings()).values())
            ),
        )

    ordered = sorted(results, key=rank)
    finalists = [c for c, _ in ordered if c != Settings()][:2]
    return finalists, [dict(settings=asdict(config), **m) for config, m in ordered]
