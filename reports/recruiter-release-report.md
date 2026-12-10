# MedFlow recruiter workflow release report

All three measured gates passed on V4, a fresh four-family synthetic replay. Pre-call reached 37/37 source checks at 2.039 seconds p95. Live reference audio reached 42/42 scheduled turns at 1.152 seconds p95. Post-call reached 29/29 source checks at 8.064 seconds p95. Production validation still requires timed Meet capture and recruiter display, representative voices and call conditions, and more independent source packets.

## V4 blind validation

Four fresh recruiting families were replayed three times. Round one restarted the local API for each case. The two warm rounds reused a local API process. Hermes provider cache and process state were unobserved. No request timed out, dropped or returned an HTTP error within these document and transcript captures.

| Stage and scope | Attempts | p50 | p95 | Cold p50 / p95 | Warm p50 / p95 | Primary / repeated accuracy | Gate |
| --- | ---: | ---: | ---: | ---: | ---: | --- | --- |
| Pre-call, extraction through result | 12 | 1.841 s | 2.039 s | 1.921 / 2.039 s (4) | 1.812 / 1.982 s (8) | 37/37 and 111/111 | Measured pass |
| Live, transcript HTTP | 126 | 0.672 s | 0.874 s | 0.686 / 0.851 s (42) | 0.660 / 0.874 s (84) | 42/42 and 126/126 | API only |
| Live, speech end to display-ready in reference caller | 84 | 1.011 s | 1.152 s | 1.015 / 1.152 s (42) | 1.011 / 1.147 s (42) | 42/42 and 84/84 | Measured pass |
| Post-call, trigger through usable summary | 12 | 4.263 s | 8.064 s | 4.248 / 8.064 s (4) | 4.282 / 4.893 s (8) | 29/29 and 87/87 | Measured pass |

Pre-call extraction took 0.087 / 0.146 s (p50 / p95). Evaluation HTTP took 1.736 / 1.941 s, context initialization took 0.782 / 0.839 s, and processing start to live-ready took 2.648 / 2.823 s. The results kept employer scope unavailable when the opening listing page was scanned, disclosed missing recruiting workflow and pay, and preserved the agreed weekly schedule while flagging conflicting orientation durations. The handoff summaries captured corrected pay, kept tentative slots qualified, and gave committed actions their source timestamps and recruiter ownership. Four related workflows and repeated synthetic calls are insufficient to substantiate the accuracy targets across authentic recruiting packets.

[V4 raw responses](recruiter-release-v4-raw.json), [scored checks](recruiter-release-v4-scored.json), [sealed fixture hashes](../tests/fixtures/recruiter-release-holdout/v4/sealed-inputs.json).

The fresh [pre-call-only V2 manifest](../tests/fixtures/inputs/recruiter-precall-holdout/v2/packets.json) defines 12 packets across four other recruiting families. It provides four controls and eight variants for isolated source or extraction checks. Its PDF layout, hashes, and extraction behavior were verified without sending any packet to the endpoint. The [evaluator seal](../tests/fixtures/recruiter-precall-holdout/v2/sealed-inputs.json) covers the public manifest and answer key.

### Reference audio

The continuing caller consumed full, real-time PCM and scheduled VAD commits on the same Hermes session. It canceled pending speculation at speech resumption where possible, recorded every committed segment and suppressed suggestions from expired segments. It completed 84 of 84 scheduled candidate turns with 98 segment requests, including 12 turns with multiple segments. No turn timed out, dropped, lost session continuity or displayed a premature suggestion. The cold phase is the first replay in a fresh per-scenario API process with the ASR model loaded as setup. The warm phase repeats that scenario in the same process with a new prepared session.

| Time within finalized turn | p50 | p95 |
| --- | ---: | ---: |
| End of speech to trigger | 290.6 ms | 311.0 ms |
| Transcription finalization after trigger | 0.0 ms | 54.0 ms |
| Final segment HTTP | 710.5 ms | 870.7 ms |
| Dispatch, response parse and display-ready delivery outside HTTP | 0.2 ms | 0.4 ms |
| VAD trigger to display-ready | 720.2 ms | 902.7 ms |

Four turns exceeded 1.200 seconds. The longest was the first Vision Access interview question at 2.094 seconds, with 1.043 seconds in ASR finalization. Its repeat took 1.039 seconds. The other three were three correct pay readbacks or acknowledgments with HTTP durations of 0.946 to 0.972 seconds. The rank-based p95 passed by 48 ms. The replay used clean English synthetic speech and a reference display-ready boundary after response parsing. It supplies no measured delay for production capture and UI and limited evidence for calls with noise, different speakers or overlap.

| V4 evidence condition | Pre-call checks | Live turn checks | Live audio attempts | Live audio p50 / p95 | Post-call checks |
| --- | ---: | ---: | ---: | ---: | ---: |
| Partially scanned job listing | 10/10 | 10/10 | 20 | 1.028 / 1.127 s | 7/7 |
| Missing playbook | 9/9 | 10/10 | 20 | 0.950 / 1.134 s | 7/7 |
| Omitted pay | 9/9 | 11/11 | 22 | 1.001 / 1.147 s | 7/7 |
| Conflicting onboarding schedule | 9/9 | 11/11 | 22 | 1.025 / 1.230 s | 8/8 |

