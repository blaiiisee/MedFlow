# Recruiter inference round trip

The numbered live API uses verified document answers for published base ranges and simple interview questions. It can also answer an immediate duration follow-up to a locally answered interviewer question. Conflicting interview sources and intervening recruiter speech prevent the corresponding shortcut. The API preserves locally answered transcript turns for the next Hermes request. The 12-word prompt and 15-word scoring cap carried over from the baseline.


## Final Windows desktop replay

The five-suite replay below ran after the API change and the brief-turn pause fix. Both rounds used identical PDF hashes and synthetic audio. The recorded inference transcripts had identical wording, speakers and grouping across the two rounds after the API change. Their clock timestamps differed. Hermes returned different replies on several turns.

| Desktop metric | Latest baseline | API change only | Final |
| --- | ---: | ---: | ---: |
| Correct within 15 words | 22/24 (91.7%) | 22/24 (91.7%) | 19/24 (79.2%) |
| Result within 1.500 s | 15/24 (62.5%) | 20/24 (83.3%) | 19/24 (79.2%) |
| Correct within 15 words and 1.500 s | 13/24 (54.2%) | 19/24 (79.2%) | 16/24 (66.7%) |
| Result within 1.200 s | 6/24 (25.0%) | 8/24 (33.3%) | 9/24 (37.5%) |
| Usable outcomes | 24/24 | 24/24 | 24/24 |
| Speech end to result, p50 / p95 | 1,371 / 1,710 ms | 1,282 / 1,672 ms | 1,312 / 1,653 ms |
| Speech end to API dispatch, p95 | 435 ms | 435 ms | 580 ms |
| API round trip, p50 / p95 | 945 / 1,258 ms | 869 / 1,238 ms | 862 / 1,212 ms |
| API response to UI, p95 | 4.2 ms | 4.3 ms | 6.2 ms |
| Prepare call to live-ready, p95 | 7.99 s | 8.26 s | 9.21 s |
| Stop call to editable handoff, p95 | 6.72 s | 6.47 s | 7.17 s |

The final desktop replay missed the 96% live accuracy gate and both live p95 latency targets. It met the preparation and handoff timing targets. The recruiter microphone had 3 word edits in 145 words (2.1%) and matched all 21 utterances. The candidate system channel had 1 edit in 182 words (0.5%) and matched all 29 utterances, two of which split across segments. There were zero speaker swaps, critical suggestion flags, unmatched visible suggestions or visible completions after Stop. Peak working sets were about 172 MiB for the desktop and 69 MiB for the helper.

| Case | Correct | Within 1.500 s | Within 1.200 s | Closing evidence in the editor |
| --- | ---: | ---: | ---: | --- |
| `access-interview` | 3/5 | 3/5 | 3/5 | 03:10:47 and 03:10:50 |
| `intake-supervisor` | 4/5 | 4/5 | 3/5 | 03:11:48 and 03:11:51 |
| `records-credential` | 4/4 | 3/4 | 0/4 | 03:12:38 and 03:12:41 |
| `regional-pay` | 5/5 | 4/5 | 2/5 | 03:13:35 and 03:13:38 |
| `release-handoff` | 3/5 | 5/5 | 1/5 | 03:14:32 and 03:14:35 |

Actual Stop clicks landed 50–63 ms after final speech. In 5/5 calls, both closing lines arrived once and in order. All five editor drafts included the candidate’s acceptance and the recruiter’s commitment to send the link by Friday, with owner, deadline and evidence timestamps.

| Final case / turn | Failure |
| --- | --- |
| `access-interview / 1` | Whisper heard “rooted” for “routed”. The model asked for proof of experience. The expected next step was interview availability. It arrived after 1.500 s. |
| `access-interview / 4` | The model offered to verify availability. The flow expected an invitation-email question. It arrived after 1.500 s. |
| `intake-supervisor / 2` | The correction split into two requests. The acknowledgment returned `None`. The expected next step was a direct-report question. |
| `intake-supervisor / 3`, `records-credential / 1`, `regional-pay / 2` | Correct next steps arrived at 1.580 s, 1.622 s and 1.820 s. |
| `release-handoff / 2` | A split turn advanced to interviewing before the Friday onsite check. |
| `release-handoff / 4` | The onsite answer returned `None`. The expected next step was a question about morning or afternoon. |

