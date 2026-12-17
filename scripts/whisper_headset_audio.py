"""Live headset capture, independent pacing and acoustic measurements."""

from collections import deque
from contextlib import ExitStack
from dataclasses import dataclass, field
from queue import Empty, Full, Queue
from time import monotonic

import numpy as np
import pyaudiowpatch as pa
import soxr
import webrtcvad
from benchmark_whisper_audio import DEVICE_RATE, trim
from recruiter_whisper_cpp_replay import synthesize

from medflow.live_transcription import CAPTURE_MS, RATE
from medflow.recruiter_audio import level

MIC, SYSTEM = "Microphone", "System"
SAMPLES = DEVICE_RATE * CAPTURE_MS // 1000
BLOCK = SAMPLES * 4
SCRIPT = (
    ("Hi, I'm calling from Xenon Health. Is now a good time?", "Yes, absolutely."),
    (
        "Could you walk me through your anesthesia experience?",
        "I've been practicing for fifteen years.",
    ),
    (
        "Are you currently working as a certified registered nurse anesthetist?",
        "Yes, I am.",
    ),
    ("When does your ACLS certification expire?", "September of next year."),
    (
        "Are you licensed in both Florida and Texas?",
        "Florida only. My Texas application is pending.",
    ),
    (
        "Would you consider a rate of two hundred twenty-five dollars per hour?",
        "I was hoping for two hundred fifty.",
    ),
    ("What's the earliest date you could start?", "January fifteenth."),
    (
        "Would you be available on weekends or overnight shifts?",
        "Weekends, yes. Overnight shifts, no.",
    ),
    ("Just to clarify, you said thirteen years, correct?", "Actually, fifteen years."),
    ("And would you be comfortable working independently?", "Yes."),
    (
        "Do you have any concerns about the compensation or the schedule?",
        "Does the compensation include malpractice coverage?",
    ),
    (
        "Is there anything else you'd like me to clarify before we proceed?",
        "How long does credentialing usually take?",
    ),
)


class HeadsetError(Exception):
    """Only fixed, non-sensitive messages are displayed to the user."""


def devices(audio):
    api = audio.get_host_api_info_by_type(pa.paWASAPI)
    endpoints = list(
        audio.get_device_info_generator_by_host_api(host_api_index=api["index"])
    )

    def select(kind, channels, loopback):
        matches = [
            d
            for d in endpoints
            if "logi usb headset" in d["name"].lower()
            and d[channels] == 2
            and int(d["defaultSampleRate"]) == DEVICE_RATE
            and bool(d["isLoopbackDevice"]) == loopback
        ]
        if len(matches) != 1:
            raise HeadsetError(
                f"Connect one 48 kHz stereo Logi USB Headset. Check its {kind}."
            )
        return matches[0]

    return {
        MIC: select("microphone", "maxInputChannels", False),
        SYSTEM: select("loopback", "maxInputChannels", True),
        "Output": select("speakers", "maxOutputChannels", False),
    }


def mono(data):
    return np.frombuffer(data, "<i2").reshape(-1, 2).mean(axis=1, dtype=np.float32)


def calibrate(room, voice):
    if len(voice) < 15:
        raise HeadsetError(
            "Too little speech detected. Check mute and read the calibration line again."
        )
    ambient = float(np.percentile(room, 95))
    quiet = float(np.percentile(voice, 15))
    typical = float(np.median(voice))
    if typical - ambient < 3:
        raise HeadsetError(
            "Speech was too close to the room level. Move the mic closer and retry."
        )
    floor = float(np.clip(min(ambient + 6, quiet - 3), -55, -30))
    return {
        "room_p95_dbfs": round(ambient, 1),
        "speech_dbfs": round(typical, 1),
        "quiet_speech_dbfs": round(quiet, 1),
        "snr_db": round(typical - ambient, 1),
        "calibrated_floor_dbfs": round(floor, 1),
    }


