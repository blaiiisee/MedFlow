"""Replay all VAD commits while recording which suggestions would be displayed."""

from datetime import datetime, timedelta
from math import ceil
from time import perf_counter_ns, sleep

import numpy as np
import webrtcvad

from medflow.audio_turns import PauseScheduler
from recruiter_release_capture import request


def offset_timestamp(timestamp, seconds):
    value = datetime.strptime(timestamp, "[%H:%M:%S]") + timedelta(seconds=seconds)
    return value.strftime("[%H:%M:%S]")


def run_continuing_turn(client, decode, turn, lines, clips, session, silence_ms, *,
                        asr_worker, request_worker, speculation_ms, vad_mode, frame_ms, rate):
    prior = [
        f"{timestamp} {speaker}: {text}"
        for (timestamp, speaker, _), audio in zip(lines[:-1], clips[:-1], strict=True)
        if (text := decode(audio))
    ]
    vad = webrtcvad.Vad(vad_mode)
    scheduler = PauseScheduler(ceil(silence_ms / frame_ms), speculation_ms // frame_ms if speculation_ms else None)
    frame_samples = rate * frame_ms // 1000
    audio = clips[-1]
    padded = np.pad(audio, (0, frame_samples * ceil((silence_ms + 300) / frame_ms)))
    commits = []
    speech_starts = []
    speculative = None
    segment_start = last_commit = 0
    clock_start = perf_counter_ns()
    source_end = clock_start + round(len(audio) * 1_000_000_000 / rate)

    def transcribe(samples):
        text = decode(samples)
        return text, perf_counter_ns()

    def send(decoded, trigger, timestamp, include_prior, start_speculation):
        nonlocal session
        transcript, asr_finished = decoded.result()
        finalized = max(trigger, asr_finished)
        if not transcript:
            return {"status": None, "error": "dropped_empty_asr"}
        prefix = prior if include_prior else []
        response, returned_session = request(client, "/live-call/inference", {
            "session_id": session, "reasoning_effort": "none",
            "transcript": "\n".join([*prefix, f"{timestamp} Candidate: {transcript}"]),
        })
        # The single request worker writes the returned ID before the next
        # scheduled request starts. Every segment uses the prepared session chain.
        session = returned_session or session
        ready = perf_counter_ns()
        return response | {
            "transcribed_candidate": transcript, "trigger_ns": trigger,
            "finalized_ns": finalized, "ready_ns": ready, "asr_started_ns": start_speculation,
        }

    for pos in range(0, len(padded) - frame_samples + 1, frame_samples):
        frame_end = pos + frame_samples
        until = clock_start + frame_end * 1_000_000_000 // rate
        delay = (until - perf_counter_ns()) / 1_000_000_000
        if delay > 0:
            sleep(delay)
        event = scheduler.observe(vad.is_speech(padded[pos:frame_end].tobytes(), rate))
        if event == "speech_started":
            speech_starts.append((pos, perf_counter_ns()))
            segment_start = max(last_commit, pos - rate // 10)
        elif event == "speech_resumed" and speculative is not None:
            speculative[0].cancel()
            speculative = None
        elif event == "speculate":
            speculative = asr_worker.submit(transcribe, padded[segment_start:frame_end]), perf_counter_ns()
        elif event == "commit":
            trigger = perf_counter_ns()
            if speculative is None:
                speculative = asr_worker.submit(transcribe, padded[segment_start:frame_end]), trigger
            decoded, decode_start = speculative
            timestamp = offset_timestamp(lines[-1][0], speech_starts[-1][0] // rate)
            commits.append(request_worker.submit(
                send, decoded, trigger, timestamp, not commits, decode_start,
            ))
            speculative = None
            last_commit = frame_end

    segments = []
    for index, pending in enumerate(commits):
        response = pending.result()
        next_speech = speech_starts[index + 1][1] if index + 1 < len(speech_starts) else None
        reply = response.get("response", {}).get("reply", "").strip()
        visible = bool(reply and reply != "None" and (next_speech is None or response["ready_ns"] < next_speech))
        segments.append(response | {
            "suggestion_visible": visible,
            "candidate_resumed_before_ready": bool(next_speech and response.get("ready_ns", 0) >= next_speech),
        })
    record = {"turn": turn, "segments": segments, "detected_candidate_segments": len(speech_starts)}
    if not segments or len(segments) != len(speech_starts):
        return record | {"status": None, "error": "dropped_no_final_vad_trigger"}, session
    last = segments[-1]
    if any(r.get("status") != 200 or not r.get("session_continued") for r in segments):
        failed = next(r for r in segments if r.get("status") != 200 or not r.get("session_continued"))
        return record | {
            "status": failed["status"] if failed["status"] != 200 else None,
            "error": failed.get("error", "dropped_segment_request"),
        }, session
    trigger, finalized, ready = (last[key] for key in ("trigger_ns", "finalized_ns", "ready_ns"))
    record["premature_suggestion_visible"] = any(
        r["suggestion_visible"] and r["ready_ns"] < source_end for r in segments
    )
    if trigger < source_end:
        return record | {"status": None, "error": "dropped_premature_final_vad"}, session
    return last | record | {
        "speech_end_to_trigger_ms": (trigger - source_end) / 1_000_000,
        "transcription_finalization_ms": (finalized - trigger) / 1_000_000,
        "vad_trigger_to_display_ready_ms": (ready - trigger) / 1_000_000,
        "speech_end_to_display_ready_ms": (ready - source_end) / 1_000_000,
        "dispatch_parse_delivery_ms": (ready - finalized) / 1_000_000 - last["latency_ms"],
        "asr_started_before_trigger_ms": (trigger - last["asr_started_ns"]) / 1_000_000,
    }, session