V3 tuning exposed a split correction decoded as `$970` by beam size 1. Beam size 3 recovered `$90,750` on the same audio. A 12-second decode window reduced time on the affected short clips and the regular decoder handles longer samples. A narrow interview-duration punctuation repair helped the caller recognize related follow-ups. The 220 ms configuration and prompt update passed all seven distinct targeted tuning turns at 1.165 seconds p95 over 14 attempts. This motivated the V4 blind run.

The live prompt keeps the single short recruiter sentence, record-only `None`, source grounding and no tools. It joins a related duration question with the preceding interview question and reads back a salary only after a revision or explicit confirmation request. Its initialization uses the documented verification owner when available. The pre-call extractor preserves physical page labels and evidence gaps, and the post-call handoff distinguishes commitments from tentative statements and superseded values.

[Timed audio scored](recruiter-release-v4-audio-scored.json), [Coding Operations raw](recruiter-release-live-audio-v4-coding-operations.json), [Materials Coordination raw](recruiter-release-live-audio-v4-materials-coordination.json), [Release Records raw](recruiter-release-live-audio-v4-release-records.json), [Vision Access raw](recruiter-release-live-audio-v4-vision-access.json), [V3 targeted tuning](recruiter-release-short-probe-scored.json), [ASR window probe](recruiter-release-variable-whisper-probe.json).

### Original workflow regression on the V4 code

One fresh local-process replay of each original case completed with no dropped requests or timeouts. The two gates covering live and post-call accuracy still fail on these denser scenarios.

| Stage | Attempts | p50 | p95 | Accuracy | Gate |
| --- | ---: | ---: | ---: | ---: | --- |
| Pre-call, extraction through result | 3 | 2.265 s | 23.381 s | 54/54 | Measured pass |
| Live, transcript HTTP | 114 | 0.904 s | 1.093 s | 95/114 (83.33%) | Fail on accuracy |
| Post-call, trigger through usable summary | 3 | 12.529 s | 16.904 s | 45/46 (97.83%) | Fail on accuracy |

Of 19 live misses, 12 met the factual check and exceeded 12 words, four failed the source check within the word limit, and three failed both. Source misses included missing pay cadence, written approval, and relocation conditions. One critical reply misstated the role of a direct report as Analytics Lead instead of Analytics Manager. The post-call miss kept the Cebu work-sample deadline open even though the recruiter had supplied it later in the transcript. These results limit any release claim beyond the four measured blind families.

[Original workflow raw](recruiter-release-v4-existing-regression-raw.json), [source judgments](recruiter-release-v4-existing-regression-judgments.json), [scores](recruiter-release-v4-existing-regression-scored.json).

## Baseline and tuning evidence

| Stage and scope | Cases | Replay attempts | p50 | p95 | Primary accuracy | Gate |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Pre-call baseline, blind document replay | 12 | 24 | 2.356 s | 7.881 s | 60/124 (48.39%) | Fail |
| Pre-call rerun of the same packets | 12 | 24 | 2.371 s | 2.715 s | 123/124 (99.19%) | Measured pass on regression cases |
| Live baseline, transcript HTTP | 3 | 228 turns | 0.935 s | 1.186 s | 71/114 (62.28%) | Fail |
| Live baseline, timed reference audio | 1 | 20 turns | 5.768 s | No finite completion | 3/10 (30.00%) | Fail |
| Post-call baseline, existing scenarios | 3 | 6 | 12.513 s | 15.337 s | 46/46 (100%) | Measured pass on regression cases |
| Existing live scenarios after first prompt update | 3 | 228 turns | 0.910 s | 1.144 s | 91/114 (79.82%) | Fail |
| Existing live audio after VAD and ASR tuning | 1 | 20 turns | 1.231 s | 1.408 s | 10/10 (100%) | Fail |
| Existing post-call scenarios after first update | 3 | 6 | 10.007 s | 11.018 s | 46/46 (100%) | Measured pass on regression cases |

The [frozen protocol](recruiter-release-protocol.md) defines the gates and grading. Primary accuracy counts each independently labeled obligation or scheduled turn once. The repeated executions characterize latency. The pre-call baseline uses the 12-packet manifest. The existing three recruiter scenarios supply the transcript baseline for live and post-call.

### Pre-call

The baseline exposed employer scope, qualification, and consent omissions across the three packet families. The two-column résumé remained usable. An image-only résumé produced no native text, and a mixed PDF's readable physical page 2 was relabeled as page 1. A listing and playbook with equal authority disagreed about onsite onboarding. The baseline advised the recruiter using the listing's count.

The first correction extracts text with physical page markers, retains résumé details and process terms, discloses missing or unreadable material, and compares source revisions and conflicting onboarding counts. It keeps the rating review separate from quoted evidence. One replayed note added an unsupported requirement to work consecutive shifts. A subsequent prompt revision directs the model to leave exact timing and figures to the source summary.