class Pacer:
    """A 20 ms speech decision is independent of the transcription endpoint."""

    def __init__(self):
        self.first = self.last = None
        self.recent = deque(maxlen=10)
        self.pauses = []
        self.voiced = 0

    def observe(self, voiced, elapsed):
        self.recent.append(voiced)
        if voiced:
            self.voiced += 1
            if self.first is None and sum(self.recent) >= 5:
                self.first = max(0, elapsed - len(self.recent) * CAPTURE_MS)
            if self.first is not None:
                if self.last is not None and elapsed - self.last - CAPTURE_MS >= 150:
                    self.pauses.append(elapsed - self.last - CAPTURE_MS)
                self.last = elapsed
        return (
            self.last is not None and self.voiced >= 14 and elapsed - self.last >= 1200
        )


def candidate_audio(script=SCRIPT):
    clips = []
    for pcm in synthesize([("Candidate", text) for _, text in script]):
        samples = soxr.resample(trim(pcm), RATE, DEVICE_RATE)
        # Keep synthesis below full scale without changing the endpoint volume.
        samples = np.clip(samples * 32768, -32768, 32767).astype("<i2")
        clips.append(np.repeat(samples, 2).tobytes())
    if len(clips) != len(script):
        raise HeadsetError(
            "Unable to prepare all candidate replies. Check Windows English speech voices."
        )
    return clips


def align(recorded, original):
    """Normalized cross-correlation at 16 kHz, returning lag in ms and peak similarity."""
    x = mono(recorded)[::3].astype(np.float64)
    y = mono(original)[::3].astype(np.float64)
    if len(x) < len(y) or not len(y):
        return 0.0, 0.0
    y -= y.mean()
    size = 1 << (len(x) + len(y) - 2).bit_length()
    corr = np.fft.irfft(np.fft.rfft(x, size) * np.fft.rfft(y[::-1], size), size)[
        len(y) - 1 : len(x)
    ]
    power = np.concatenate(([0.0], np.cumsum(x * x)))
    scale = np.sqrt(
        np.maximum(1.0, (power[len(y) :] - power[: -len(y)]) * np.sum(y * y))
    )
    similarity = np.abs(corr) / scale
    index = int(np.argmax(similarity))
    return 1000 * index / RATE, float(min(1.0, similarity[index]))


@dataclass
class Take:
    number: int
    question: str
    answer: str
    blocks: list = field(default_factory=list)
    start: float = 0
    speech_start: float = 0
    speech_end: float = 0
    candidate_start: float = 0
    candidate_end: float = 0
    diagnostics: dict = field(default_factory=dict)

    @property
    def duration(self):
        return len(self.blocks) * CAPTURE_MS

    def finish(self, clip, playback_index, pacer):
        begin = max(0, playback_index - 10)
        window = self.blocks[begin:]
        delay, strength = align(b"".join(pair[1] for pair in window), clip)
        if strength < 0.45:
            raise HeadsetError(
                "Candidate audio could not be verified. Check playback, mute and other system sounds."
            )
        _, leakage = align(b"".join(pair[0] for pair in window), clip)
        self.candidate_start = begin * CAPTURE_MS + delay
        self.candidate_end = self.candidate_start + len(clip) * 1000 / (4 * DEVICE_RATE)
        self.speech_start, self.speech_end = pacer.first, pacer.last
        raw = np.frombuffer(b"".join(pair[0] for pair in self.blocks), "<i2")
        self.diagnostics = {
            "turn": self.number,
            "playback_match": round(strength, 3),
            "mic_playback_correlation": round(leakage, 3),
            "possible_leakage": leakage >= 0.2,
            "clipped_samples": int(np.count_nonzero((raw >= 32767) | (raw <= -32768))),
            "internal_pauses_ms": pacer.pauses,
            "dropped_frames": 0,
        }


