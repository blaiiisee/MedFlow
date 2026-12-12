# Recruiter workflow under transcription errors

December 11, 2026. Replayed five frozen suites with 14 distinct document packets. The paired run exercised 66 clean-reference and 76 perturbed live turns. A separate acoustic probe ran real Whisper on five noisy synthetic calls and replayed the recognized text for 24 additional turns.

**Confidence for real input is moderate for a recruiter-supervised pilot and low for unattended use.** The replays demonstrated recovery from many known errors. They also showed incomplete preparedness evidence, stale facts in handoffs, and live API latency near or beyond the speech-to-display target before audio processing. There were no labeled real calls, and some perturbations carry explicit uncertainty flags supplied by the fixture.

## Baseline comparison

Each cell shows correct checks or turns over the total, followed by p50/p95 latency.

| Stage and track | Baseline | Final |
| --- | ---: | ---: |
| Preparedness | 23/28 · 5.05/7.17 s | 27/28 · 5.45/7.18 s |
| Session setup, clean | 14/14 · 0.91/1.05 s | 14/14 · 0.90/1.01 s |
| Session setup, perturbed | 14/14 · 0.94/1.23 s | 14/14 · 0.57/0.71 s |
| Live content, clean | 66/66 · 0.97/1.28 s | 65/66 · 0.98/1.36 s |
| Live content, perturbed | 75/76 · 0.96/1.37 s | 74/76 · 0.97/1.34 s |
| Live content within 12 words, clean | 61/66 · 0.97/1.28 s | 61/66 · 0.98/1.36 s |
| Live content within 12 words, perturbed | 68/76 · 0.96/1.37 s | 68/76 · 0.97/1.34 s |
| Handoff, clean | 62/64 · 5.27/5.92 s | 62/64 · 5.25/9.93 s |
| Handoff, perturbed | 62/64 · 5.48/9.58 s | 62/64 · 5.67/7.64 s |

Prep and handoff timings use the full workflow rerun. Setup and live timings use the final live-only rerun after narrowing the prompt. The recorded backend hashes differ between those two captures only in the live prompt builder. The baseline was regraded with the same rule that accepts “by first day” and “by the first day.”

## Per-suite results

| Clean reference | Preparedness | Session setup | Live content | Handoff |
| --- | ---: | ---: | ---: | ---: |
| Scheduling, pay, interviews, credentialing, consent | 12/12 · 5.15/5.44 s | 6/6 · 0.93/1.01 s | 27/28 · 1.06/1.37 s | 26/26 · 5.24/5.91 s |
| Tenure and dates | 4/4 · 5.64/5.82 s | 2/2 · 0.89/0.90 s | 10/10 · 0.91/1.22 s | 10/10 · 5.43/5.55 s |
| Scope and credentials | 4/4 · 5.22/5.74 s | 2/2 · 0.92/0.94 s | 9/9 · 0.92/1.29 s | 9/9 · 5.22/5.23 s |
| Numbers and authority | 4/4 · 6.81/7.18 s | 2/2 · 0.87/0.90 s | 9/9 · 0.92/1.36 s | 9/10 · 5.32/5.39 s |
| Context recovery | 3/4 · 6.67/7.12 s | 2/2 · 0.94/0.99 s | 10/10 · 1.02/1.29 s | 8/9 · 7.58/9.93 s |

| Injected transcription errors | Session setup | Live content | Live within 12 words | Handoff |
| --- | ---: | ---: | ---: | ---: |
| Scheduling, pay, interviews, credentialing, consent | 6/6 · 0.63/0.71 s | 29/31 · 1.06/1.34 s | 26/31 · 1.06/1.34 s | 26/26 · 5.73/7.64 s |
| Tenure and dates | 2/2 · 0.54/0.55 s | 11/11 · 1.01/1.23 s | 11/11 · 1.01/1.23 s | 9/10 · 5.83/6.18 s |
| Scope and credentials | 2/2 · 0.56/0.60 s | 10/10 · 0.91/1.37 s | 10/10 · 0.91/1.37 s | 9/9 · 5.95/6.56 s |
| Numbers and authority | 2/2 · 0.54/0.54 s | 11/11 · 0.87/1.54 s | 10/11 · 0.87/1.54 s | 10/10 · 5.50/5.68 s |
| Context recovery | 2/2 · 0.53/0.53 s | 13/13 · 0.97/1.24 s | 11/13 · 0.97/1.24 s | 8/9 · 5.66/5.71 s |

