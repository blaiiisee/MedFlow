from struct import pack
from types import SimpleNamespace

from medflow.live_transcription import (
    DEFAULT_MIC_MIN_DBFS, DEFAULT_SILENCE_MS, FRAME_BYTES, FRAME_MS, SILENCE, SpeechBuffer, speech_detector,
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


def test_default_pause_commits_at_500_ms():
    voiced = b"\x01" * FRAME_BYTES
    buffer = SpeechBuffer("System", lambda frame: frame == voiced, silence_ms=DEFAULT_SILENCE_MS, partial_ms=0)

    assert buffer.observe(voiced) is None
    for elapsed_ms in range(FRAME_MS, 500, FRAME_MS):
        assert buffer.observe(SILENCE) is None, elapsed_ms
    assert buffer.observe(SILENCE).final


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
