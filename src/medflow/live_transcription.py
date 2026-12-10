"""Transcribe Windows playback and microphone audio with a local whisper.cpp model."""

import argparse
import json
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from datetime import datetime
from io import BytesIO
from math import ceil
import os
from pathlib import Path
from queue import Empty, Full, Queue
import re
import socket
from struct import Struct
import subprocess
import sys
from threading import Event, Thread
from time import monotonic, monotonic_ns, sleep
from uuid import uuid4
import wave

import httpx2

from medflow.audio_turns import PauseScheduler

RATE = 16_000
FRAME_MS = 10
CAPTURE_MS = 20
DEFAULT_MIC_SILENCE_MS = 380
DEFAULT_SYSTEM_SILENCE_MS = 480
DEFAULT_THREADS = min(6, os.cpu_count() or 1)
STAFFING_PROFILE = "staffing-balanced"
STAFFING_MIC_SILENCE_MS = 370
STAFFING_SYSTEM_SILENCE_MS = 460
STAFFING_THREADS = min(8, os.cpu_count() or 1)
STAFFING_VOCABULARY = (
    "Healthcare staffing interview: work history, job role, referral queue, shift coverage, "
    "start date, annual base pay, notice period, certifications, references, interview panel."
)
FRAME_BYTES = RATE * FRAME_MS // 1_000 * 2
PCM_FRAME = Struct(f"<{FRAME_BYTES // 2}h")
MAX_TURN_FRAMES = 20_000 // FRAME_MS
SILENCE = bytes(FRAME_BYTES)
DEFAULT_MIC_MIN_DBFS = -42.0
NON_SPEECH = re.compile(
    r"[\[(]\s*(?:blank_audio|silence|beep(?:ing)?|music|noise|background noise|inaudible|dog barking)\s*[\])]",
    re.I,
)