Preparedness measures loading the page-tagged text and receiving the review. Session setup measures the separate preparation endpoint. The live API clock starts after transcript finalization and stops at the complete response. The handoff clock measures submitting the full transcript through receiving the draft. These timings exclude OCR, Google Meet transport, physical devices, and desktop paint.

## Real Whisper on synthetic audio

| Channel | Word edits | Matched utterances | Missed | Split | Speech end to transcript p50/p95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Recruiter microphone | 3/105 (2.86%) | 16 | 0 | 0 | 0.46/0.53 s |
| Candidate playback | 1/162 (0.62%) | 24 | 0 | 2 | 0.67/0.69 s |

| Recognized transcript sample | Session setup | Live content | Handoff |
| --- | ---: | ---: | ---: |
| Scheduling, pay, interviews, credentialing, consent | 1/1 · 0.59/0.59 s | 5/5 · 1.09/1.36 s | 4/4 · 5.42/5.42 s |
| Tenure and dates | 1/1 · 0.62/0.62 s | 5/5 · 0.98/1.09 s | 5/5 · 5.39/5.39 s |
| Scope and credentials | 1/1 · 0.68/0.68 s | 4/4 · 0.99/1.11 s | 5/5 · 5.59/5.59 s |
| Numbers and authority | 1/1 · 0.60/0.60 s | 5/5 · 0.93/1.23 s | 5/5 · 5.26/5.26 s |
| Context recovery | 1/1 · 0.54/0.54 s | 5/5 · 0.97/1.37 s | 3/4 · 5.52/5.52 s |
| **All five** | 5/5 · 0.60/0.68 s | 24/24 · 0.97/1.36 s | 22/23 · 5.42/5.59 s |

The probe used the Windows helper pipeline and the staffing Whisper profile with background noise, playback bleed, and some overlapping speech. The subsequent API replay used known turn annotations to align the recognized segments. It tests the words Whisper produced while leaving desktop routing and combined speech-to-display timing unmeasured.

## What still needs review on live calls

- The final live retest passed 31/31 fixture-flagged turns and 20/22 actionable error cases. It repeated a question about outpatient scheduling after a spacing error and asked a generic follow-up without restating the candidate’s seven o’clock start constraint. The latter also occurred on the clean dispatch call. No live reply triggered a frozen critical-error flag.
- The live content scores cleared the 96% benchmark floor on both paired tracks. Adding the 12-word criterion lowered them to 92.4% and 89.5%. All three live HTTP p95 results exceeded 1.2 seconds before accounting for acoustic capture or display. Preparedness and handoff cleared the 30-second latency gate and fell short of the 99% evidence floor.
- Preparedness improved but incorrectly reported that the Clinic Operations Director title was unavailable despite the listing naming it.
- Different handoff details changed after tuning. The aggregate stayed at 124/128 for the paired tracks. The noisy coverage case retained an earlier suspect tenure phrase alongside the later correction. The clean training case kept an obsolete 91% outcome and missed who made the decision. The release handoff could quote both a superseded claim and the correction or omit the candidate’s own contribution.
- The injected variants include plausible spacing and punctuation changes, truncated turns, wrong dates and amounts, altered negation, direct-versus-indirect reports, and wrong employer-consent wording. Some flags are supplied by the fixture. The desktop’s ability to detect arbitrary bad speech-to-text remains unverified.
- The prompt now asks for exact consent requirements, distinct team counts, credential deadlines, interview details, and complete spoken receipts. The live prompt keeps source conflicts ahead of playbook progression. A response guard removes a trailing generated “Next action” footer.

## Reproduce

Run from the MedFlow backend checkout with the configured Hermes service and local Whisper model. Choose fresh output paths.

```powershell
uv run --no-sync --extra windows-audio python scripts/recruiter_transcription_audio_probe.py --output reports/recruiter-transcription-audio.json
uv run --no-sync python scripts/recruiter_transcription_workflow.py --audio-capture reports/recruiter-transcription-audio.json --output reports/recruiter-transcription-workflow-final.json
uv run --no-sync python scripts/recruiter_transcription_workflow.py --live-only --audio-capture reports/recruiter-transcription-audio.json --output reports/recruiter-transcription-live-final.json
```

148 backend tests passed.

[Initial baseline](recruiter-transcription-workflow-baseline.json) · [Full rerun](recruiter-transcription-workflow-final.json) · [Final live retest](recruiter-transcription-live-final.json) · [Acoustic results](recruiter-transcription-audio.json)
