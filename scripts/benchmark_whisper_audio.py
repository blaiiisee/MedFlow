"""Replay synthetic calls through MedFlow's two capture queues and whisper.cpp."""

import argparse
from dataclasses import asdict, dataclass
from math import ceil
import os
from pathlib import Path
import re
from statistics import median
from time import monotonic_ns
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import soxr
import webrtcvad

import medflow.live_transcription as live
from recruiter_live_resilience_capture import write_capture
from recruiter_whisper_cpp_replay import synthesize


RATE = live.RATE
DEVICE_RATE = 48_000
SOURCES = ("Microphone", "System")

# Each line is an intended turn. Words in a tuple share one turn and include a hesitation.
TUNING = (
    ("Microphone", "Welcome to the call. Tell me about your scheduling experience."),
    ("System", "I worked at the clinic for three years."),
    ("Microphone", ("Was that the weekday desk", 210, "or the weekend roster?")),
    ("System", "I covered both, but I did not approve the releases."),
    ("Microphone", "Could you confirm your earliest start date?"),
    ("System", ("I can start on March ninth", 250, "if the orientation is remote.")),
    ("Microphone", "The first five business days are onsite."),
    ("System", "And how long?"),
    ("Microphone", "The interview lasts twenty five minutes."),
    ("System", "Can we use Teams for the panel?"),
    ("Microphone", ("I will check with staffing", 230, "before I confirm.")),
    ("System", "Yes, that works."),
)
HOLDOUT = (
    ("Microphone", "Thanks for making time to discuss the intake role."),
    ("System", "Glad to be here."),
    ("Microphone", ("How many analysts reported to you", 240, "at your previous job?")),
    ("System", "Four reported directly. Fourteen used the same queue."),
    ("Microphone", "Were you responsible for the final decision?"),
    ("System", ("I collected the data", 280, "but the program manager signed every release.")),
    ("Microphone", "The clinic needs coverage on Tuesday and Thursday."),
    ("System", "I cannot start before seven on Thursdays."),
    ("Microphone", ("Could you still work both days", 220, "if the shift started later?")),
    ("System", "Yes."),
    ("Microphone", "I can ask the staffing coordinator to confirm the schedule."),
    ("System", ("What is the base pay", 200, "and who reviews an exception?")),
    ("Microphone", "The compensation partner reviews pay exceptions."),
    ("System", "Did you say annual base?"),
    ("Microphone", "Yes. The published rate is annual."),
    ("System", ("My target is ninety two thousand", 250, "per year.")),
    ("Microphone", "What date could you start?"),
    ("System", "I can start April eleventh."),
    ("Microphone", ("Would morning work", 260, "for a thirty minute interview?")),
    ("System", "Afternoon is better."),
    ("Microphone", "I will send the details by email."),
    ("System", "Thank you."),
)
VALIDATION = (
    ("System", "Hello, I am calling about the records coordinator opening."),
    ("Microphone", "Thanks for calling. Can you work at the clinic on Fridays?"),
    ("System", ("I can work Fridays", 235, "but I cannot come in before eight.")),
    ("Microphone", "The shift begins at seven."),
    ("System", "Would the scheduling manager consider an exception?"),
    ("Microphone", ("I will confirm that with the manager", 265, "before I quote a different time.")),
    ("System", "Sounds good."),
    ("Microphone", "Which team handled your previous credential checks?"),
    ("System", "I tracked each request while the compliance team signed off."),
    ("Microphone", ("And when would you be able to start", 250, "if you receive an offer?")),
    ("System", "I can start on April ninth."),
    ("Microphone", "Would you prefer a morning interview?"),
    ("System", "Yes."),
    ("Microphone", "I will send the Teams link after the call."),
    ("System", "Great. Thanks for your time."),
    ("Microphone", "Goodbye."),
)
UNSEEN = (
    ("Microphone", "Hello. Can you walk me through your experience in hospital scheduling?"),
    ("System", "I supported a team of coordinators at Cedar Grove Medical Center."),
    ("Microphone", ("Did you supervise them directly", 230, "or did you share the workload?")),
    ("System", "They reported to the operations director. I handled the referral backlog."),
    ("Microphone", "How did you measure whether the handoff process improved?"),
    ("System", ("I checked the follow up records", 200, "and counted unresolved referrals each Friday.")),
    ("Microphone", "The schedule includes an early shift twice a week."),
    ("System", "I can handle that once my childcare coverage is settled."),
    ("Microphone", "When will you know whether that arrangement is confirmed?"),
    ("System", ("I expect to hear by next Tuesday", 240, "but I cannot promise a start date today.")),
    ("Microphone", "That is fine. I will send a reminder before the interview."),
    ("System", "Will I need to bring my license and references to the panel?"),
    ("Microphone", "Please bring your license. The recruiter can verify references separately."),
    ("System", "And is the compensation listed before or after taxes?"),
    ("Microphone", "The listing shows gross pay before taxes and deductions."),
    ("System", "Thanks. That answers my question about the offer."),
)
STAFFING_VOCABULARY = live.STAFFING_VOCABULARY


