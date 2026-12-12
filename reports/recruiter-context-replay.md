# Live recruiter context replay

## Method

I replayed the saved NP call in timestamp order. All 131 lines went in unchanged, grouped into 64 candidate dispatches. Each request had only the recruiter speech since the previous dispatch and the current candidate line. The reference packet contained the résumé, job listing and recruiter playbook. I used the script after inference to check intended questions. The script, answer keys and future turns were excluded from model input. The call stops after limited résumé consent. I did not fill in the missing ending.

The runner used a fresh MedFlow process and the configured Hermes service, numbered turns, document answers enabled and reasoning effort set to `none`. Hermes exposed only its service alias. The underlying model identity could not be verified. These changes affect inference and context handling. They leave model weights, Whisper, capture, the UI and the 3 s upstream timeout unchanged.

I counted every visible reply, including repeats and clarifications. A reply passes manual review if a recruiter can use it directly and it answers the question, asks for a necessary clarification, handles a constraint or advances a relevant playbook step. A clarification can be useful even when the original question cannot be reconstructed. Unsupported assertions, premature commitments, unrelated answers, redundant prompts and instructions to the recruiter fail. I report missed questions separately. No silent turn or HTTP failure earns credit.

Timing is nearest-rank p95 for HTTP dispatch through response. It excludes call preparation, audio, recognition, UI and session recovery between requests. Live server response time varied across runs. A p95 below 1.2 s still allows individual requests to miss that deadline.

## Saved call

| Run | Useful / shown | Silent | HTTP errors | Shown p95 | All p95 | Shown ≥1.2 s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Before changes | 33/52 (63.5%) | 12 | 0 | 1,413 ms | 1,369 ms | 14 |
| Revised, run 1 | 43/45 (95.6%) | 19 | 0 | 1,222 ms | 1,199 ms | 3 |
| Revised, run 2 | 40/44 (90.9%) | 20 | 0 | 1,217 ms | 1,207 ms | 4 |

Both revised runs used the same code and inputs. Across these repeats I judged 83/89 visible replies useful (93.3%). These are repeated observations of one call. They do not establish population accuracy. All 89 arrived within 1.5 s. The 1.2 s target and 95% usefulness goal were both missed in aggregate. Intermediate development runs included 502 and 504 errors. A fresh session restored accepted turns so later questions could proceed.

### Manual review by candidate turn number

- Before changes, I marked turns 4, 5, 7, 10, 11, 12, 14, 17, 19, 20, 22, 25, 34, 38, 45, 48, 54, 62 and 63 as misses. They included repeated prompts, follow-ups triggered by noise, instructions instead of spoken questions, and unsupported conclusions about duties, pay or permission.
- In both revised runs, 7 and 63 asked for clarification by echoing garbled wording about the center and the résumé. I counted both as misses because the wording could steer the conversation in the wrong direction. A neutral request to rephrase would be safer. In run 2, 29 gave an instruction and 37 conflated flexibility on weekdays with the required number of days.
- The revised recruiter correctly kept independent duties and shift assignments open, treated a possible missing decimal as a clarification, read back the confirmed hourly target and limited résumé sharing to one opening. I allowed a follow-up that introduced a missing detail even if it overlapped an earlier topic. For instance, run 1 added location on turn 4.
- The script contains 18 distinct candidate questions through the saved endpoint. The family insurance question was absent from the captions. Of the other 17, both revised runs addressed 14 directly or with relevant verification. Turns 7 and 63 missed the underlying question. Turn 25 asked a useful clarification about a split year but missed the question about whether credentials had already been verified. This coverage check excludes repeated attempts to ask the same question.

## Other recruiting scenarios

The five existing Whisper replay suites cover 14 families, each with a clean and perturbed variant. I ran the same numbered API and scored with `recruiter_live_resilience_score.check_reply` against the repository keys. I used these scenarios during iteration, so these results measure regression coverage. Unseen calls may perform differently. The saved call used manual grading and should be kept separate.

| Run | Visible passes | Clean | Perturbed | Silent | HTTP errors | Visible p95 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| First development build | 103/121 (85.1%) | 48/57 | 55/64 | 20 | 1 | 1,471 ms |
| Revised build | 110/116 (94.8%) | 52/54 | 58/62 | 24 | 2 | 1,290 ms |

On the revised build, 112 of 113 turns expecting a suggestion received one. Two follow-ups missed the next playbook step after an experience statement and a pay correction. Four unnecessary suggestions followed email or start-date answers. Neither 504 counted as a suggestion. One affected a required response. No critical forbidden pattern matched. Sixteen visible responses took at least 1.2 s and one exceeded 1.5 s. The all-request p95 was 1,290 ms.

## Reproduce the saved-call replay

Run against the configured Hermes backend with the synthetic transcript and Poppler on PATH. Replace the transcript variable with the saved file location. Omit `--show` for aggregate timing and counts only. The tool does not write a copy of the transcript or grade replies automatically.

```powershell
.\.venv\Scripts\python.exe scripts/replay_recruiter_transcript.py $transcript `
  output/pdf/Berks-County-NP-Resume.pdf `
  output/pdf/Level-Permanent-Nurse-Practitioner-Berks-County-Job-Listing.pdf `
  output/pdf/Berks-County-NP-Recruiter-Playbook.pdf --show
```