| Pre-call measurement | Baseline p50 / p95 | First regression p50 / p95 |
| --- | ---: | ---: |
| Extraction | 0.210 / 0.442 s | 0.230 / 0.326 s |
| Evaluation HTTP | 2.084 / 7.767 s | 2.120 / 2.484 s |
| Local cold processing to result | 2.311 / 8.020 s | 2.412 / 2.807 s |
| Local warm processing to result | 2.387 / 7.118 s | 2.290 / 2.568 s |
| Initialization | 0.984 / 1.249 s | 0.963 / 1.111 s |
| Processing to live-ready | 3.460 / 9.005 s | 3.339 / 3.691 s |

One warm initialization was never attempted because the Windows capture writer stopped on a file sharing violation. The last evaluation response was recovered from its staging file before the evaluator key was opened. All 24 evaluation results and 23 initialization attempts are present. The missing initialization stays in the timing denominator. The scorer reports successful-only timings separately.

The baseline and regression score files include per-packet results, extraction track, assumptions about unavailable evidence, cold and warm timings, and the four baseline critical flags. Distinct cases came from three related families, so the rerun gives limited evidence about unseen recruiting documents.

- [Baseline raw](recruiter-release-pre-baseline-raw.json), [source judgments](recruiter-release-pre-baseline-judgments.json), [scores](recruiter-release-pre-baseline-scored.json).
- [Regression raw](recruiter-release-pre-regression-raw.json), [source judgments](recruiter-release-pre-regression-judgments.json), [scores](recruiter-release-pre-regression-scored.json).

### Live call

The baseline transcript p95 was 1.178 s in the local cold phase and 1.207 s in the warm phase. It omitted audio and VAD by design. Actual API turns used the prepared session, `reasoning_effort: none`, and only the new timestamped lines. The 12-word scoring limit accounts for most baseline misses. The first prompt iteration removes filler and sets the explicit length target while retaining the standard recruiter transcript and session flow.

The reference audio replay clocked synthesized speech at real time through WebRTC VAD and faster-whisper small on CPU, then measured the real HTTP request and parsed reply. It recorded eight early triggers that dropped the expected turns. The 12 completed turns had a p50 of 2.840 s and a p95 of 7.228 s. Their speech-end-to-trigger p95 was 0.343 s, their ASR finalization p95 was 4.782 s, and their API p95 was 5.543 s. Stage percentiles are calculated independently. No production Meet capture or recruiter display path is present in this worktree. The workstation exposes Intel integrated graphics and no NVIDIA CUDA device.

An [offline VAD threshold sweep](recruiter-release-vad-calibration.json) found 360 ms was the shortest tested silence interval that avoided early triggers on all ten tuning clips. The timed tuning replay used that interval, the CPU-only English Tiny checkpoint, and local pre-decoding at 80 ms of silence. It discarded pre-decoding results when speech resumed and submitted only accepted, finalized turns to Hermes. It completed all 20 turns. The measured speech-end-to-trigger p95 was 0.463 s, post-trigger transcription finalization p95 was 0.021 s, and HTTP p95 was 0.957 s. The paired VAD-plus-HTTP p95 was 1.387 s even with the transcription and delivery time removed.

- [Transcript raw](recruiter-release-workflow-baseline-raw.json), [scores](recruiter-release-workflow-baseline-scored.json).
- [Reference audio raw](recruiter-release-live-audio-baseline-raw.json), [scores](recruiter-release-live-audio-baseline-scored.json).
- [Workflow tuning raw](recruiter-release-workflow-regression-raw.json), [scores](recruiter-release-workflow-regression-scored.json).
- [Timed audio tuning raw](recruiter-release-live-audio-regression-raw.json), [scores](recruiter-release-live-audio-regression-scored.json).

### Post-call

The existing scenarios passed 92 of 92 repeated source checks. The cold p95 was 12.989 s and the warm p95 was 15.337 s. Additional [tuning probes](recruiter-release-post-tuning-probes-baseline.json) found an explicit acceptance missing from the actions and a tentative response incorrectly removing a candidate's open question. The correction keeps tentative replies open and cites both sides of an accepted document request with its speaker and deadline. Superseded commitments remain excluded.

## First fresh validation

Six distinct roles contributed 18 workflow runs. The documents include an image-only résumé, a partially scanned listing, missing pay, a missing playbook, and conflicting onboarding terms. [Raw results](recruiter-release-fresh-blind-raw.json), [source adjudication](recruiter-release-fresh-blind-judgments.json), [scores](recruiter-release-fresh-blind-scored.json), [sealed inputs](../tests/fixtures/recruiter-release-holdout/v1/sealed-inputs.json).

| Stage | Scheduled | p50 | p95 | Primary accuracy | Repeated accuracy | Measured gate |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Pre-call | 18 | 2.008 s | 3.834 s | 54/54 (100%) | 162/162 | Pass |
| Live transcript HTTP | 186 | 0.653 s | 0.904 s | 55/62 (88.71%) | 170/186 | Fail |
| Live reference audio, three roles | 64 | 1.162 s | 1.438 s | 28/32 (87.50%) | See audio scores | Fail |
| Post-call | 18 | 4.175 s | 5.695 s | 41/42 (97.62%) | 122/126 | Fail |

