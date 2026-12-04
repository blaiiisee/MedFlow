from medflow.audio_turns import PauseScheduler, restore_duration_question


def test_speech_resuming_before_commit_restarts_silence():
    scheduler = PauseScheduler(silence_frames=3, speculation_frames=1)
    frames = [True, False, False, True, False, False, False]
    assert [scheduler.observe(frame) for frame in frames] == [
        "speech_started", "speculate", None, "speech_resumed", "speculate", None, "commit",
    ]


def test_idle_after_commit_does_not_drop_next_speech():
    scheduler = PauseScheduler(silence_frames=2)
    frames = [True, False, False, False, True, True, False, False, False]
    assert [scheduler.observe(frame) for frame in frames] == [
        "speech_started", None, "commit", None, "speech_started", None, None, "commit", None,
    ]


def test_duration_question_restoration_respects_ellipsis_and_statements():
    assert restore_duration_question("And how long is the call.") == "And how long is the call?"
    assert restore_duration_question("And how long...") == "And how long..."
    assert restore_duration_question("And the call lasts thirty minutes.") == "And the call lasts thirty minutes."