@dataclass(frozen=True)
class Profile:
    mic_ms: int
    system_ms: int
    floor: float = -42
    threads: int = 4
    context_ms: int = 0
    vad: int = 2
    suppress_noise: bool = False
    min_context: int = 192
    temperature_increment: float | None = None
    no_timestamps: bool = False
    filter_noise: bool = False
    prompt: str | None = None
    beam_size: int | None = None


PROFILES = {
    "baseline": Profile(500, 500),
    "context": Profile(500, 500, context_ms=1_400),
    "balanced": Profile(320, 300, floor=-46, threads=6, context_ms=1_400),
    "conservative": Profile(380, 350, floor=-46, threads=6, context_ms=1_800),
    "fast": Profile(290, 270, floor=-46, threads=6, context_ms=1_000),
    "stable": Profile(500, 500, threads=6, context_ms=1_400, suppress_noise=True),
    "mic-tail": Profile(550, 500, threads=8, context_ms=1_400, suppress_noise=True),
    "guarded": Profile(330, 480, threads=6, context_ms=1400, suppress_noise=True, min_context=320, no_timestamps=True),
    "precise": Profile(380, 480, threads=6, context_ms=1400, suppress_noise=True, min_context=320, no_timestamps=True),
    "precise-plain": Profile(380, 480, threads=6, context_ms=1400, min_context=320, no_timestamps=True, filter_noise=True),
    "responsive": Profile(320, 440, threads=6, context_ms=1400, suppress_noise=True, min_context=256,
                          temperature_increment=0, no_timestamps=True),
    "quiet": Profile(340, 470, threads=8, context_ms=1400, vad=3, suppress_noise=True, min_context=320,
                     temperature_increment=0, no_timestamps=True),
    "production": Profile(live.DEFAULT_MIC_SILENCE_MS, live.DEFAULT_SYSTEM_SILENCE_MS, threads=live.DEFAULT_THREADS,
                          context_ms=1400, min_context=320, no_timestamps=True, filter_noise=True),
    "staffing-context": Profile(380, 480, threads=6, context_ms=1400, min_context=320,
                                no_timestamps=True, filter_noise=True, prompt=STAFFING_VOCABULARY),
    "staffing-wider": Profile(380, 480, threads=8, context_ms=2000, min_context=384,
                              no_timestamps=True, filter_noise=True, prompt=STAFFING_VOCABULARY),
    live.STAFFING_PROFILE: Profile(live.STAFFING_MIC_SILENCE_MS, live.STAFFING_SYSTEM_SILENCE_MS,
                                   threads=live.STAFFING_THREADS, context_ms=1400, min_context=320,
                                   no_timestamps=True, filter_noise=True, prompt=STAFFING_VOCABULARY),
    "staffing-sensitive": Profile(380, 470, floor=-46, threads=8, context_ms=1400, min_context=320,
                                  no_timestamps=True, filter_noise=True, prompt=STAFFING_VOCABULARY),
    "beam-three": Profile(380, 480, threads=8, context_ms=1400, min_context=320,
                          no_timestamps=True, filter_noise=True, beam_size=3),
    "small-fast": Profile(340, 430, threads=10, context_ms=800, min_context=256,
                          no_timestamps=True, filter_noise=True),
}


def pieces(utterance):
    return (utterance,) if isinstance(utterance, str) else utterance[::2]


def trim(clip):
    samples = np.frombuffer(clip, dtype="<i2").astype(np.float32) / 32768
    indices = np.flatnonzero(np.abs(samples) >= max(np.abs(samples)) * .0125)
    return samples[max(0, indices[0] - 160):indices[-1] + 161]


