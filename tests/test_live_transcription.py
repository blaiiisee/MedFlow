from dataclasses import replace
from queue import Queue
from struct import pack
from threading import Event
from types import SimpleNamespace

import pytest

from medflow.live_transcription import (
    DEFAULT_MIC_MIN_DBFS, DEFAULT_MIC_SILENCE_MS, DEFAULT_SYSTEM_SILENCE_MS, FRAME_BYTES, FRAME_MS, RATE,
    SILENCE, STAFFING_BRIEF_TURN_MS, STAFFING_VOCABULARY, SpeechBuffer, TranscriptJob, WindowsAudioInput, dialogue_audio_context,
    filter_transcript, listen, speech_detector, transcribe_job,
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


@pytest.mark.parametrize("resumes", [False, True])
def test_provisional_audio_matches_only_the_committed_pause(resumes):
    voiced = b"\x01" * FRAME_BYTES
    buffer = SpeechBuffer("System", lambda frame: frame == voiced, silence_ms=300, partial_ms=0,
                          preserve_pauses=True, speculate_ms=120)
    assert buffer.observe(voiced) is None
    for _ in range(11):
        assert buffer.observe(SILENCE) is None
    early = buffer.observe(SILENCE)
    assert not early.final and early.boundary == "speculate"
    if resumes:
        assert buffer.observe(voiced) is None
    silence_so_far = 0 if resumes else 12
    jobs = [job for _ in range(silence_so_far, 30) if (job := buffer.observe(SILENCE))]
    final = jobs[-1]
    assert final.final and final.boundary == "pause"
    assert (early.pcm == final.pcm) is not resumes
    if resumes:
        assert jobs[0].boundary == "speculate" and jobs[0].pcm == final.pcm


def test_brief_candidate_fragment_keeps_middle_pause_and_longer_turn_uses_normal_silence():
    voiced = b"\x01" * FRAME_BYTES
    brief_frames = STAFFING_BRIEF_TURN_MS // FRAME_MS
    buffer = SpeechBuffer("System", lambda frame: frame == voiced, silence_ms=300, partial_ms=0,
                          preserve_pauses=True, speculate_ms=120, brief_silence_ms=460)
    for _ in range(brief_frames):
        assert buffer.observe(voiced) is None
    first_pause = [job for _ in range(380 // FRAME_MS) if (job := buffer.observe(SILENCE))]
    assert [job.boundary for job in first_pause] == ["speculate"]
    assert buffer.observe(voiced) is None

    final_pause = [job for _ in range(300 // FRAME_MS) if (job := buffer.observe(SILENCE))]
    provisional, final = final_pause
    assert [job.boundary for job in final_pause] == ["speculate", "pause"]
    assert final.turn == first_pause[0].turn
    assert final.pcm == provisional.pcm == voiced * brief_frames + SILENCE * 38 + voiced + SILENCE * 10

    assert buffer.observe(voiced) is None
    brief_pause = [job for _ in range(460 // FRAME_MS - 1) if (job := buffer.observe(SILENCE))]
    assert [job.boundary for job in brief_pause] == ["speculate"]
    assert buffer.observe(SILENCE).boundary == "pause"


@pytest.mark.parametrize("same_audio", [True, False])
def test_listener_only_publishes_committed_audio(monkeypatch, same_audio):
    early = TranscriptJob("System", 1, "09:00:00", SILENCE, False, 100, "speculate", None)
    final = replace(early, pcm=SILENCE if same_audio else b"\x01" * FRAME_BYTES,
                    final=True, boundary="pause", paused_ms=400)
    speech = SimpleNamespace(pause=SimpleNamespace(active=True, quiet_frames=12), turn=1, speculation_frames=12)
    decoding_started = Event()
    stop = Event()
    decoded = []
    emitted = []
    jobs = iter((early, final))

    def read_jobs():
        job = next(jobs, None)
        if job is final:
            assert decoding_started.wait(2)
        if job:
            yield job

    def decode(_client, job):
        decoded.append(job)
        decoding_started.set()
        return ("partial" if job is early else "complete"), 4.0

    def emit(kind, **fields):
        emitted.append((kind, fields))
        stop.set()

    monkeypatch.setattr("medflow.live_transcription.transcribe_job", decode)
    monkeypatch.setattr("medflow.live_transcription.emit_event", emit)
    listen(None, [SimpleNamespace(speech=speech, read_jobs=read_jobs)],
           [SimpleNamespace(is_active=lambda: True)], stop, json_lines=True)

    assert decoded == ([early] if same_audio else [early, final])
    assert len(emitted) == 1
    assert emitted[0][1]["boundary"] == "pause"
    assert emitted[0][1]["text"] == ("partial" if same_audio else "complete")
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
    ("[keyboard clicking]", ""), ("you", ""), ("I work days. I work days.", "I work days."),
    ("[dog barking] Oh.", "[dog barking] Oh."), ("Oh.", "Oh."),
])
@pytest.mark.parametrize("prompt", [None, STAFFING_VOCABULARY])
def test_live_decode_uses_clip_context_and_filters_transcript(decoded, expected, prompt):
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


@pytest.mark.parametrize("text", [
    "(mouse clicking)", "[keyboard clicking]", "[click click click click]", "(typing)", "(buzzer)",
    "[sound of paper rustling]", "(audio fades)", "[TAKE VO]", "(The Board of Trustees Meeting)",
    ".", "[", "...", "you", "And", "So,", "Um.",
])
def test_filter_drops_only_standalone_noise_and_fragments(text):
    assert filter_transcript(text) == ""


@pytest.mark.parametrize("text", [
    "Yes.", "Nope.", "No. No.", "You?", "And?", "And Friday.", "ER", "RN", "Monday.", "$54", "5350",
    "Please use $54 as an...", "I said $52. I said $54.", "[click] Don't contact them.", "(No.)",
    "What percentage do they match?",
])
def test_filter_keeps_short_answers_questions_and_corrections(text):
    assert filter_transcript(text) == text


def test_filter_collapses_only_consecutive_sentence_repetitions_in_one_decode():
    sentence = "I saw something about virtual visits."
    assert filter_transcript(f"{sentence} {sentence} {sentence} Does that cover family?") == (
        f"{sentence} Does that cover family?"
    )
    assert filter_transcript(f"Yes. {sentence} {sentence}") == f"Yes. {sentence}"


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


def test_stop_closes_a_turn_at_the_decoder_limit(monkeypatch):
    monkeypatch.setattr("medflow.live_transcription.MAX_TURN_FRAMES", 1)
    voiced = b"\x01" * FRAME_BYTES
    buffer = SpeechBuffer("System", lambda frame: frame == voiced, silence_ms=30, partial_ms=0,
                          preserve_pauses=True)

    first = buffer.observe(voiced)
    final = buffer.finish()

    assert first.boundary == "limit"
    assert final.boundary == "stop"
    assert final.started_ms == first.started_ms
    assert final.pcm == b""
    assert buffer.finish() is None


def test_stop_drains_queued_pcm_and_partial_resampler_frame_on_both_inputs(monkeypatch):
    np = pytest.importorskip("numpy")
    voice = b"\x01" * FRAME_BYTES
    tail = voice[:FRAME_BYTES // 2]
    stop = Event()
    finish_requested = Event()
    stopped_streams = []
    all_stopped = Event()
    segments = []

    def input_with_queued_speech(source):
        channel = WindowsAudioInput.__new__(WindowsAudioInput)
        channel.np = np
        channel.channels = 1
        channel.chunks = Queue(maxsize=100)
        channel.overflow = Event()
        channel.pcm = bytearray()
        channel.speech = SpeechBuffer(source, lambda frame: frame.startswith(tail), silence_ms=30, partial_ms=0,
                                      preserve_pauses=True)
        channel.resampler = SimpleNamespace(
            resample_chunk=lambda data, last=False: np.frombuffer(tail, dtype="<i2") if last else data,
            clear=lambda: None,
        )
        return channel

    mic = input_with_queued_speech("Microphone")
    system = input_with_queued_speech("System")
    mic.chunks.put(voice + 3 * SILENCE)

    def stop_stream(source):
        stopped_streams.append(source)
        if len(stopped_streams) == 2:
            all_stopped.set()

    streams = [SimpleNamespace(is_active=lambda: True, stop_stream=lambda: stop_stream("Microphone")),
               SimpleNamespace(is_active=lambda: True, stop_stream=lambda: stop_stream("System"))]

    def decode(_client, job):
        if job.boundary == "pause":
            # Add the closing frames while the previous utterance is still decoding.
            mic.chunks.put(voice)
            system.chunks.put(voice)
            finish_requested.set()
            stop.set()
            assert all_stopped.wait(2)
            return "Opening", 0
        assert job.pcm.endswith(tail + bytes(len(tail)))
        assert stopped_streams == ["Microphone", "System"]
        return f"{job.source} closing", 0

    # Starting this way keeps the test independent of the wall clock and actual devices.
    mic.last_chunk = system.last_chunk = float("inf")
    monkeypatch.setattr("medflow.live_transcription.transcribe_job", decode)
    monkeypatch.setattr("medflow.live_transcription.emit_event", lambda _, **fields: segments.append(fields))

    listen(None, [mic, system], streams, stop, json_lines=True, finish_requested=finish_requested)

    assert [(item["text"], item["boundary"]) for item in segments] == [
        ("Opening", "pause"), ("Microphone closing", "stop"), ("System closing", "stop"),
    ]


def test_repeated_two_sentence_loop_preserves_following_speech():
    block = "Yes, I am interested. How will they get my resume? "
    assert filter_transcript(block * 8 + "Please ask first.") == block + "Please ask first."