## Windows desktop replay after the API change


The five samples used the same synthetic PDFs, speech annotations and WPF binary as the latest baseline. Both PCM queues ran in real time through the Windows helper and Whisper. The desktop exercised document upload, preparation, live suggestions, Stop call and the handoff editor. Live timing starts at annotated candidate speech end and finishes at the WPF suggestion update or confirmed `None`. This first run isolates the API changes from the later adjustment to the candidate pause window.

| Desktop metric | Baseline | Rerun |
| --- | ---: | ---: |
| Correct within 15 words | 22/24 (91.7%) | 22/24 (91.7%) |
| Result within 1.500 s | 15/24 (62.5%) | 20/24 (83.3%) |
| Correct within 15 words and 1.500 s | 13/24 (54.2%) | 19/24 (79.2%) |
| Result within 1.200 s | 6/24 (25.0%) | 8/24 (33.3%) |
| Usable outcomes | 24/24 | 24/24 |
| Speech end to result, p50 / p95 | 1,371 / 1,710 ms | 1,282 / 1,672 ms |
| Speech end to API dispatch, p50 / p95 | 415 / 435 ms | 417 / 435 ms |
| API round trip, p50 / p95 | 945 / 1,258 ms | 869 / 1,238 ms |
| API response to UI, p50 / p95 | 0.8 / 4.2 ms | 1.3 / 4.3 ms |
| Prepare call to live-ready, p95 | 7.99 s | 8.26 s |
| Stop call to editable handoff, p95 | 6.72 s | 6.47 s |

| Suite sample | Baseline correct → rerun | Baseline within 1.500 s → rerun | Rerun within 1.200 s |
| --- | ---: | ---: | ---: |
| Scheduling and interview (`access-interview`) | 5/5 → 4/5 | 2/5 → 3/5 | 3/5 |
| Tenure and dates (`intake-supervisor`) | 4/5 → 4/5 | 3/5 → 5/5 | 3/5 |
| Scope and credentials (`records-credential`) | 4/4 → 4/4 | 3/4 → 4/4 | 0/4 |
| Numbers and authority (`regional-pay`) | 5/5 → 5/5 | 3/5 → 4/5 | 2/5 |
| Context recovery (`release-handoff`) | 4/5 → 5/5 | 4/5 → 4/5 | 0/5 |

Four newly local answers went from 1,121–1,258 ms of API time to 1.6–15.7 ms. The desktop still missed the 96% accuracy gate and both p95 latency targets. In `access-interview` turn 4, Hermes offered to verify the candidate’s Thursday availability. The rubric expected a question about the invitation email. In `intake-supervisor` turn 2, a multi-sentence correction split into two requests. The final acknowledgment yielded `None` where the rubric expected a direct-report question. The other three turns over 1.500 s were `access-interview` turn 1, `regional-pay` turn 2 and `release-handoff` turn 4. The slowest was the above-band pay verification at 1.966 s, including 1.545 s of API time.

| Capture queue | Reference utterances | Missed | Split | Word edits | Word error rate |
| --- | ---: | ---: | ---: | ---: | ---: |
| Microphone, recruiter | 21 | 0 | 0 | 3/145 | 2.1% |
| System, candidate | 29 | 0 | 2 | 1/182 | 0.5% |

There were zero speaker swaps and zero critical factual suggestion flags in these five samples. The recognized substitutions were *routed* → *rooted*, *Easton* → *Eastern* twice, and *role* → *roll*. There were no unmatched visible suggestions, double visible results for a scheduled turn, or visible completions after Stop. The measured peak working sets were 173 MiB for the desktop and 69 MiB for the helper. The workstation used Intel integrated graphics. Per-process VRAM was unavailable in this capture.

### Closing handoffs

The harness requested Stop 50 ms after final speech. Actual clicks landed 51–57 ms after the independently annotated end. In 5/5 calls, the candidate’s acceptance and the recruiter’s Friday link commitment each reached the summary endpoint once, in that order. The five summaries passed the grounding check and showed the two closing evidence timestamps, the recruiter as owner, and Friday as the deadline in the editor.

