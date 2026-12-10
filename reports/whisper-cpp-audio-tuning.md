# Whisper.cpp two-channel tuning

The tuned profile uses the installed `ggml-base.en-q8_0.bin` model on the
Intel i7-12700 CPU. It uses six decoder threads on this workstation, a 380 ms
mic pause, a 480 ms system pause, and an encoder context sized to each
buffered clip. The original profile used four threads, 500 ms for both inputs,
and the full encoder context. Shorter pauses tested during tuning increased
split turns. The final profile also drops standalone non-speech markers and
requests plain text without timestamps.

## Real-time replay

The benchmark streamed two synthetic conversations through the Windows helper's
capture queues, stereo downmix, resampler, voice detector, turn buffer, and
shared whisper.cpp decoder. It used 19 intended lines per source. The mic mix
included quiet speech, background noise, reflections, and playback bleed.
The system mix included narrowband speech and a non-dialogue tone.

Latency starts at the scheduled end of each reference utterance and ends when
its last matching transcript segment is emitted. Word error rate compares
each source's concatenated transcript after normalizing case, punctuation,
and common number formats.

| Source | Profile | Word errors | Missed | Split | Merged | Extra | Median | Slowest | Under 0.8 s |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Mic | Baseline | 2/152 (1.32%) | 0 | 3 | 1 | 0 | 0.993 s | 4.583 s | 0/19 |
| Mic | Tuned | 3/152 (1.97%) | 0 | 3 | 0 | 0 | 0.484 s | 0.514 s | 19/19 |
| System | Baseline | 1/113 (0.88%) | 0 | 2 | 0 | 0 | 1.111 s | 1.180 s | 0/19 |
| System | Tuned | 2/113 (1.77%) | 0 | 2 | 0 | 0 | 0.684 s | 0.719 s | 19/19 |

The slowest baseline mic line was part of a merged turn. The tuned profile
separated those turns. It made one additional homophone substitution per
source, “roll” for “role” and “bass” for “base.” Both profiles transcribed
the second 16-line conversation without word errors.

[Replay commands](../README.md#benchmark-both-transcription-paths)

## Recruiting vocabulary experiment

The `staffing-balanced` benchmark profile adds an initial Whisper vocabulary
prompt for healthcare staffing. It uses the same base English model and
clip-sized encoder context as the tuned helper, with eight threads and
370 ms mic and 460 ms system pauses. The comparison covers the two earlier
dialogues and a fresh third dialogue, for 54 lines and 432 reference words.

| Source | Current WER | Staffing WER | Current median | Staffing median | Staffing max |
| --- | ---: | ---: | ---: | ---: | ---: |
| Mic | 4/231 (1.73%) | 2/231 (0.87%) | 0.483 s | 0.461 s | 0.513 s |
| System | 4/201 (1.99%) | 1/201 (0.50%) | 0.685 s | 0.669 s | 0.704 s |
| Combined | 8/432 (1.85%) | 3/432 (0.69%) | | | |

Both profiles captured all 54 lines. Each split six mic lines and four system
lines. The staffing profile removed an extra system event seen with the
current profile. On the fresh dialogue alone, it made one word error in
167 reference words.

Both columns use the same normalization for equivalent compound spellings,
including `child care` and `childcare`. Counting that spelling difference as
two edits gives the staffing profile 5/432 (1.16%). These measurements apply
to the synthetic recruiting dialogues used here.

## Desktop integration

The desktop recruiter workflow selects `staffing-balanced` when it launches
the transcription helper. The frontend replay injects synthetic PCM at the
capture queues and runs the same helper, desktop process launcher, and
transcript assembler used during a live call. Its timing ends when the
desktop assembles the final line. A standalone noise label such as
`[dog barking]` is filtered before it enters the displayed transcript.

| Source | Normalized WER | Standalone staffing median | Desktop median | Desktop max |
| --- | ---: | ---: | ---: | ---: |
| Mic | 2/231 (0.87%) | 460.8 ms | 461.3 ms | 508.1 ms |
| System | 1/201 (0.50%) | 668.5 ms | 671.8 ms | 716.7 ms |

All 54 lines appeared in the desktop transcript and finished in under
800 ms. There were six split mic lines and four split system lines, with
zero missed lines, merged turns, or extra transcript lines.