| Stage | Cold p50 / p95 | Warm p50 / p95 |
| --- | ---: | ---: |
| Pre-call processing to result | 2.365 / 3.834 s | 1.893 / 2.112 s |
| Live transcript HTTP | 0.657 / 0.878 s | 0.653 / 0.904 s |
| Post-call | 4.169 / 4.708 s | 4.187 / 5.695 s |

Fresh pre-call extraction was 0.259 s p50 and 0.507 s p95. Evaluation HTTP was 1.699 s p50 and 3.526 s p95. Initialization was 0.803 s p50 and 1.002 s p95. Processing through live-ready was 2.858 s p50 and 4.620 s p95.

Human source review accepted equivalent abbreviated currency amounts and failed non-sentence suggestions, unsupported verifier assignments, and claims that presented one disputed onboarding count as official. The live transcript replay had five critical claims about disputed onboarding across three executions. In the post-call handoff, the question about completing orientation remotely went missing when another question asked about the onsite shift count. Both questions were still unanswered. One repeated handoff omitted the satellite-site question as well.

In the timed audio sample, two turns dropped because the VAD fired during the spoken interview question. The paired VAD-plus-HTTP p95 among completed turns was 1.409 s. This still exceeded the complete latency budget. The evaluation also found an unsupported pay verifier and a disputed onsite count in the audio replies. [Audio scores](recruiter-release-live-audio-blind-scored.json), [source adjudication](recruiter-release-live-audio-blind-judgments.json).

The follow-up changes replace each disputed count in the live-session references with an explicit verification requirement. The raw values and their sources remain in the pre-call evaluation. The recruiter prompt directs Hermes to name a verifier only when that exact topic is assigned and gives a short sentence form for interview details. The handoff keeps a candidate question open when the recruiter offers to check, even if a later question covers a different part of the same topic. The first fresh families are now regression coverage. The follow-up uses three new [sealed case families](../tests/fixtures/recruiter-release-holdout/v2/sealed-inputs.json).

The 54 pre-call checks came from only six families. With zero misses, establishing a one-sided 95% binomial lower bound of 99% would require 299 independent checks. The candidate, listing and playbook obligations within each synthetic family are correlated. The observed pre-call pass therefore establishes the result for this suite only. The same limitation applies to a perfect post-call score on a small synthetic sample.

## Follow-up blind validation

The follow-up families contributed nine workflow runs, including a new equally authorized schedule conflict and separate unresolved questions about its site and duration. Its post-call handoffs kept both questions. The live responses avoided stating either disputed count but often omitted the named verifier. One cold interview suggestion exceeded 12 words. No unsupported offer or confirmed onsite count was found in this transcript replay. [Raw results](recruiter-release-followup-blind-raw.json), [source adjudication](recruiter-release-followup-blind-judgments.json), [scores](recruiter-release-followup-blind-scored.json).

| Stage | Scheduled | p50 | p95 | Primary accuracy | Repeated accuracy | Measured gate |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Pre-call | 9 | 2.014 s | 2.448 s | 27/27 (100%) | 81/81 | Pass on this sample |
| Live transcript HTTP | 96 | 0.691 s | 0.905 s | 30/32 (93.75%) | 92/96 | Fail |
| Live reference audio | 64 | 1.395 s | 1.740 s | 31/32 (96.88%) | 60/64 | Fail |
| Post-call | 9 | 4.191 s | 5.171 s | 22/22 (100%) | 66/66 | Pass on this sample |

| Stage | Cold p50 / p95 | Warm p50 / p95 |
| --- | ---: | ---: |
| Pre-call processing to result | 2.040 / 2.448 s | 1.993 / 2.164 s |
| Live transcript HTTP | 0.711 / 0.913 s | 0.680 / 0.883 s |
| Live reference audio | 1.407 / 1.740 s | 1.378 / 1.790 s |
| Post-call | 4.185 / 4.227 s | 4.293 / 5.171 s |

Follow-up pre-call extraction was 0.258 s p50 and 0.401 s p95. Evaluation HTTP was 1.685 s p50 and 2.047 s p95. Initialization was 0.837 s p50 and 0.853 s p95, giving 2.858 s p50 and 3.301 s p95 from document processing to live-ready. The cold estimates include three runs per pre/post stage. A production accuracy claim at 99% needs a larger and more varied independent corpus.

The final audio replay used a 380 ms silence interval after the first fresh clips revealed a reproducible false trigger at 360 ms. It carried all 64 scheduled turns through the real inference endpoint. No turn dropped or timed out. Fifteen of the 64 were under 1.200 s. Speech-end-to-trigger p95 was 0.485 s. The post-trigger ASR finalization p95 was 0.584 s, API p95 was 0.882 s, and VAD-trigger-to-display-ready p95 was 1.295 s. After removing ASR and delivery on each turn, the paired VAD-plus-HTTP p95 was still 1.319 s. That leaves a 119 ms gap even before paying for ASR and delivery, and a 540 ms gap on the measured end-to-end result. An immediate local upstream returned 100/100 replies with a 2.389 ms local round-trip p95. This isolates the small localhost endpoint overhead from the much larger real upstream path. [Local diagnostic](recruiter-release-local-latency-probe.json).