class Headset:
    """Only the capture worker opens devices. Keep both inputs clocked during silence."""

    def __init__(self, audio, endpoints):
        self.audio, self.endpoints = audio, endpoints
        self.stack = ExitStack()
        self.queues = [Queue(75), Queue(75)]
        self.playback = deque()
        self.failed = False
        self.streams = []

    def input_callback(self, queue):
        def receive(data, frames, timing, status):
            try:
                if status & pa.paInputOverflow or len(data) != BLOCK:
                    self.failed = True
                queue.put_nowait((monotonic(), data))
            except Full:
                self.failed = True
            return None, pa.paContinue

        return receive

    def render(self, data, frames, timing, status):
        if frames != SAMPLES or status & pa.paOutputUnderflow and self.playback:
            self.failed = True
        try:
            chunk = self.playback.popleft()
        except IndexError:
            chunk = bytes(frames * 4)
        return chunk, pa.paContinue

    def play(self, clip):
        self.playback.extend(
            clip[i : i + BLOCK].ljust(BLOCK, b"\0") for i in range(0, len(clip), BLOCK)
        )

    def __enter__(self):
        try:
            for name, callback in (
                ("Output", self.render),
                (MIC, self.input_callback(self.queues[0])),
                (SYSTEM, self.input_callback(self.queues[1])),
            ):
                device = self.endpoints[name]["index"]
                direction = (
                    {"output": True, "output_device_index": device}
                    if name == "Output"
                    else {"input": True, "input_device_index": device}
                )
                stream = self.stack.enter_context(
                    self.audio.open(
                        format=pa.paInt16,
                        channels=2,
                        rate=DEVICE_RATE,
                        frames_per_buffer=SAMPLES,
                        stream_callback=callback,
                        start=False,
                        **direction,
                    )
                )
                self.streams.append(stream)
            for stream in self.streams:
                stream.start_stream()
            return self
        except BaseException:
            self.stack.close()
            raise

    def read(self):
        if self.failed or not all(stream.is_active() for stream in self.streams):
            raise HeadsetError(
                "Audio dropped or headset disconnected. Reconnect and retry."
            )
        try:
            (mt, mic), (st, system) = [q.get(timeout=1) for q in self.queues]
        except Empty:
            raise HeadsetError(
                "Headset stopped delivering audio. Check the connection."
            ) from None
        # The two input streams open sequentially. Align their first callbacks.
        if not hasattr(self, "aligned"):
            while abs(mt - st) > 0.015:
                q = self.queues[int(st < mt)]
                try:
                    if mt < st:
                        mt, mic = q.get(timeout=1)
                    else:
                        st, system = q.get(timeout=1)
                except Empty:
                    raise HeadsetError(
                        "Headset input streams lost synchronization."
                    ) from None
            self.aligned = True
        if abs(mt - st) > 0.12 or monotonic() - min(mt, st) > 0.3:
            raise HeadsetError(
                "Headset streams fell behind. Close other audio applications and retry."
            )
        return mic, system

    def __exit__(self, *exc):
        self.stack.close()
        self.playback.clear()


def speech_frame(data, vad, floor):
    samples = mono(data)
    db = level(samples)
    detected = vad.is_speech(samples.astype("<i2").tobytes(), DEVICE_RATE)
    return db, detected and db >= floor


def calibration(headset, ui, extended=False):
    room, voice = [], []
    false_positives = 0
    phases=[("Room calibration", 5), ("Voice calibration", 10)]
    if extended:
        phases.extend([("Quieter voice",5),("Conversational voice",5)])
    levels={}
    for phase, seconds in phases:
        samples=[]
        vad = webrtcvad.Vad(2)
        for i in range(seconds * 1000 // CAPTURE_MS):
            ui.check()
            if i % 5 == 0:
                text = (
                    "Remain quiet and let the microphone pick up the room."
                    if not room or phase.startswith("Room")
                    else (
                        "Hi, I'm calling from Xenon Health. I'd like to learn about your experience, availability and preferred schedule."
                    )
                )
                if phase=="Quieter voice":
                    text="Read a little more quietly. When would you like to start?"
                if phase=="Conversational voice":
                    text="At your usual volume, what kind of schedule would work for you?"
                ui.show(phase, text, seconds - i * CAPTURE_MS / 1000)
            data, _ = headset.read()
            db, voiced = speech_frame(data, vad, -100)
            ui.meter(db)
            if phase.startswith("Room"):
                room.append(db)
                false_positives += int(voiced and db >= -42)
            elif voiced and db > np.percentile(room, 95) + 2:
                voice.append(db)
                samples.append(db)
        if extended and phase!="Room calibration":
            levels[phase.lower().replace(" ","_")+"_dbfs"]=round(float(np.median(samples)),1) if samples else None
    return calibrate(room, voice) | levels | {
        "room_vad_false_positive_ms": false_positives * CAPTURE_MS
    }
