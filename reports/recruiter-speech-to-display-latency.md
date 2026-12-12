# Recruiter speech-to-display latency

The Windows staffing profile now finalizes candidate playback after 300 ms of VAD silence, down from 460 ms. It starts a local Whisper decode at 120 ms of silence and reuses that result only when the committed audio matches byte for byte. Resumed speech invalidates the earlier snapshot when it changes the audio. The desktop continues to send only a committed transcript to the live endpoint. The microphone threshold stays at 370 ms.

The production prompt still asks for at most 12 words for a simple answer. Both captures use the same 15-word scoring ceiling, 1.500 s hard deadline and 1.200 s ideal. The new run and baseline had identical PDF hashes and synthetic speech annotations in all five suites. Both used real Whisper, Hermes, PaddleOCR, and the Windows desktop.

## Desktop results

| Measure | Baseline | Earlier finalization and decode |
| --- | ---: | ---: |
| Correct within 15 words | 19/24 (79.2%) | 22/24 (91.7%) |
| Result within 1.500 s | 5/24 | 15/24 |
| Correct within 15 words and 1.500 s | 3/24 | 13/24 |
| Result within 1.200 s | 2/24 | 6/24 |
| Usable outcomes | 22/24 | 24/24 |
| Speech-to-display p50 across scheduled turns | 1.68 s | 1.37 s |
| Speech-to-display p95 across scheduled turns | No finite p95 | 1.71 s |
| Speech-to-display p95 among usable outcomes | 1.92 s | 1.71 s |
| Speech end to API dispatch p95 among usable outcomes | 691 ms | 435 ms |
| API round-trip p95 on the same desktop outcomes | 1,233 ms | 1,258 ms |

The change cut about 256 ms from p95 before API dispatch. The desktop p95 among usable results improved by about 213 ms. Both component percentiles are measured separately. The **1.500 s gate remains unmet**. The model request is now the larger measured delay.

| Suite sample | Correct baseline → new | Within 1.500 s baseline → new |
| --- | ---: | ---: |
| Scheduling, pay, interview, credentialing and consent | 5/5 → 5/5 | 0/5 → 2/5 |
| Tenure and dates | 4/5 → 4/5 | 3/5 → 3/5 |
| Scope and credentials | 3/4 → 4/4 | 0/4 → 3/4 |
| Numbers and authority | 4/5 → 5/5 | 1/5 → 3/5 |
| Context recovery | 3/5 → 4/5 | 1/5 → 4/5 |

Both misses in the new desktop run involved multi-sentence candidate responses split across two requests. The tenure correction produced silence where the rubric expected the next topic. The release-handoff reply advanced to interview scheduling before the expected onsite availability check. These cases matter when evaluating pauses inside human speech.

## Frozen-transcript API replay

All five suites also replayed the same 166 finalized transcripts against the unchanged inference prompt and source-answer logic. This measures finalized text to reply. Timing differences here reflect repeat-run variation because the changed audio path is outside this measurement.

| API measure | Baseline | Rerun |
| --- | ---: | ---: |
| Correct within 15 words | 156/166 (94.0%) | 156/166 (94.0%) |
| p95 | 1.33 s | 1.26 s |
| Result within 1.500 s | 165/166 | 166/166 |
| Result within 1.200 s | 150/166 | 150/166 |
| Correct within 15 words and 1.500 s | 155/166 | 156/166 |
| Frozen critical-error flags | 0 | 0 |

| API suite | Correct baseline → new | p95 baseline → new |
| --- | ---: | ---: |
| Scheduling, pay, interview, credentialing and consent | 59/64 → 59/64 | 1.35 → 1.33 s |
| Tenure and dates | 23/26 → 24/26 | 1.16 → 1.16 s |
| Scope and credentials | 21/23 → 23/23 | 1.16 → 1.18 s |
| Numbers and authority | 25/25 → 23/25 | 1.33 → 1.26 s |
| Context recovery | 28/28 → 27/28 | 1.17 → 1.14 s |

## Reproduce

Use the built Windows desktop and the configured inference and OCR services. Run the desktop replay and then the frozen transcript replay to keep their workloads separate.

```powershell
$desktop = '../MedFlow Frontend/MedFlow.Desktop/bin/Release/net10.0-windows/MedFlow.Desktop.dll'
uv run --no-sync --extra windows-audio --with reportlab --with pillow --with rapidocr-onnxruntime python scripts/recruiter_transcription_desktop_deadline.py --desktop $desktop --output reports/desktop-latency-repeat.json
uv run --no-sync python scripts/recruiter_transcription_workflow.py --live-only --audio-capture reports/recruiter-transcription-audio.json --output reports/live-latency-repeat.json
```

All 154 backend tests passed, including coverage for speech resumption, exact decode reuse, and publishing only the committed segment.

[Desktop baseline](recruiter-transcription-desktop-verified-15.json) · [New desktop evidence](recruiter-transcription-desktop-latency-300.json) · [API baseline](recruiter-transcription-live-tuned-15.json) · [New API evidence](recruiter-transcription-live-latency-300.json)