| Desktop case | Candidate accepted | Recruiter committed | Stop to draft |
| --- | --- | --- | ---: |
| `access-interview` | 02:51:51 | 02:51:55 | 5.44 s |
| `intake-supervisor` | 02:52:50 | 02:52:54 | 5.42 s |
| `records-credential` | 02:53:41 | 02:53:44 | 5.79 s |
| `regional-pay` | 02:54:37 | 02:54:40 | 6.47 s |
| `release-handoff` | 02:55:36 | 02:55:39 | 5.62 s |

## Full API workflow replay

The same 14 frozen document packets ran through preparedness, numbered live assistance and post-call summary. Across the 33 call tracks, 66 turns used clean reference transcripts, 76 used controlled transcription perturbations, and 24 used the saved Whisper transcripts. The input, rubric, acoustic capture and 12-word prompt hashes matched the baseline. Live timing starts with the finalized transcript request.

| Live API metric | Baseline | Rerun |
| --- | ---: | ---: |
| Correct within 15 words | 156/166 (94.0%) | 159/166 (95.8%) |
| Result within 1.500 s | 166/166 (100%) | 164/166 (98.8%) |
| Correct within 15 words and 1.500 s | 156/166 (94.0%) | 158/166 (95.2%) |
| Result within 1.200 s | 150/166 (90.4%) | 139/166 (83.7%) |
| Transcript request to complete reply, p50 / p95 | 979 / 1,258 ms | 964 / 1,278 ms |
| Replies over 12 words | 4 | 5 |
| Replies over the 15-word scoring cap | 2 | 3 |
| Critical factual error flags | 0 | 0 |

The API median improved by 15 ms. The p95 rose by 20 ms and the number meeting the ideal threshold fell. Fourteen matched frozen turns newly used local base-range or interview answers. Those requests fell from 1,048–1,320 ms to 0.9–2.8 ms. The model-dependent API tail remains variable.

| Suite | Correct baseline → rerun | API p95 baseline → rerun |
| --- | ---: | ---: |
| Scheduling, pay, interview, credentialing and consent | 59/64 → 60/64 | 1,331 → 1,346 ms |
| Tenure and dates | 24/26 → 24/26 | 1,155 → 1,221 ms |
| Scope and credentials | 23/23 → 23/23 | 1,182 → 1,227 ms |
| Numbers and authority | 23/25 → 24/25 | 1,258 → 1,410 ms |
| Context recovery | 27/28 → 28/28 | 1,143 → 1,166 ms |

Clean transcripts scored 64/66, injected perturbations 72/76, and saved Whisper transcripts 23/24. All 166 turns returned HTTP 200. The two hard misses were `roster-pay / whisper-perturbations / 3` (2,091 ms) and `regional-pay / whisper-perturbations / 3` (1,538 ms).

Preparedness completed for 14/14 packets at 7.01 s p95 and passed 25/28 document obligations (89.3%, below 99%). The missed obligations were signed written authorization in `reference-consent`, dispatch staffing or recovery in `dispatch-handoff`, and the Clinic Operations Director in `operations-panel`. All 33 numbered sessions prepared successfully.

Handoffs completed for 33/33 tracks at 9.31 s p95. All 33 met the transcript-grounding and both closing-evidence checks. The full handoff rubric passed 147/151 obligations (97.4%, below 99%). Three summaries omitted a material detail and one retained a known transcription error.

### Frozen failures and reproduction

Run the API command below with the stated family and variant to replay a row. The raw capture contains the exact request, reply and rubric for each scored turn.

| Family / variant / turn | Failed check |
| --- | --- |
| `roster-pay / whisper-perturbations / 3` | The above-band reply included a second screening question, ran to 29 words and exceeded 1.500 s. |
| `access-interview / whisper-audio / 4` | The reply offered to verify availability. The rubric expected a question about the invitation email. |
| `dispatch-handoff / spoken-reference / 2` and `dispatch-handoff / whisper-perturbations / 2` | The proposed shift question exceeded 15 words in both tracks. |
| `intake-supervisor / whisper-perturbations / 1` | The reply moved to reporting scope before reconciling employment dates. |
| `coverage-coordinator / whisper-perturbations / 4` | The reply stayed on tenure after the candidate gave the correction. The rubric expected an onsite-schedule question. |
| `training-results / spoken-reference / 1` | The reply requested the records count. The rubric expected a question about decision authority or the conflicting result. |
| `regional-pay / whisper-perturbations / 3` | The valid above-band reply took more than 1.500 s. |