def speech_detector(vad, min_dbfs=None):
    if min_dbfs is None:
        return lambda frame: vad.is_speech(frame, RATE)

    # Compare frame energy against the equivalent RMS amplitude in signed PCM.
    min_energy = (32768 * 10 ** (min_dbfs / 20)) ** 2 * (FRAME_BYTES // 2)

    def is_speech(frame):
        voiced = vad.is_speech(frame, RATE)
        return voiced and sum(sample * sample for sample in PCM_FRAME.unpack(frame)) >= min_energy

    return is_speech


@dataclass(frozen=True)
class TranscriptJob:
    source: str
    turn: int
    timestamp: str
    pcm: bytes
    final: bool
    started_ms: int
    boundary: str | None
    paused_ms: int | None


class SpeechBuffer:
    """Keep provisional text separate from audio finalized by a pause."""

    def __init__(self, source, is_speech, silence_ms, partial_ms, *, preserve_pauses=False):
        self.source = source
        self.is_speech = is_speech
        self.silence_frames = silence_ms // FRAME_MS
        self.partial_frames = partial_ms // FRAME_MS
        self.pause = PauseScheduler(self.silence_frames)
        self.preroll = deque(maxlen=200 // FRAME_MS)
        self.frames = []
        self.turn = 0
        self.timestamp = ""
        self.started_ms = 0
        self.preserve_pauses = preserve_pauses
        self.chunk_has_speech = False

    def observe(self, frame):
        speech = self.is_speech(frame)
        event = self.pause.observe(speech)
        if event == "speech_started":
            self.turn += 1
            self.timestamp = datetime.now().strftime("%H:%M:%S")
            self.started_ms = monotonic_ns() // 1_000_000
            self.frames.extend(self.preroll)
            self.preroll.clear()
        elif not self.frames and not self.pause.active and event != "commit":
            self.preroll.append(frame)
            return None

        self.frames.append(frame)
        self.chunk_has_speech |= speech
        reached_limit = len(self.frames) == MAX_TURN_FRAMES
        if event == "commit" or reached_limit:
            trailing = self.silence_frames - 100 // FRAME_MS if event == "commit" else 0
            boundary = "pause" if event == "commit" else "limit"
            job = self.job(final=True, trim_frames=max(0, trailing), boundary=boundary)
            self.frames.clear()
            self.chunk_has_speech = False
            if not self.preserve_pauses:
                self.pause = PauseScheduler(self.silence_frames)
            return job
        if speech and self.partial_frames and len(self.frames) % self.partial_frames == 0:
            return self.job(final=False)
        return None

    def job(self, *, final, trim_frames=0, boundary=None):
        paused_ms = monotonic_ns() // 1_000_000 if boundary == "pause" else None
        frames = self.frames[:-trim_frames] if trim_frames else self.frames
        if self.preserve_pauses and not self.chunk_has_speech:
            frames = []
        return TranscriptJob(self.source, self.turn, self.timestamp, b"".join(frames), final,
                             self.started_ms, boundary, paused_ms)


class WindowsAudioInput:
    def __init__(self, audio, device, source, options):
        import numpy as np
        import pyaudiowpatch as pa
        import soxr
        import webrtcvad

        self.np = np
        self.pa = pa
        self.audio = audio
        self.device = device
        self.channels = device["maxInputChannels"]
        self.rate = int(device["defaultSampleRate"])
        self.resampler = soxr.ResampleStream(self.rate, RATE, 1, dtype="int16", quality="LQ")
        self.chunks = Queue(maxsize=100)
        self.overflow = Event()
        self.pcm = bytearray()
        self.last_chunk = monotonic()
        is_system = device["isLoopbackDevice"]
        mic_floor = None if is_system else options.mic_min_dbfs
        if options.profile == STAFFING_PROFILE:
            default_silence = STAFFING_SYSTEM_SILENCE_MS if is_system else STAFFING_MIC_SILENCE_MS
        else:
            default_silence = DEFAULT_SYSTEM_SILENCE_MS if is_system else DEFAULT_MIC_SILENCE_MS
        detector = speech_detector(webrtcvad.Vad(2), mic_floor)
        self.speech = SpeechBuffer(source, detector, options.silence_ms or default_silence, options.partial_ms,
                                   preserve_pauses=options.json_lines)

    def open(self):
        return self.audio.open(format=self.pa.paInt16, channels=self.channels, rate=self.rate,
                               input=True, input_device_index=self.device["index"],
                               frames_per_buffer=self.rate * CAPTURE_MS // 1_000, start=False,
                               stream_callback=self.capture)

    def capture(self, data, _frame_count, _time_info, status):
        # PortAudio calls this on its audio thread. Keep it independent of decoding.
        try:
            self.chunks.put_nowait(data)
        except Full:
            self.overflow.set()
        if self.overflow.is_set() or status & self.pa.paInputOverflow:
            self.overflow.set()
            return None, self.pa.paAbort
        return None, self.pa.paContinue

    def consume_frames(self):
        while len(self.pcm) >= FRAME_BYTES:
            frame = bytes(self.pcm[:FRAME_BYTES])
            del self.pcm[:FRAME_BYTES]
            if job := self.speech.observe(frame):
                yield job

    def read_jobs(self):
        if self.overflow.is_set():
            raise RuntimeError(f"{self.speech.source} capture overflowed. Restart transcription.")
        for _ in range(10):
            try:
                data = self.chunks.get_nowait()
            except Empty:
                break
            self.last_chunk = monotonic()
            samples = self.np.frombuffer(data, dtype="<i2").reshape(-1, self.channels)
            mono = samples.mean(axis=1, dtype=self.np.float32).astype(self.np.int16)
            self.pcm.extend(self.resampler.resample_chunk(mono).tobytes())

        yield from self.consume_frames()

        # Some render endpoints stop delivering packets when playback goes idle.
        idle_limit = self.speech.silence_frames * FRAME_MS / 1_000 + 0.15
        if self.speech.pause.active and monotonic() - self.last_chunk >= idle_limit:
            tail = self.resampler.resample_chunk(self.np.empty(0, dtype=self.np.int16), last=True)
            self.pcm.extend(tail.tobytes())
            self.resampler.clear()
            self.pcm.extend(bytes(-len(self.pcm) % FRAME_BYTES))
            yield from self.consume_frames()
            while self.speech.pause.active:
                if job := self.speech.observe(SILENCE):
                    yield job


@contextmanager
def whisper_server(executable, model, language, threads):
    # Use a private route to verify readiness of the specific process we started.
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    route = f"/{uuid4().hex}"
    command = [str(executable), "-m", str(model), "-l", language, "-t", str(threads),
               "--no-gpu", "--host", "127.0.0.1", "--port", str(port), "--request-path", route]
    process = subprocess.Popen(command, cwd=executable.parent, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        with httpx2.Client(base_url=f"http://127.0.0.1:{port}{route}/", trust_env=False) as client:
            deadline = monotonic() + 20
            while process.poll() is None and monotonic() < deadline:
                try:
                    if client.get("health", timeout=0.5).is_success:
                        break
                except httpx2.TransportError:
                    pass
                sleep(0.1)
            else:
                raise RuntimeError("whisper-server could not start. Check that the executable and model are compatible.")
            yield client
    finally:
        process.kill()
        process.wait()


def transcribe(client, pcm, *, audio_context=None, filter_noise=False, suppress_noise=False,
               temperature_increment=None, no_timestamps=False, prompt=None, beam_size=None):
    wav = BytesIO()
    with wave.open(wav, "wb") as writer:
        writer.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        writer.writeframes(pcm)
    options = {"response_format": "json"}
    if audio_context is not None:
        options["audio_ctx"] = str(audio_context)
    if suppress_noise:
        options["suppress_nst"] = "true"
    if temperature_increment is not None:
        options["temperature_inc"] = str(temperature_increment)
    if no_timestamps:
        options["no_timestamps"] = "true"
    if prompt:
        options["prompt"] = prompt
    if beam_size is not None:
        options["beam_size"] = str(beam_size)
    response = client.post("inference", files={"file": ("segment.wav", wav.getvalue(), "audio/wav")},
                           data=options, timeout=10)
    response.raise_for_status()
    text = " ".join(response.json()["text"].split())
    if text in {"[BLANK_AUDIO]", "[ Silence ]"} or (filter_noise and NON_SPEECH.fullmatch(text)):
        return ""
    return text


def emit_event(kind, **fields):
    print(json.dumps({"type": kind, **fields}), flush=True)


def dialogue_audio_context(pcm_bytes):
    """Size Whisper's 20 ms encoder context to the clip, with room for trailing speech."""
    audio_ms = pcm_bytes * 1000 / (2 * RATE)
    return min(1500, max(320, ceil((audio_ms + 1400) / 20)))


def transcribe_job(client, job, *, prompt=None):
    if not job.pcm:
        return "", 0.0
    started = monotonic_ns()
    text = transcribe(client, job.pcm, audio_context=dialogue_audio_context(len(job.pcm)),
                      no_timestamps=True, filter_noise=True, prompt=prompt)
    return text, (monotonic_ns() - started) / 1_000_000


def listen(client, inputs, streams, stop, *, json_lines, profile="default"):
    finals = deque()
    partials = {}  # One pending preview per source, superseded by its next preview or final.
    last_preview = {}
    pending = None
    with ThreadPoolExecutor(max_workers=1) as worker:
        while not stop.is_set():
            for source, stream in zip(inputs, streams, strict=True):
                for job in source.read_jobs():
                    if job.final:
                        partials.pop(job.source, None)
                        finals.append(job)
                    else:
                        partials[job.source] = (job, source.speech)
                if not stream.is_active():
                    raise RuntimeError(f"{source.speech.source} capture stopped. Check the audio device and restart.")
            if len(finals) > 16:
                raise RuntimeError("Transcription fell behind. Try a faster model or disable previews with --partial-ms 0.")

            if pending is not None and pending[0].done():
                future, job, speech = pending
                text, transcription_ms = future.result()
                current_preview = speech is not None and speech.pause.active and speech.turn == job.turn
                if json_lines:
                    emit_event("segment", source=job.source, timestamp=job.timestamp, started_ms=job.started_ms,
                               boundary=job.boundary, text=text, paused_ms=job.paused_ms,
                               transcription_ms=transcription_ms)
                elif text and (job.final or (current_preview and last_preview.get(job.source) != (job.turn, text))):
                    label = job.source if job.final else f"{job.source} (partial)"
                    print(f"[{job.timestamp}] {label}: {text}", flush=True)
                    last_preview[job.source] = (job.turn, text)
                pending = None

            if pending is None and (finals or partials):
                if finals:
                    job, speech = finals.popleft(), None
                else:
                    source = next(iter(partials))
                    job, speech = partials.pop(source)
                if profile == STAFFING_PROFILE:
                    future = worker.submit(transcribe_job, client, job, prompt=STAFFING_VOCABULARY)
                else:
                    future = worker.submit(transcribe_job, client, job)
                pending = future, job, speech
            sleep(0.01)


def main():
    install = Path(os.environ.get("LOCALAPPDATA", "")) / "MedFlow" / "whisper.cpp"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=("system", "mic", "both"), default="system")
    parser.add_argument("--system-device", type=int, help="WASAPI loopback input index")
    parser.add_argument("--mic-device", type=int, help="WASAPI microphone input index")
    parser.add_argument("--list-devices", action="store_true")
    parser.add_argument("--json-lines", action="store_true", help="Emit final segments as JSON and stop on stdin EOF.")
    parser.add_argument("--whisper-server", type=Path, default=install / "bin" / "Release" / "whisper-server.exe")
    parser.add_argument("--model", type=Path, default=install / "models" / "ggml-base.en-q8_0.bin")
    parser.add_argument("--language", default="en")
    parser.add_argument("--profile", choices=("default", STAFFING_PROFILE), default="default",
                        help="Use the healthcare staffing vocabulary and its audio settings.")
    parser.add_argument("--threads", type=int, help="Override the selected profile's decoder thread count.")
    parser.add_argument("--silence-ms", type=int,
                        help=f"Override the pause for both sources (mic: {DEFAULT_MIC_SILENCE_MS} ms, "
                             f"system: {DEFAULT_SYSTEM_SILENCE_MS} ms)")
    parser.add_argument("--mic-min-dbfs", type=float, default=DEFAULT_MIC_MIN_DBFS,
                        help=f"Microphone speech level floor in dBFS (default: {DEFAULT_MIC_MIN_DBFS:g})")
    parser.add_argument("--partial-ms", type=int, default=0, help="Optional preview interval. Default: final lines only")
    options = parser.parse_args()
    if options.threads is None:
        options.threads = STAFFING_THREADS if options.profile == STAFFING_PROFILE else DEFAULT_THREADS
    if sys.platform != "win32":
        parser.error("Live playback capture requires Windows WASAPI.")
    silence_ms = options.silence_ms
    if (options.threads < 1 or options.partial_ms < 0 or options.partial_ms % FRAME_MS
            or (silence_ms is not None and (silence_ms < FRAME_MS or silence_ms % FRAME_MS))):
        parser.error(f"Threads must be positive and intervals must be multiples of {FRAME_MS} ms. Silence must be positive.")
    if not -90 <= options.mic_min_dbfs < 0:
        parser.error("The microphone floor must be at least -90 dBFS and below 0 dBFS.")
    if options.json_lines and options.partial_ms:
        parser.error("JSON output supports final segments only.")
    stop = Event()

    def stop_on_input():
        try:
            os.read(sys.stdin.fileno(), 1)
        finally:
            stop.set()
    try:
        import pyaudiowpatch as pa
        with ExitStack() as stack:
            audio = stack.enter_context(pa.PyAudio())
            wasapi = audio.get_host_api_info_by_type(pa.paWASAPI)
            devices = {
                device["index"]: device
                for device in audio.get_device_info_generator_by_host_api(host_api_index=wasapi["index"])
                if device["maxInputChannels"] > 0
            }
            if not devices:
                raise RuntimeError("Windows exposes no WASAPI inputs in this session. Connect or enable a playback or microphone device.")
            if options.list_devices:
                for index, device in devices.items():
                    kind = "system" if device["isLoopbackDevice"] else "mic"
                    print(f"{index:3} {kind:6} {device['name']}")
                return 0

            executable, model = options.whisper_server.resolve(), options.model.resolve()
            for required in (executable, model):
                if not required.is_file():
                    raise RuntimeError(f"Required file was not found: {required}")

            sources = []
            for kind, index, label in (("system", options.system_device, "System"),
                                       ("mic", options.mic_device, "Microphone")):
                if options.source not in (kind, "both"):
                    continue
                if index is None:
                    if kind == "system" and wasapi["defaultOutputDevice"] >= 0:
                        index = audio.get_default_wasapi_loopback()["index"]
                    elif kind == "mic":
                        index = wasapi["defaultInputDevice"]
                device = devices.get(index)
                if device is None or device["isLoopbackDevice"] != (kind == "system"):
                    raise RuntimeError(f"Select a WASAPI {kind} input from --list-devices.")
                sources.append(WindowsAudioInput(audio, device, label, options))

            client = stack.enter_context(whisper_server(executable, model, options.language, options.threads))
            streams = [stack.enter_context(source.open()) for source in sources]
            for source, stream in zip(sources, streams, strict=True):
                stream.start_stream()
                print(f"Listening to {source.speech.source}: {source.device['name']}", file=sys.stderr, flush=True)
            if options.json_lines:
                emit_event("ready")
                Thread(target=stop_on_input, daemon=True).start()
            listen(client, sources, streams, stop, json_lines=options.json_lines, profile=options.profile)
    except KeyboardInterrupt:
        return 0
    except ImportError:
        message = "Install Windows audio support with: uv sync --extra windows-audio"
        if options.json_lines:
            emit_event("error", message=message)
        else:
            print(message, file=sys.stderr)
        return 1
    except (RuntimeError, OSError, ValueError, httpx2.HTTPError) as error:
        if options.json_lines:
            emit_event("error", message=str(error))
        else:
            print(f"Transcription stopped: {error}", file=sys.stderr)
        return 1