def mix(dialogue, *, seed, gap_ms=None):
    speakers = {"Microphone": "Recruiter", "System": "Candidate"}
    lines = list(dict.fromkeys((speakers[source], part) for source, line in dialogue for part in pieces(line)))
    audio = dict(zip(lines, map(trim, synthesize(lines)), strict=True))
    rng = np.random.default_rng(seed)
    placements = []
    end = RATE
    for index, (source, utterance) in enumerate(dialogue):
        clips = [audio[speakers[source], part] for part in pieces(utterance)]
        if not isinstance(utterance, str):
            clips.insert(1, np.zeros(utterance[1] * RATE // 1_000))
        clip = np.concatenate(clips)
        if source == "System" and index % 3 == 1:
            clip = soxr.resample(soxr.resample(clip, RATE, 8000), 8000, RATE)[:len(clip)]
        level = (-37 if index % 4 == 2 else -24) if source == "Microphone" else -22
        clip *= 10 ** (level / 20) / np.sqrt(np.mean(clip**2))
        # Include interruptions, quick handoffs, and routine conversational gaps.
        gap = (gap_ms[index] if isinstance(gap_ms, list) else gap_ms
               if gap_ms is not None else [-170, 80, 180, 330, 130][index % 5])
        start = end + (gap if index else 0) * RATE // 1_000
        end = start + len(clip)
        placements.append((source, " ".join(pieces(utterance)), start, end, clip))
    total = end + 2 * RATE
    clean = {source: np.zeros(total, dtype=np.float32) for source in SOURCES}
    references = []
    for source, words, start, end, clip in placements:
        clean[source][start:end] += clip
        references.append({"source": source, "reference": words, "start_ms": start * 1000 / RATE,
                           "end_ms": end * 1000 / RATE})
    mic = clean["Microphone"].copy()
    for delay, scale in ((560, .21), (1200, .11)):
        mic[delay:] += clean["Microphone"][:-delay] * scale
    mic[480:] += clean["System"][:-480] * .018
    mic += rng.normal(0, 10 ** (-54 / 20), total)
    system = clean["System"] + rng.normal(0, 10 ** (-64 / 20), total)
    # A synthetic non-dialogue notification exercises false turn detection.
    tone = .045 * np.sin(2 * np.pi * np.arange(1600) * 720 / RATE) * np.hanning(1600)
    system[3200:4800] += tone
    mono = {source: soxr.resample(samples, RATE, DEVICE_RATE) for source, samples in zip(SOURCES, (mic, system))}
    pcm = {source: np.clip(values * 32768, -32768, 32767).astype("<i2") for source, values in mono.items()}
    stereo = np.column_stack((pcm["System"], pcm["System"]))
    stereo[:, 1] = (stereo[:, 1] * .86).astype("<i2")
    return {"System": stereo.tobytes(), "Microphone": pcm["Microphone"].tobytes()}, references


def make_input(source, profile, *, production=False, profile_name="default"):
    is_system = source == "System"
    options = SimpleNamespace(
        silence_ms=None if production else (profile.system_ms if is_system else profile.mic_ms), partial_ms=0,
        mic_min_dbfs=profile.floor, json_lines=True, profile=profile_name,
    )
    fake_device = {"defaultSampleRate": DEVICE_RATE, "maxInputChannels": 2 if is_system else 1,
                   "isLoopbackDevice": is_system}
    result = live.WindowsAudioInput(None, fake_device, source, options)
    if profile.vad != 2:
        result.speech.is_speech = live.speech_detector(webrtcvad.Vad(profile.vad), None if is_system else profile.floor)
    return result


def decode(client, job, profile):
    if not job.pcm:
        return "", 0.
    started = monotonic_ns()
    frames = ceil((len(job.pcm) * 500 / RATE + profile.context_ms) / 20)
    actual_context = min(1500, max(profile.min_context, frames)) if profile.context_ms else None
    reply = live.transcribe(client, job.pcm, audio_context=actual_context, suppress_noise=profile.suppress_noise,
                            filter_noise=profile.filter_noise or profile.suppress_noise,
                            temperature_increment=profile.temperature_increment, no_timestamps=profile.no_timestamps,
                            prompt=profile.prompt, beam_size=profile.beam_size)
    return reply, (monotonic_ns() - started) / 1e6


def event(job, commit, finished, reply, decode_ms, start):
    return {"source": job.source, "start_ms": start, "commit_ms": commit,
            "finished_ms": finished, "text": reply, "decode_ms": decode_ms}


def accelerated(client, pcm, profile):
    result = []
    busy_until = 0.
    inputs = [make_input(source, profile) for source in reversed(SOURCES)]
    sizes = [DEVICE_RATE * live.CAPTURE_MS // 1000 * source.channels * 2 for source in inputs]
    periods = max(ceil(len(pcm[source.speech.source]) / size) for source, size in zip(inputs, sizes, strict=True))
    clock = 0
    voice_start = {}
    with patch.object(live, "monotonic_ns", lambda: clock * 1_000_000), patch.object(live, "monotonic", lambda: clock / 1000):
        for index in range(periods):
            clock = (index + 1) * live.CAPTURE_MS
            for source, size in zip(inputs, sizes, strict=True):
                label = source.speech.source
                chunk = pcm[label][index * size:(index + 1) * size].ljust(size, b"\0")
                source.capture(chunk, 0, None, 0)
                for job in source.read_jobs():
                    text, ms = decode(client, job, profile)
                    busy_until = max(clock, busy_until) + ms
                    result.append(event(job, clock, busy_until, text, ms, job.started_ms))
    return result


class ReplayInput:
    def __init__(self, production_input, data, epoch):
        self.input = production_input
        self.speech = production_input.speech
        self.data = data
        self.epoch = epoch
        self.offset = 0
        self.chunk_bytes = production_input.rate * live.CAPTURE_MS // 1000 * production_input.channels * 2

    def read_jobs(self):
        due = int((monotonic_ns() - self.epoch) / (live.CAPTURE_MS * 1_000_000)) * self.chunk_bytes
        while self.offset < min(due, len(self.data)):
            chunk = self.data[self.offset:self.offset + self.chunk_bytes].ljust(self.chunk_bytes, b"\0")
            self.input.capture(chunk, 0, None, 0)
            self.offset += self.chunk_bytes
        yield from self.input.read_jobs()

    def finish_jobs(self):
        yield from self.input.finish_jobs()


def realtime(client, pcm, references, profile, *, production=False, profile_name="default"):
    epoch = monotonic_ns()
    inputs = [ReplayInput(make_input(source, profile, production=production, profile_name=profile_name), pcm[source], epoch)
              for source in reversed(SOURCES)]
    streams = [SimpleNamespace(is_active=lambda: True) for _ in inputs]
    events = []
    finish_at = (references[-1]["end_ms"] + 3000) * 1e6

    def collect(_, **data):
        events.append({"source": data["source"], "start_ms": data["started_ms"] - epoch / 1e6,
                       "commit_ms": (data["paused_ms"] or monotonic_ns() / 1e6) - epoch / 1e6,
                       "finished_ms": (monotonic_ns() - epoch) / 1e6,
                       "text": data["text"], "decode_ms": data["transcription_ms"]})

    stop = SimpleNamespace(is_set=lambda: monotonic_ns() - epoch >= finish_at)
    decoder = live.transcribe_job if production else lambda client, job: decode(client, job, profile)
    with patch.object(live, "emit_event", collect), patch.object(live, "transcribe_job", decoder):
        live.listen(client, inputs, streams, stop, json_lines=True, profile=profile_name)
    return events


def tokens(text):
    text = re.sub(r"\bon[ -]site\b", "onsite", text.lower())
    text = re.sub(r"\b(child|health)[ -]care\b", r"\1care", text)
    text = re.sub(r"\bcan not\b|\bcan't\b", "cannot", text)
    text = re.sub(r"(?<=\d),(?=\d)", "", text)
    words = re.findall(r"[a-z]+|\d+", text)
    terms = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
    numbers = {word: index for index, word in enumerate(terms)}
    tens = {word: index * 10 for index, word in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
    ordinals = {"first": "1", "ninth": "9", "eleventh": "11"}
    output = []
    for word in words:
        if word in numbers and output and output[-1] in tens:
            output[-1] = str(tens[output[-1]] + numbers[word])
        elif word in ("st", "th", "nd", "rd") and output and output[-1].isdigit():
            continue
        elif word == "thousand" and output and (output[-1].isdigit() or output[-1] in tens):
            output[-1] = str(int(tens.get(output[-1], output[-1])) * 1000)
        else:
            output.append(ordinals.get(word, str(numbers.get(word, word))))
    return [str(tens.get(word, word)) for word in output]


def distance(expected, observed):
    row = list(range(len(observed) + 1))
    for i, want in enumerate(expected, 1):
        next_row = [i]
        for j, got in enumerate(observed, 1):
            next_row.append(min(next_row[-1] + 1, row[j] + 1, row[j - 1] + (want != got)))
        row = next_row
    return row[-1]


def score(references, events, profile):
    results = {}
    for source, silence in zip(SOURCES, (profile.mic_ms, profile.system_ms)):
        originals = [row.copy() for row in references if row["source"] == source]
        recognized = [row.copy() for row in events if row["source"] == source and row["text"]]
        for event_row in recognized:
            event_row["matched"] = [
                i for i, ref in enumerate(originals)
                if min(ref["end_ms"], event_row["commit_ms"] - silence)
                - max(ref["start_ms"], event_row["start_ms"] - 60) >= 40
            ]
        misses = splits = 0
        latencies = []
        for i, ref in enumerate(originals):
            matches = [row for row in recognized if i in row["matched"]]
            ref["recognized"] = [row["text"] for row in matches]
            ref["latency_ms"] = max((row["finished_ms"] for row in matches), default=ref["end_ms"]) - ref["end_ms"] if matches else None
            misses += not matches
            splits += len(matches) > 1
            if matches:
                latencies.append(ref["latency_ms"])
        expected = tokens(" ".join(row["reference"] for row in originals))
        observed = tokens(" ".join(row["text"] for row in recognized))
        errors = distance(expected, observed)
        latencies.sort()
        results[source] = {
            "lines": len(originals), "word_errors": errors, "reference_words": len(expected),
            "wer_pct": 100 * errors / len(expected) if expected else None,
            "missed": misses, "split": splits, "merged": sum(len(row["matched"]) > 1 for row in recognized),
            "extra": sum(not row["matched"] for row in recognized),
            "p50_ms": median(latencies) if latencies else None,
            "p95_ms": latencies[ceil(len(latencies) * .95) - 1] if latencies else None,
            "max_ms": max(latencies, default=None),
            "within_800_ms": sum(ms < 800 for ms in latencies), "details": originals,
        }
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    install = Path(os.environ["LOCALAPPDATA"]) / "MedFlow" / "whisper.cpp"
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--model", type=Path, default=install / "models/ggml-base.en-q8_0.bin")
    parser.add_argument("--server", type=Path, default=install / "bin/Release/whisper-server.exe")
    suites = {"tuning": (TUNING, 820), "holdout": (HOLDOUT, 621), "validation": (VALIDATION, 919),
              "unseen": (UNSEEN, 341)}
    parser.add_argument("--suite", choices=tuple(suites), default="tuning")
    parser.add_argument("--realtime", action="store_true")
    parser.add_argument("profiles", nargs="+", choices=tuple(PROFILES))
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a fresh output file.")
    if "production" in args.profiles and not args.realtime:
        parser.error("Use --realtime to exercise the production decoder and endpoint defaults.")
    dialogue, seed = suites[args.suite]
    pcm, references = mix(dialogue, seed=seed)
    capture = {"suite": args.suite, "realtime": args.realtime, "model": args.model.name, "runs": {}}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    for name in args.profiles:
        profile = PROFILES[name]
        with live.whisper_server(args.server.resolve(), args.model.resolve(), "en", profile.threads) as client:
            # Exclude initial model/kernel warmup from steady-state dialogue timing.
            warmup = live.TranscriptJob("System", 0, "", bytes(RATE * 2), True, 0, "pause", None)
            decode(client, warmup, profile)
            if args.realtime:
                events = realtime(client, pcm, references, profile, production=name == "production")
            else:
                events = accelerated(client, pcm, profile)
        metrics = score(references, events, profile)
        capture["runs"][name] = {"profile": asdict(profile), "metrics": metrics, "events": events}
        write_capture(args.output, capture)
        for source, values in metrics.items():
            summary = " ".join(f"{key}={value:.1f}" if isinstance(value, float) else f"{key}={value}"
                               for key, value in values.items() if key != "details")
            print(name, source, summary, flush=True)


if __name__ == "__main__":
    main()