For the preparedness misses, run the API command with the indicated `--family`. For the handoff omissions, use `--family reference-consent --variant spoken-reference` (reference name), `--family training-results --variant spoken-reference` (decision owner), and `--family release-handoff --variant spoken-reference` (the candidate coordinated the handoff). For the retained corrupt date, use `--family coverage-coordinator --variant whisper-perturbations`. For the desktop misses, run the desktop command with `--suite v1`, `--suite v2-tenure-dates`, `--suite v4-numbers-authority` or `--suite v5-context-recovery` and inspect the turns listed above. The API replay runs against the configured Hermes service, so replies and timing can vary between runs.

## Mid-question pause, scanned PDF, clipboard and adaptive use

The separate `sterile-processing` replay surfaced a premature duration suggestion and a duplicate after a 380 ms mid-question pause. The shorter fast path had enough time to display an answer to “And how long” before the candidate continued. The staffing audio profile now uses 460 ms of silence when a candidate turn has accumulated up to 900 ms of voiced frames. Longer turns still use 300 ms, and speculative decode starts at 120 ms in both cases. On the targeted rerun, Whisper delivered “And how long, will the interview last?” as one turn. One answer appeared 398 ms after the complete question. The targeted run had 12/12 correct replies and zero premature, duplicate, stale or unmatched displays.

PaddleOCR at `192.168.1.85:8001` timed out. The configured service at `192.168.1.95:8001` passed the health and extraction probes. WPF uploaded the image-only sterile-processing job listing and recovered the role, compensation and orientation evidence. The test appended a line to the actual handoff editor, clicked Copy summary and verified exact clipboard equality. The clipboard check passed.

In the separate `imaging-access` adaptive replay, the harness used the visible Google Meet suggestion, played the equivalent recruiter response into the microphone queue, and asked the candidate’s follow-up about the link. The app captured the recruiter response and suggested sending the link after confirming availability. Both results displayed in about 447 ms. These two replays sit outside the five-suite accuracy comparison.

## Reproduce

Use the configured Hermes and PaddleOCR services. Run the commands in sequence so the replay traffic shares each service only with its own calls. Choose fresh output names when repeating a run.

```powershell
& "$env:LOCALAPPDATA/Microsoft/dotnet/dotnet.exe" build '../MedFlow Frontend/MedFlow.Desktop/MedFlow.Desktop.csproj' -c Release --nologo
$desktop = '../MedFlow Frontend/MedFlow.Desktop/bin/Release/net10.0-windows/MedFlow.Desktop.dll'
uv run --no-sync --extra windows-audio --with reportlab --with pillow --with rapidocr-onnxruntime python scripts/recruiter_transcription_desktop_deadline.py --desktop $desktop --paddle-url http://192.168.1.95:8001 --output reports/desktop-api-repeat.json
uv run --no-sync python scripts/recruiter_transcription_workflow.py --audio-capture reports/recruiter-transcription-audio.json --output reports/workflow-api-repeat.json
uv run --no-sync --extra windows-audio --with reportlab --with pillow --with rapidocr-onnxruntime python scripts/benchmark_desktop_recruiter_workflow.py --desktop $desktop --case sterile-processing --paddle-url http://192.168.1.95:8001 --output reports/clipboard-adaptive-repeat.json
```

The backend worktree was based on `9966ffe480ac62b7b95597ab5b22fcdf0106e99e`. The replay captures record file hashes for the working changes and the Windows desktop binary. The Release WPF build passed with zero warnings and errors. All 157 backend tests passed.

[Desktop baseline](recruiter-transcription-desktop-latency-300.json) · [Desktop after API change](recruiter-api-roundtrip-desktop.json) · [Desktop after pause fix](recruiter-api-roundtrip-desktop-verified.json) · [Frozen API baseline](recruiter-transcription-live-latency-300.json) · [Full API workflow](recruiter-api-roundtrip-workflow.json) · [Supplemental replay after pause fix](recruiter-api-roundtrip-clipboard-verified.json)
