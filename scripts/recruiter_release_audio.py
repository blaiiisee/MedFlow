"""Replay synthetic speech through a measured reference caller and live inference."""

import argparse
import base64
import json
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from itertools import count
from math import ceil
from pathlib import Path
from time import perf_counter_ns, sleep

import numpy as np
import webrtcvad
from ctranslate2 import StorageView
from faster_whisper import WhisperModel
from faster_whisper.audio import pad_or_trim
from faster_whisper.tokenizer import Tokenizer

from medflow.audio_turns import restore_duration_question
from medflow.document_text import extract_pdf_pages
from recruiter_benchmark import FIXTURES, ROOT, serve_medflow
from recruiter_audio_continuations import run_continuing_turn
from recruiter_release_capture import document_payload, elapsed_ms, extract_pdf, read_json, request, sha256, workflow_document_files


RATE = 16_000
FRAME_MS = 20
LINE = re.compile(r"^(\[\d{2}:\d{2}:\d{2}\]) (Recruiter|Candidate): (.+)$")


def synthesize(lines):
    spoken = [{"speaker": speaker, "text": text} for _, speaker, text in lines]
    rendered = subprocess.check_output(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-File",
         str(Path(__file__).with_name("recruiter_replay_speech.ps1"))],
        input=json.dumps(spoken).encode("utf-8"),
    )
    clips = []
    for item in rendered.splitlines():
        samples = np.frombuffer(base64.b64decode(item, validate=True), dtype="<i2")
        # Given clean synthesized audio, strip encoder silence before adding
        # known trailing silence. Do not use the scheduler's VAD as ground truth.
        non_silence = np.flatnonzero(np.abs(samples.astype(np.int32)) > 32)
        if not non_silence.size:
            raise ValueError("Speech synth returned a silent clip.")
        clips.append(samples[:non_silence[-1] + 1])
    if len(clips) != len(lines):
        raise ValueError("Speech synth returned the wrong number of clips.")
    return clips


def vad_endpoint(samples, silence_ms, pace, *, pause=None, resume=None, speculation_ms=None,
                 mode=2, frame_ms=FRAME_MS):
    vad = webrtcvad.Vad(mode)
    frame_samples = RATE * frame_ms // 1000
    speech = False
    silence = 0
    padding = np.zeros(frame_samples * ceil((silence_ms + 1_000) / frame_ms), dtype="<i2")
    padded = np.concatenate([samples, padding])
    for offset in range(0, len(padded) - frame_samples + 1, frame_samples):
        frame_end = offset + frame_samples
        pace(frame_end)
        if vad.is_speech(padded[offset:frame_end].tobytes(), RATE):
            speech = True
            if silence and resume:
                resume()
            silence = 0
        elif speech:
            silence += frame_ms
            if pause and speculation_ms and silence == speculation_ms:
                pause(padded[:frame_end])
            if silence >= silence_ms:
                return padded[:frame_end]
    return None


def timed_vad(samples, silence_ms, **options):
    start = perf_counter_ns()
    source_end = start + round(len(samples) * 1_000_000_000 / RATE)

    def pace(frame_end):
        scheduled_at = start + frame_end * 1_000_000_000 // RATE
        delay = (scheduled_at - perf_counter_ns()) / 1_000_000_000
        if delay > 0:
            sleep(delay)

    detected = vad_endpoint(samples, silence_ms, pace, **options)
    if detected is None:
        return None
    return detected, source_end, perf_counter_ns()


def recognize(model, samples, *, beam_size=1):
    segments, _ = model.transcribe(
        samples.astype(np.float32) / 32768, language="en", beam_size=beam_size,
        condition_on_previous_text=False, without_timestamps=True,
    )
    return " ".join(segment.text.strip() for segment in segments).strip()


def short_window_decoder(model, beam_size, seconds):
    tokenizer = Tokenizer(model.hf_tokenizer, False, task="transcribe", language="en")
    prompt = [*tokenizer.sot_sequence, tokenizer.no_timestamps]
    limit = seconds * RATE
    frames = limit // model.feature_extractor.hop_length

    def decode(samples):
        # Keep 0.3 s of model padding and send long speech to the normal
        # multi-segment decoder. The short path never crops spoken samples.
        if len(samples) + 3 * RATE // 10 > limit:
            return restore_duration_question(recognize(model, samples, beam_size=beam_size))
        features = model.feature_extractor(samples.astype(np.float32) / 32768)
        window = np.ascontiguousarray(pad_or_trim(features, frames)[None, :, :])
        result = model.model.generate(StorageView.from_array(window), [prompt], beam_size=beam_size)
        return restore_duration_question(tokenizer.decode(result[0].sequences_ids[0]).strip())

    return decode