The final audio misses were two confirmation offers that omitted the documented onboarding verifier, one 13-word interview answer, and a repeated salary readback that offered to check despite the corrected amount appearing in the preceding recorded turn. The first execution passed 31/32. The two executions together passed 60/64. These results represent three new case families with shared dialogue structure. [Audio scores](recruiter-release-live-audio-followup-scored.json), [cardiac raw](recruiter-release-live-audio-followup-cardiac-diagnostics.json), [pharmacy raw](recruiter-release-live-audio-followup-pharmacy-revenue-integrity.json), [rehabilitation raw](recruiter-release-live-audio-followup-rehabilitation-intake.json).

The measured live blocker is the current endpointing and real-Hermes round trip, with additional ASR variability. Lowering the silence interval alone already caused turn loss in the earlier audio replay. Establishing the full gate requires enough budget for those stages on the target caller, and stable retention of record-only turns. The synthetic pre-call and post-call scores support continued testing with a larger corpus of independently labeled recruiting cases.

## Live latency follow-up

The v2 families became tuning cases when they were used to compare endpointing, ASR, and prompt variants. Their earlier blind results above retain their historical scope. Four separately authored [v3 case families](../tests/fixtures/recruiter-release-holdout/v3/sealed-inputs.json) are held out for the next validation.

| Reference audio on the same 32 v2 turns | Attempts | p50 | p95 | Primary accuracy | Repeated accuracy | Drops |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 20 ms frames, 380 ms silence, ASR starts at 80 ms, 4 threads | 64 | 1.395 s | 1.740 s | 31/32 | 60/64 | 0 |
| 10 ms frames, 300 ms silence, ASR starts at 20 ms, 8 threads | 64 | 1.099 s | 1.227 s | 31/32 | 62/64 | 0 |

The second timed replay cut p95 by 513 ms. Speech-end-to-trigger p95 was 391 ms, HTTP p95 was 901 ms, and post-trigger ASR finalization p95 was below 1 ms. The paired VAD-plus-HTTP p95 was 1.227 s, 27 ms over budget. Those measurements use the real MedFlow inference endpoint and prepared Hermes session IDs. [Timed tuning scores](recruiter-release-live-audio-frontier-scored.json), [equivalent wording adjudication](recruiter-release-live-audio-frontier-judgments.json).

