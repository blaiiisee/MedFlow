from struct import pack
from types import SimpleNamespace

import pytest

from medflow.live_transcription import (
    DEFAULT_MIC_MIN_DBFS, DEFAULT_MIC_SILENCE_MS, DEFAULT_SYSTEM_SILENCE_MS, FRAME_BYTES, FRAME_MS, RATE,
    SILENCE, STAFFING_VOCABULARY, SpeechBuffer, TranscriptJob, dialogue_audio_context, speech_detector, transcribe_job,
)


def test_speech_resuming_inside_pause_preserves_audio_in_final_result():
    voiced = b"\x01" * FRAME_BYTES
    buffer = SpeechBuffer("System", lambda frame: frame == voiced, silence_ms=120, partial_ms=2 * FRAME_MS)
    short_pause = 120 // FRAME_MS - 1

    assert buffer.observe(voiced) is None
    preview = buffer.observe(voiced)
    assert not preview.final
    assert preview.pcm == voiced * 2
    for _ in range(short_pause):
        assert buffer.observe(SILENCE) is None
    resumed = buffer.observe(voiced)
    assert not resumed.final
    for _ in range(short_pause):
        assert buffer.observe(SILENCE) is None
    final = buffer.observe(SILENCE)
    assert final.final
    assert final.source == "System"
    assert final.turn == preview.turn
    assert final.pcm == voiced * 2 + SILENCE * short_pause + voiced + SILENCE * (100 // FRAME_MS)
    assert buffer.observe(SILENCE) is None


def test_microphone_and_system_have_independent_pause_state():
    voiced = b"\x01" * FRAME_BYTES
    system = SpeechBuffer("System", lambda frame: frame == voiced, silence_ms=2 * FRAME_MS, partial_ms=0)
    mic = SpeechBuffer("Microphone", lambda frame: frame == voiced, silence_ms=2 * FRAME_MS, partial_ms=0)

    assert system.observe(voiced) is None
    assert system.observe(SILENCE) is None
    assert mic.observe(voiced) is None
    assert system.observe(SILENCE).source == "System"
    assert mic.pause.active
    assert mic.observe(SILENCE) is None
    assert mic.observe(SILENCE).source == "Microphone"


def test_mic_floor_rejects_quiet_playback_without_gating_system_audio():
    quiet_playback = pack("<h", 200) * (FRAME_BYTES // 2)
    local_voice = pack("<h", 400) * (FRAME_BYTES // 2)
    vad = SimpleNamespace(is_speech=lambda frame, _rate: frame != SILENCE)
    mic = SpeechBuffer("Microphone", speech_detector(vad, DEFAULT_MIC_MIN_DBFS), silence_ms=2 * FRAME_MS, partial_ms=0)
    system = SpeechBuffer("System", speech_detector(vad), silence_ms=2 * FRAME_MS, partial_ms=0)

    for _ in range(3):
        assert mic.observe(quiet_playback) is None
        assert system.observe(quiet_playback) is None
    assert not mic.pause.active
    assert system.pause.active
    assert mic.observe(local_voice) is None
    assert mic.pause.active
    assert mic.observe(quiet_playback) is None
    assert mic.observe(quiet_playback).final
    assert mic.observe(SILENCE) is None


@pytest.mark.parametrize(("source", "silence_ms"), [
    ("Microphone", DEFAULT_MIC_SILENCE_MS), ("System", DEFAULT_SYSTEM_SILENCE_MS),
])
def test_source_pause_commits_at_configured_interval(source, silence_ms):
    voiced = b"\x01" * FRAME_BYTES
    buffer = SpeechBuffer(source, lambda frame: frame == voiced, silence_ms=silence_ms, partial_ms=0)

    assert buffer.observe(voiced) is None
    for elapsed_ms in range(FRAME_MS, silence_ms, FRAME_MS):
        assert buffer.observe(SILENCE) is None, elapsed_ms
    assert buffer.observe(SILENCE).final


def test_encoder_context_covers_whole_live_chunk_plus_padding():
    assert dialogue_audio_context(RATE * 2) == 320
    assert dialogue_audio_context(RATE * 2 * 20) == 1070
    assert dialogue_audio_context(RATE * 2 * 30) == 1500


@pytest.mark.parametrize(("decoded", "expected"), [
    ("[beep]", ""), ("[dog barking]", ""), ("(dog barking)", ""),
    ("[dog barking] Oh.", "[dog barking] Oh."), ("Oh.", "Oh."),
])
@pytest.mark.parametrize("prompt", [None, STAFFING_VOCABULARY])
def test_live_decode_uses_clip_context_and_drops_only_non_speech_markers(decoded, expected, prompt):
    class Client:
        def post(self, route, *, files, data, timeout):
            assert route == "inference"
            options = {"response_format": "json", "audio_ctx": "320", "no_timestamps": "true"}
            if prompt:
                options["prompt"] = prompt
            assert data == options
            return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"text": decoded})

    job = TranscriptJob("System", 1, "09:00:00", SILENCE, True, 0, "pause", 500)
    assert transcribe_job(Client(), job, prompt=prompt)[0] == expected


def test_structured_decoder_limit_does_not_split_the_pause(monkeypatch):
    monkeypatch.setattr("medflow.live_transcription.MAX_TURN_FRAMES", 3)
    voiced = b"\x01" * FRAME_BYTES
    buffer = SpeechBuffer("System", lambda frame: frame == voiced, silence_ms=30, partial_ms=0,
                          preserve_pauses=True)

    assert buffer.observe(voiced) is None
    assert buffer.observe(voiced) is None
    first = buffer.observe(SILENCE)
    assert first.boundary == "limit"
    assert buffer.observe(SILENCE) is None
    assert buffer.observe(voiced) is None  # Resumption cancels the original pause.
    second = buffer.observe(SILENCE)
    assert second.boundary == "limit"
    assert buffer.observe(SILENCE) is None
    final = buffer.observe(SILENCE)
    assert final.boundary == "pause"
    assert final.pcm == b""  # The decoder only sees the two voiced chunks.
    assert {first.turn, second.turn, final.turn} == {1}
    assert first.started_ms == second.started_ms == final.started_ms