def run_turn(client, model, turn, lines, clips, session, silence_ms, *, worker, speculation_ms,
             vad_mode, frame_ms, beam_size=1):
    # Finalize the local channel before replaying the candidate channel.
    prior = [
        f"{timestamp} {speaker}: {text}"
        for (timestamp, speaker, _), audio in zip(lines[:-1], clips[:-1], strict=True)
        if (text := recognize(model, audio, beam_size=beam_size))
    ]
    future = None
    speculation_start = None

    def pause(audio):
        nonlocal future, speculation_start
        speculation_start = perf_counter_ns()
        future = worker.submit(recognize, model, audio, beam_size=beam_size)

    def resume():
        nonlocal future, speculation_start
        if future is not None:
            future.cancel()
            future = None
            speculation_start = None

    triggered = timed_vad(
        clips[-1], silence_ms, pause=pause, resume=resume, speculation_ms=speculation_ms,
        mode=vad_mode, frame_ms=frame_ms,
    )
    if triggered is None:
        resume()
        return {"turn": turn, "status": None, "error": "dropped_no_vad_trigger"}, session
    candidate, source_end, trigger = triggered
    if trigger < source_end:
        resume()
        return {
            "turn": turn, "status": None, "error": "dropped_premature_vad",
            "early_trigger_offset_ms": (trigger - source_end) / 1_000_000,
        }, session
    transcript = future.result() if future is not None else recognize(model, candidate, beam_size=beam_size)
    finalized = perf_counter_ns()
    if not transcript:
        return {"turn": turn, "status": None, "error": "dropped_empty_asr"}, session
    timestamp = lines[-1][0]
    result, returned = request(client, "/recruitment/live-call/inference", {
        "session_id": session, "transcript": "\n".join([*prior, f"{timestamp} Candidate: {transcript}"]),
        "reasoning_effort": "none",
    })
    # Receiving and parsing the server JSON is the display-ready boundary in
    # this reference caller. There is no production side panel in this replay.
    ready = perf_counter_ns()
    return result | {
        "turn": turn, "transcribed_candidate": transcript,
        "speech_end_to_trigger_ms": (trigger - source_end) / 1_000_000,
        "transcription_finalization_ms": (finalized - trigger) / 1_000_000,
        "vad_trigger_to_display_ready_ms": (ready - trigger) / 1_000_000,
        "speech_end_to_display_ready_ms": (ready - source_end) / 1_000_000,
        "dispatch_parse_delivery_ms": (ready - finalized) / 1_000_000 - result["latency_ms"],
        "asr_started_before_trigger_ms": (trigger - speculation_start) / 1_000_000 if speculation_start else 0,
    }, returned or session


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture-root", type=Path, default=FIXTURES)
    parser.add_argument("--scenario", required=True)
    parser.add_argument("--turn", type=int, action="append", help="One-based automatic-turn index; preserve order.")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--source", type=Path, default=ROOT)
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--silence-ms", type=int, default=240)
    parser.add_argument("--vad-mode", type=int, choices=range(4), default=2)
    parser.add_argument("--frame-ms", type=int, choices=(10, 20, 30), default=FRAME_MS)
    parser.add_argument("--model", default="small")
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    parser.add_argument("--cpu-threads", type=int, default=4)
    parser.add_argument("--speculation-ms", type=int)
    parser.add_argument("--beam-size", type=int, default=1)
    parser.add_argument("--continue-after-pause", action="store_true")
    parser.add_argument("--numbered-turns", action="store_true")
    parser.add_argument("--recover-session", action="store_true")
    parser.add_argument("--display-deadline-ms", type=int)
    parser.add_argument("--minimum-speech-dbfs", type=int, choices=range(-80, -20), metavar="DBFS")
    parser.add_argument("--short-window-seconds", choices=range(2, 30), type=int)
    parser.add_argument("--preserve-physical-pages", action="store_true")
    options = parser.parse_args()
    if options.output.exists() or min(options.rounds, options.silence_ms, options.cpu_threads, options.beam_size) < 1:
        parser.error("Use a fresh output file and positive values for silence, CPU threads, beams, and rounds.")
    if options.speculation_ms and (
        options.speculation_ms % options.frame_ms or not 0 < options.speculation_ms < options.silence_ms
    ):
        parser.error("Speculation must be a multiple of the frame duration and shorter than the silence interval.")
    if options.short_window_seconds and (not options.continue_after_pause or not options.model.endswith(".en")):
        parser.error("The short encoder window requires the continuing caller and an English-only Whisper model.")
    if not options.continue_after_pause and (
        options.numbered_turns or options.display_deadline_ms is not None or options.minimum_speech_dbfs is not None
    ):
        parser.error("Numbered turns, a display deadline and the energy floor require the continuing caller.")
    if options.display_deadline_ms is not None and options.display_deadline_ms < 1:
        parser.error("The display deadline must be positive.")
    if options.recover_session and not options.numbered_turns:
        parser.error("Session recovery requires numbered turns.")
    folder = options.fixture_root / options.scenario
    fixture_path = folder / "replay.json"
    fixture = read_json(fixture_path)
    turns = [turn for turn in fixture["turns"] if turn["trigger"] == "automatic"]
    indexes = options.turn or list(range(1, len(turns) + 1))
    if indexes != sorted(set(indexes)) or not all(0 < number <= len(turns) for number in indexes):
        parser.error("Turn indices must be valid, unique and ascending.")
    batches = []
    for index in indexes:
        lines = [LINE.fullmatch(line).groups() for line in turns[index - 1]["transcript"].splitlines()]
        if not lines or lines[-1][1] != "Candidate" or any(line[1] == "Candidate" for line in lines[:-1]):
            raise ValueError(f"Audio replay expects exactly one candidate segment ending turn {index}.")
        batches.append((index, lines, synthesize(lines)))
    files = workflow_document_files(folder)
    extractor = extract_pdf_pages if options.preserve_physical_pages else extract_pdf
    documents = document_payload(folder, files, extractor=extractor)
    model_start = perf_counter_ns()
    model = WhisperModel(options.model, device=options.device, compute_type="int8", cpu_threads=options.cpu_threads)
    report = {
        "state": "running", "case": options.scenario, "replay_sha256": sha256(fixture_path),
        "source_sha256": {
            path.name: sha256(path) for path in sorted((options.source / "src" / "medflow").iterdir())
            if path.suffix in {".py", ".md"}
        },
        "reference_runner_sha256": {
            name: sha256(Path(__file__).with_name(name))
            for name in ("recruiter_release_audio.py", "recruiter_audio_continuations.py")
        },
        "timing_scope": "Real-time clocked clean TTS PCM, WebRTC VAD, faster-whisper, HTTP and JSON delivery.",
        "limitations": "Reference caller with discrete speech clips and no Meet capture or recruiter side panel.",
        "asr_model": options.model, "asr_device": options.device, "asr_cpu_threads": options.cpu_threads,
        "silence_ms": options.silence_ms, "vad_mode": options.vad_mode, "frame_ms": options.frame_ms,
        "asr_speculation_ms": options.speculation_ms,
        "asr_beam_size": options.beam_size,
        "asr_short_window_seconds": options.short_window_seconds,
        "continue_after_pause": options.continue_after_pause,
        "numbered_turns": options.numbered_turns, "display_deadline_ms": options.display_deadline_ms,
        "recover_session": options.recover_session,
        "minimum_speech_dbfs": options.minimum_speech_dbfs,
        "model_load_ms": elapsed_ms(model_start), "runs": [],
    }

    def save():
        options.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    save()
    with (
        serve_medflow(options.source.resolve()) as client,
        ThreadPoolExecutor(max_workers=1) as worker,
        ThreadPoolExecutor(max_workers=1) as request_worker,
    ):
        decoding = partial(recognize, model, beam_size=options.beam_size)
        if options.short_window_seconds:
            decoding = short_window_decoder(model, options.beam_size, options.short_window_seconds)
        common = {"speculation_ms": options.speculation_ms, "vad_mode": options.vad_mode, "frame_ms": options.frame_ms}
        if options.continue_after_pause:
            energy_floor = 32768 * 10 ** (options.minimum_speech_dbfs / 20) if options.minimum_speech_dbfs is not None else None
            replay_turn = partial(
                run_continuing_turn, client, decoding, asr_worker=worker, request_worker=request_worker,
                rate=RATE, energy_floor=energy_floor, **common,
            )
        else:
            replay_turn = partial(run_turn, client, model, worker=worker, beam_size=options.beam_size, **common)
        for repeat in range(1, options.rounds + 1):
            prepared, session = request(client, "/recruitment/prepare-ai-tool", documents)
            run = {"round": repeat, "preparation": prepared, "live_call": []}
            report["runs"].append(run)
            accepted_turns = [] if options.recover_session else None
            turn_numbers = count(1) if options.numbered_turns else None
            caller = replay_turn
            if options.continue_after_pause:
                caller = partial(replay_turn, display_deadline_ms=options.display_deadline_ms, accepted_turns=accepted_turns)
            recover = False
            for index, lines, clips in batches:
                if recover:
                    prepared, session = request(client, "/recruitment/prepare-ai-tool", {**documents, "accepted_turns": accepted_turns})
                    run.setdefault("session_recoveries", []).append({
                        "before_turn": index, "accepted_turns": len(accepted_turns), **prepared,
                    })
                    turn_numbers = count(1)
                    recover = not (session and prepared["session_header_matches_body"])
                if session and prepared["session_header_matches_body"]:
                    params = {"numbered_turns": turn_numbers} if options.continue_after_pause else {}
                    result, session = caller(index, lines, clips, session, options.silence_ms, **params)
                    recover = options.recover_session and result.get("status") in {409, 502, 504}
                else:
                    result = {"turn": index, "status": None, "error": "dropped_without_prepared_session"}
                run["live_call"].append(result)
                save()
                print(f"audio round {repeat}, turn {index}: {result.get('speech_end_to_display_ready_ms', result.get('error'))}", flush=True)
    report["state"] = "complete"
    save()


if __name__ == "__main__":
    main()