An offline detector sweep paired earlier per-turn Hermes times with endpoint offsets. At zero premature or missing endpoints in 32 tuning turns, WebRTC's best tested pairing was 1.223 s before ASR or delivery, compared with Silero's 1.251 s. Lowering the tested WebRTC silence duration to reach a 1.156 s pairing lost one distinct turn. An ASR comparison on identical clips lowered standalone p95 from 328 ms at four threads to 243 ms at eight. The 16 transcriptions per setting matched the four-thread outputs exactly. These comparisons informed the reference caller settings. [WebRTC and ASR sweep](recruiter-release-audio-frontier.json), [detector comparison](recruiter-release-audio-detector-comparison.json), [WebRTC VAD source](https://webrtc.googlesource.com/src/+/d3cf0476b4c7923b6c0b8d25ce85769f6686b794/webrtc/common_audio/vad/vad_core.c).

The direct Hermes transport probe used two separately prepared sessions and 11 matched prompts per mode. Buffered completion took 648 ms p50 and 795 ms p95. Streaming completion took 607 ms p50 and 1,003 ms p95. All 22 turns completed with the expected session ID. This small diagnostic favored keeping buffered requests for the live p95 budget. [Transport probe](recruiter-release-hermes-stream-probe.json), [Hermes integration guide](https://github.com/NousResearch/hermes-agent/blob/main/website/docs/developer-guide/programmatic-integration.md).

The updated recruiter prompt reinforces exact readback after record-only turns, asks for the named verifier on disputed onboarding, and limits interview answers to the facts asked for. V3 is the first new validation of those prompt changes and the faster caller together.

## V3 blind validation

Four new document families covered a disputed schedule, missing pay, a missing playbook, and a partially scanned listing. The transcript workflow ran three times per family. [Raw workflow capture](recruiter-release-v3-raw.json), [judgments](recruiter-release-v3-judgments.json), [scores and failure-type breakdowns](recruiter-release-v3-scored.json).

| Stage | Attempts | p50 | p95 | Primary accuracy | Repeated accuracy | Gate on this sample |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Pre-call | 12 | 1.945 s | 2.267 s | 37/37 | 111/111 | Pass |
| Live transcript HTTP | 126 | 0.702 s | 0.900 s | 41/42 | 121/126 | Audio timing required |
| Live reference audio | 84 | 1.073 s | No finite completion | 36/42 | 72/84 | Fail |
| Post-call | 12 | 4.283 s | 4.991 s | 29/29 | 87/87 | Pass |

| Stage | Cold p50 / p95 | Warm p50 / p95 |
| --- | ---: | ---: |
| Pre-call processing to result | 2.068 / 2.267 s | 1.939 / 2.107 s |
| Live transcript HTTP | 0.684 / 0.854 s | 0.704 / 0.921 s |
| Live reference audio | 1.066 / no finite completion | 1.101 / no finite completion |
| Post-call | 4.122 / 4.377 s | 4.337 / 4.991 s |

Pre-call extraction took 0.233 s p50 and 0.432 s p95. The evaluation endpoint took 1.673 s p50 and 2.031 s p95. Initialization took 0.782 s p50 and 0.871 s p95. The total to live-ready was 2.746 s p50 and 3.147 s p95. There were no failed or timed-out requests in the transcript workflow. The conflicting-schedule case omitted the named verifier in all three replays. The omitted-pay case also named a route-change owner for a start-date question in two warm runs. The replies left the start date and disputed schedule unset.

The timed audio gate counts dropped turns as failures with no finite completion. Six dropped turns put the 80th-ranked turn past the 78 completed responses. The successful-only p50/p95 was 1.064/1.263 s, with cold p95 at 1.368 s and warm at 1.263 s. Seventy of 84 scheduled turns completed under 1.200 s. There were no timeouts or HTTP errors. On completed turns, speech-end-to-trigger p95 was 0.391 s, API p95 was 0.918 s, VAD-trigger-to-display-ready p95 was 0.918 s, and residual transcription finalization p95 was below 1 ms. [Audio scores](recruiter-release-live-audio-v3-scored.json), [audio judgments](recruiter-release-live-audio-v3-judgments.json).

| Audio case | First-run accuracy | Repeated accuracy | Observed misses |
| --- | ---: | ---: | --- |
| Capacity planning, disputed schedule | 8/11 | 16/22 | Early cut dropped the salary correction. The next answer repeated the old target. The onboarding answer omitted the verifier. |
| Equipment distribution, omitted pay | 9/11 | 18/22 | Early cut dropped the interview question. A separate answer named a route-change owner for start-date approval. |
| Language access, missing playbook | 10/10 | 20/20 | All frozen checks passed. |
| Referral records, partially scanned listing | 9/10 | 18/20 | Early cut dropped the interview question. |

The stale compensation readback occurred twice and is counted as a critical grounding error. The actual transcript-only run completed the same readbacks using the correction. The short VAD setting therefore exposed a context loss between speech and Hermes, even though the HTTP session ID remained stable.

The V3 acoustic sweep tested 420 WebRTC configurations and 110 Silero configurations. The best tested WebRTC setting with no premature endpoints used 10 ms frames, mode 0 or 1, and 740 ms silence. Its paired VAD-plus-HTTP p95 estimate was 1.763 s before ASR or delivery. This used matched transcript HTTP durations for the six audio turns that never made an API request. Silero still had an early endpoint in its best tested settings through approximately 800 ms of silence. Within this sweep even the fastest pairing with one distinct early endpoint reached 1.378 s before ASR or delivery. These are diagnostic estimates on V3, which becomes tuning data for any subsequent endpoint change. [Static endpoint sweep](recruiter-release-v3-audio-static-limits.json).

A targeted timed retry used 740 ms of silence and the same API path for the three dropped utterances, including the salary target immediately before and the readback immediately after the correction. All ten attempts completed and both previously dropped interview questions received the expected answers. The retry measured 1.653 s p50 and 2.209 s p95. The salary readback failed in both rounds because Tiny transcribed the revised amount of $90,750 as $970. The isolated probe decoded the same candidate clip using the speculative buffer, the full clip, and the accepted VAD buffer. Tiny produced the wrong amount for all three buffers in both int8 and float32. The Small checkpoint recovered the correct amount on all three and took 3.880–5.425 s to decode on this CPU. [Timed recovery scores](recruiter-release-live-audio-v3-recovery-scored.json), [isolated ASR probe](recruiter-release-v3-pay-asr-probe.json).

The current fixed-silence caller and real Hermes path remain below the live release standard. The V3 pass threshold requires 41 of 42 correct turns, five more than the 36 observed. Keeping all turns in the denominator, the observed p95 lower bound is 1.240 s. The 740 ms configuration recovered the clipped interview questions at a higher latency and exposed a separate numeric ASR error. Pre-call and post-call met the measured gates across the four new families. The number of independent families limits what those runs establish about production accuracy.

## Reproduce the baseline

Run from the repository root. The baseline application snapshot is commit `09de1dbf47dbe3844158d687088911ced45a2068` plus [the source patch](recruiter-release-baseline-source.patch). The reconstructed source matches all eight baseline files after normalizing line endings. Use that snapshot as `--source` and run against the currently configured Hermes service. Upstream process and cache state are unknown. The replay runners create fresh local Uvicorn processes for cold cases and use a shared local process for the subsequent phase. The first Hermes connection in the shared process may itself be fresh.

```powershell
$baseline = Join-Path $env:TEMP 'MedFlow-recruiter-release-repro'
New-Item -Path $baseline -ItemType Directory
$archive = Join-Path $baseline 'source.tar'
git archive --format=tar --output=$archive 09de1dbf47dbe3844158d687088911ced45a2068 src
tar -xf $archive -C $baseline
$patch = (Resolve-Path reports/recruiter-release-baseline-source.patch).Path
git -C $baseline apply $patch

uv run python scripts/recruiter_release_capture.py --source $baseline --pre-manifest tests/fixtures/inputs/recruiter-precall-holdout/v1/packets.json --rounds 2 --initialize --output reports/repro-pre-baseline-raw.json
uv run python scripts/recruiter_release_capture.py --source $baseline --existing-workflow --rounds 2 --output reports/repro-workflow-baseline-raw.json
uv run python scripts/recruiter_release_score.py --capture reports/repro-workflow-baseline-raw.json --fixtures tests/fixtures/inputs/recruiter-benchmark --output reports/repro-workflow-baseline-scored.json

uv run --with faster-whisper==1.2.1 --with webrtcvad-wheels==2.0.14 python scripts/recruiter_release_audio.py --source $baseline --scenario co-revenue-cycle-director --turn 1 --turn 3 --turn 13 --turn 14 --turn 15 --turn 18 --turn 28 --turn 29 --turn 36 --turn 37 --rounds 2 --output reports/repro-audio-baseline-raw.json
uv run python scripts/recruiter_release_score.py --capture reports/repro-audio-baseline-raw.json --audio-fixture tests/fixtures/inputs/recruiter-benchmark/co-revenue-cycle-director/replay.json --output reports/repro-audio-baseline-scored.json
```

For pre-call, score newly captured raw responses against the untouched answer key only after capture completes. The committed judgment files apply to the exact recorded response hashes. A new capture requires a fresh adjudication.

## Reproduce the follow-up

Run from the repository root with Poppler and the Hermes environment configured. The Windows audio command uses a local English speech voice. The model download is setup outside the measured interval. The audio dependencies are pinned for the replay and are separate from the app runtime. [Speech synthesis API](https://learn.microsoft.com/en-us/dotnet/api/system.speech.synthesis.speechsynthesizer), [faster-whisper usage](https://github.com/SYSTRAN/faster-whisper).

```powershell
uv run pytest
uv run python scripts/recruiter_release_latency_probe.py --samples 100 --output reports/repro-local-latency-probe.json
uv run python scripts/recruiter_release_post_probes.py --inputs reports/recruiter-release-post-tuning-probes-baseline.json --output reports/repro-post-probes.json
uv run python scripts/recruiter_release_capture.py --workflow-root tests/fixtures/inputs/recruiter-release-holdout/v2 --rounds 3 --preserve-physical-pages --output reports/repro-followup-raw.json
uv run python scripts/recruiter_release_score.py --capture reports/repro-followup-raw.json --fixtures tests/fixtures/inputs/recruiter-release-holdout/v2 --rubrics tests/fixtures/recruiter-release-holdout/v2 --output reports/repro-followup-automatic-score.json

$sourceFixtures = 'tests/fixtures/inputs/recruiter-release-holdout/v2'
foreach ($scenario in @('cardiac-diagnostics', 'pharmacy-revenue-integrity', 'rehabilitation-intake')) {
    uv run --with faster-whisper==1.2.1 --with webrtcvad-wheels==2.0.14 python scripts/recruiter_release_audio.py --fixture-root $sourceFixtures --scenario $scenario --rounds 2 --model tiny.en --silence-ms 380 --speculation-ms 80 --preserve-physical-pages --output "reports/repro-followup-audio-$scenario.json"
}
uv run python scripts/recruiter_release_score.py --capture reports/repro-followup-audio-cardiac-diagnostics.json --capture reports/repro-followup-audio-pharmacy-revenue-integrity.json --capture reports/repro-followup-audio-rehabilitation-intake.json --audio-fixture $sourceFixtures --rubrics tests/fixtures/recruiter-release-holdout/v2 --output reports/repro-followup-audio-automatic-score.json
```

Compare the automatic scores against the frozen source obligations and document any equivalent wording or incorrect assertion found on manual review. The reported scores include those adjudications.

## Reproduce the live latency follow-up

```powershell
$v2 = 'tests/fixtures/inputs/recruiter-release-holdout/v2'
$pairs = @(
    '--capture', 'reports/recruiter-release-live-audio-followup-cardiac-diagnostics.json',
    '--capture', 'reports/recruiter-release-live-audio-followup-pharmacy-revenue-integrity.json',
    '--capture', 'reports/recruiter-release-live-audio-followup-rehabilitation-intake.json'
)
uv run --with faster-whisper==1.2.1 --with webrtcvad-wheels==2.0.14 python scripts/recruiter_release_audio_frontier.py @pairs --fixture-root $v2 --silero --output reports/repro-audio-frontier.json
uv run python scripts/recruiter_release_stream_probe.py --fixture "$v2/cardiac-diagnostics/replay.json" --output reports/repro-hermes-stream-probe.json

$v3 = 'tests/fixtures/inputs/recruiter-release-holdout/v3'
$rubrics = 'tests/fixtures/recruiter-release-holdout/v3'
uv run python scripts/recruiter_release_capture.py --workflow-root $v3 --rounds 3 --preserve-physical-pages --output reports/repro-v3-raw.json
uv run python scripts/recruiter_release_score.py --capture reports/repro-v3-raw.json --fixtures $v3 --rubrics $rubrics --output reports/repro-v3-automatic-score.json

$audio = @()
foreach ($scenario in @('capacity-planning', 'equipment-distribution', 'language-access', 'referral-records')) {
    $output = "reports/repro-v3-audio-$scenario.json"
    uv run --with faster-whisper==1.2.1 --with webrtcvad-wheels==2.0.14 python scripts/recruiter_release_audio.py --fixture-root $v3 --scenario $scenario --rounds 2 --model tiny.en --silence-ms 300 --speculation-ms 20 --vad-mode 2 --frame-ms 10 --cpu-threads 8 --preserve-physical-pages --output $output
    $audio += @('--capture', $output)
}
uv run python scripts/recruiter_release_score.py @audio --audio-fixture $v3 --rubrics $rubrics --output reports/repro-v3-audio-automatic-score.json

# V3 is tuning data for this acoustic diagnostic.
$originalAudio = @()
foreach ($scenario in @('capacity-planning', 'equipment-distribution', 'language-access', 'referral-records')) {
    $originalAudio += @('--capture', "reports/recruiter-release-live-audio-v3-$scenario.json")
}
uv run --with faster-whisper==1.2.1 --with webrtcvad-wheels==2.0.14 python scripts/recruiter_release_audio_frontier.py @originalAudio --fixture-root $v3 --workflow-capture reports/recruiter-release-v3-raw.json --skip-asr --silero --max-silence-ms 800 --output reports/repro-v3-audio-static-limits.json

$conservative = @('--fixture-root', $v3, '--rounds', '2', '--model', 'tiny.en', '--silence-ms', '740', '--speculation-ms', '20', '--vad-mode', '0', '--frame-ms', '10', '--cpu-threads', '8', '--preserve-physical-pages')
uv run --with faster-whisper==1.2.1 --with webrtcvad-wheels==2.0.14 python scripts/recruiter_release_audio.py @conservative --scenario capacity-planning --turn 3 --turn 4 --turn 5 --output reports/repro-v3-recovery-capacity-planning.json
foreach ($scenario in @('equipment-distribution', 'referral-records')) {
    uv run --with faster-whisper==1.2.1 --with webrtcvad-wheels==2.0.14 python scripts/recruiter_release_audio.py @conservative --scenario $scenario --turn 2 --output "reports/repro-v3-recovery-$scenario.json"
}
```

## Reproduce V4 and capture the pre-call-only holdout

Run from the repository root with Hermes, Poppler, the Windows English speech voice and the cached `tiny.en` model available. Use a fresh output filename on each capture.

```powershell
$v4 = 'tests/fixtures/inputs/recruiter-release-holdout/v4'
$rubrics = 'tests/fixtures/recruiter-release-holdout/v4'
uv run --no-sync python scripts/recruiter_release_capture.py --workflow-root $v4 --rounds 3 --preserve-physical-pages --output reports/repro-v4-raw.json
uv run --no-sync python scripts/recruiter_release_score.py --capture reports/repro-v4-raw.json --fixtures $v4 --rubrics $rubrics --output reports/repro-v4-scored.json

$env:HF_HUB_OFFLINE = '1'
$audio = @()
foreach ($scenario in @('coding-operations', 'materials-coordination', 'release-records', 'vision-access')) {
    $output = "reports/repro-v4-audio-$scenario.json"
    uv run --with faster-whisper==1.2.1 --with webrtcvad-wheels==2.0.14 python scripts/recruiter_release_audio.py --fixture-root $v4 --scenario $scenario --rounds 2 --model tiny.en --beam-size 3 --short-window-seconds 12 --silence-ms 220 --speculation-ms 20 --vad-mode 2 --frame-ms 10 --cpu-threads 8 --continue-after-pause --preserve-physical-pages --output $output
    $audio += @('--capture', $output)
}
uv run --no-sync python scripts/recruiter_release_score.py @audio --audio-fixture $v4 --rubrics $rubrics --output reports/repro-v4-audio-scored.json

uv run --no-sync python scripts/recruiter_release_capture.py --existing-workflow --rounds 1 --preserve-physical-pages --output reports/repro-v4-existing-raw.json
uv run --no-sync python scripts/recruiter_release_score.py --capture reports/repro-v4-existing-raw.json --fixtures tests/fixtures/inputs/recruiter-benchmark --output reports/repro-v4-existing-automatic-score.json

uv run --no-sync python scripts/recruiter_release_capture.py --pre-manifest tests/fixtures/inputs/recruiter-precall-holdout/v2/packets.json --rounds 2 --preserve-physical-pages --initialize --output reports/recruiter-precall-v2-raw.json
```

Save the pre-call capture before opening the evaluator key. Have the grader assess whole claims and critical unsupported statements against the relevant source pages. Bind each adjudication to the raw capture's SHA-256. The pre-call scorer takes the raw capture, `--answer-key`, `--judgments`, and a fresh `--output` path.
