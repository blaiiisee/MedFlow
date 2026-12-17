"""Experimental endpoints and channel-specific decoding, scoped to headset v3."""

from contextlib import contextmanager
from dataclasses import dataclass, replace
from hashlib import sha256
from unittest.mock import patch

from whisper_headset_audio import MIC, SCRIPT, SYSTEM
from whisper_headset_engine import ENHANCED, Settings, make_input

from medflow import live_transcription as live
from medflow.recruiter_audio import RecruiterTurns
from medflow.recruiter_audio import Sensitivity as Sensitivity
from medflow.recruiter_audio import continuation as continuation

INTERVIEW = SCRIPT + (
    (
        "How many years have you worked independently, and how many under supervision?",
        "Three independently. Seven under supervision.",
    ),
    (
        "Would you accept two hundred dollars an hour if travel expenses were covered?",
        "No, I would still need two hundred twenty-five.",
    ),
    (
        "Are you available on both Saturday and Sunday?",
        "Saturday, yes. Sunday, unfortunately, no.",
    ),
    (
        "Just to confirm, your certification expires in March?",
        "Actually, September. March is my license renewal.",
    ),
)

# Synthetic recruiter playbook and role description. No interview answers or reference text.
DOCUMENTS = (
    "Level Permanent Healthcare Recruiters handles locum tenens and permanent placement.",
    "The role requires DEA registration, NPI, BLS, PALS and independent clinical practice.",
)
PROMPTS = (live.STAFFING_VOCABULARY, ENHANCED, ENHANCED + " " + " ".join(DOCUMENTS))


@dataclass(frozen=True)
class Trial(Settings):
    mode: str = "fixed"
    margin: int = 9
    preroll: int = 250
    minimum: int = 80
    speculate: int = 120
    extend: int = 800
    mic_model: str = "base"
    system_model: str = "base"
    mic_prompt: int = 1
    system_prompt: int = 1
    mic_ms: int = 450
    system_ms: int = 400
    brief_ms: int = 500


class Processor(RecruiterTurns):
    def __init__(self, config, calibration, clients, cache=None):
        super().__init__(config, calibration)
        self.clients = clients
        self.cache = cache
        self.original = live.transcribe_job

    def decode(self, client, job, *, prompt=None):
        c = self.config
        mic = job.source == MIC
        model = c.mic_model if mic else c.system_model
        prompt_id = c.mic_prompt if mic else c.system_prompt
        if mic:
            job = replace(job, pcm=self.sensitivity.amplify(job.pcm))
        key = (model, prompt_id, sha256(job.pcm).digest())
        if self.cache is not None and key in self.cache:
            result = self.cache[key]
        else:
            result = self.original(self.clients[model], job, prompt=PROMPTS[prompt_id])
            if self.cache is not None:
                self.cache[key] = result
        self.remember(job,result[0])
        return result

    @contextmanager
    def options(self):
        with patch.object(live, "transcribe_job", self.decode):
            yield

    def screen(self, takes, check):
        inputs = [make_input(source, self.config) for source in (MIC, SYSTEM)]
        self.configure(*inputs)
        predictions = []
        for take in takes:
            pair = [[], []]
            predictions.append(pair)
            self.question = ""
            for blocks in take.blocks:
                check()
                for i in (1, 0):
                    device = inputs[i]
                    device.capture(blocks[i], 0, None, 0)
                    device.read_chunks(1)
                    for job in device.consume_frames():
                        text, _ = self.decode(None, job)
                        if job.final and text:
                            pair[i].append(text)
        for i, device in enumerate(inputs):
            for job in device.finish_jobs():
                text, _ = self.decode(None, job)
                if job.final and text:
                    pair[i].append(text)
        return predictions
