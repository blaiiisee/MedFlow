"""Recruiter turn detection shared by the Windows helper and headset comparisons."""

import re
from collections import deque
from dataclasses import dataclass

import numpy as np
import webrtcvad

from medflow import live_transcription as live

MIC = "Microphone"
MODEL = "ggml-small-q5_1.bin"
ENHANCED = (
    "Healthcare staffing interview at Xenon Health: anesthesia, certified registered nurse anesthetist, "
    "ACLS, credentialing, malpractice coverage, work history, compensation, shift coverage, "
    "start date, annual base pay, notice period, certifications, references, interview panel."
)


@dataclass(frozen=True)
class RecruiterSettings:
    floor: float = -42.0
    mode: str = "fixed"
    mic_ms: int = 450
    system_ms: int = 400
    brief_ms: int = 500
    preroll: int = 350
    minimum: int = 80
    speculate: int = 120
    extend: int = 800


def level(samples):
    return float(
        10 * np.log10(max(1e-10, np.mean((samples.astype(np.float64) / 32768) ** 2)))
    )


def continuation(question, answer):
    text = re.sub("[^a-z0-9' ]", "", answer.lower()).strip()
    if not text or re.search(
        r"\b(and|or|but|for|only|actually|however|except|instead|because|the|in|on|at|with)$",
        text,
    ):
        return True
    question = re.sub(r"^\s*and\s+", "", question.lower())
    if re.search(r"\b(both|and|or|each|clarify|weekends|shifts)\b", question):
        return len(text.split()) <= 5 or text.count("yes") + text.count("no") == 1
    return bool(
        re.search(
            r"\b(actually|first|only|correction|rather|except|unfortunately)\b", text
        )
        or answer.rstrip().endswith((",", "…", "..."))
    )


class Sensitivity:
    def __init__(self, config, calibration):
        self.config = config
        self.vad = webrtcvad.Vad(2)
        self.room = calibration["room_p95_dbfs"]
        self.floor = (
            config.floor
            if config.mode == "fixed"
            else calibration["calibrated_floor_dbfs"]
        )
        self.noise = deque()
        self.voice = deque()
        self.frames = self.confirmed = 0
        self.speech = calibration["speech_dbfs"]

    def observe(self, db, voiced, playing, active):
        self.frames += 1
        if not playing:
            if voiced and db >= self.room + 3:
                self.voice.append((self.frames, db))
            elif not active and not voiced:
                self.noise.append((self.frames, db))
        for values in (self.voice, self.noise):
            while values and values[0][0] <= self.frames - 1000:
                values.popleft()
        if not playing and self.frames % 25 == 0:
            if len(self.noise) >= 30 and not active and not voiced:
                self.room = float(np.percentile([x[1] for x in self.noise], 95))
            if len(self.voice) >= 10:
                self.speech = float(np.median([x[1] for x in self.voice]))
            if self.config.mode in ("adaptive", "gain"):
                target = np.clip(
                    min(self.room + self.config.margin, self.speech - 3), -55, -35
                )
                self.floor += float(np.clip(target - self.floor, -0.5, 0.5))
        # Require stronger evidence for a new microphone turn during headset playback.
        passed = (
            voiced
            and db >= self.floor
            and (active or not playing or db >= self.speech + 3)
        )
        self.confirmed = self.confirmed + 1 if passed else 0
        return bool(passed and (active or self.confirmed * 10 >= self.config.minimum))

    def amplify(self, pcm):
        if self.config.mode != "gain" or not pcm or self.speech - self.room < 6:
            return pcm
        data = np.frombuffer(pcm, "<i2").astype(np.float32)
        gain = min(
            10 ** (min(12, max(0, -24 - self.speech)) / 20),
            31000 / max(1, float(np.max(np.abs(data)))),
        )
        return (data * gain).astype("<i2").tobytes()


class RecruiterTurns:
    def __init__(self, config, calibration=None):
        self.config = config
        # Initial estimates affect only the overlap guard. Update from local speech
        # and background frames without requiring calibration before every call.
        self.sensitivity = Sensitivity(
            config, calibration or {"room_p95_dbfs": -58.0, "speech_dbfs": -42.0}
        )
        self.question = ""
        self.new_question = False
        self.open_mics = set()
        self.deferred = []
        self.preview = None

    def dispatch(self, send, kind, fields):
        start = fields["started_ms"]
        if fields["source"] == MIC:
            if kind == "speech_started":
                self.open_mics.add(start)
            elif fields["boundary"] != "limit":
                self.open_mics.discard(start)
        elif kind == "segment" and any(ms < start for ms in self.open_mics):
            self.deferred.append(fields)
            return
        send(kind, **fields)
        while self.deferred and not any(
            ms < self.deferred[0]["started_ms"] for ms in self.open_mics
        ):
            send("segment", **self.deferred.pop(0))

    def configure(self, mic, system):
        c = self.config
        m, s = mic.speech, system.speech
        self.mic = m
        m.preroll = deque(maxlen=c.preroll // 10)

        def microphone(frame):
            gate = self.sensitivity
            return gate.observe(
                level(np.frombuffer(frame, "<i2")),
                gate.vad.is_speech(frame, live.RATE),
                s.pause.active,
                m.pause.active,
            )

        m.is_speech = microphone
        original = s.observe
        s.speculation_frames = s.pause.speculation_frames = c.speculate // 10

        def observe(frame):
            # Apply provisional text only to the exact quiet snapshot that produced it.
            # SpeechBuffer resets the timer on resumption and discards stale cached PCM.
            if s.pause.active and s.pause.quiet_frames:
                ordinary = (
                    c.brief_ms
                    if s.voiced_frames * 10 <= live.STAFFING_BRIEF_TURN_MS
                    else c.system_ms
                )
                preview = self.preview
                current = preview and preview[:2] == (
                    s.turn,
                    len(s.frames) - s.pause.quiet_frames,
                )
                wait = (
                    c.extend
                    if not current or continuation(self.question, preview[2])
                    else ordinary
                )
                # Keep waiting for an earlier recruiter segment until the extension deadline.
                if m.pause.active and m.started_ms < s.started_ms:
                    wait = c.extend
                s.pause.silence_frames = max(s.pause.quiet_frames + 1, wait // 10)
            result = original(frame)
            if result and result.boundary == "pause":
                self.preview = None
            return result

        s.observe = observe

    def decode(self, client, job):
        result = live.transcribe_job(client, job, prompt=ENHANCED)
        self.remember(job, result[0])
        return result

    def remember(self, job, text):
        mic = job.source == MIC
        if mic:
            if self.new_question:
                self.question = ""
                self.new_question = False
            self.question = (self.question + " " + text)[-600:]
        elif job.boundary == "speculate":
            self.new_question = True
            self.preview = (job.turn, len(job.pcm) // live.FRAME_BYTES - 10, text)
