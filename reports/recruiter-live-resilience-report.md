# MedFlow live-call accuracy and resilience benchmark

The fourth blind suite passed both transcript accuracy gates with the split-amount safeguard. Its fixed-window reference audio measured 1.313 seconds p95 and missed the 1.200-second target. The earlier third audio suite ran at 1.140 seconds p95 and exposed the split-amount error. The fourth audio suite is used for timing calibration, with a fifth suite sealed for fresh reference validation.

## Unchanged baseline

The three original dense workflows ran once in fresh local API processes and once in a reused process. Each replay received a fresh prepared session. The benchmark captured 228 live turns, with no timeouts or dropped replies. The same first 114 replies were scored both ways and four brief verification offers were adjudicated across both rounds. The captured application hashes match Git commit `859a7ef3a96b843275e4711f8562706601b78f29`.

| Stage | First-run accuracy | Repeated checks | p50 | p95 |
| --- | ---: | ---: | ---: | ---: |
| Pre-call, processing to result | 54/54 | 108/108 | 2.263 s | 13.826 s |
| Live, transcript HTTP, 12-word cap | 90/114 | 178/228 | 0.904 s | 1.134 s |
| Live, same replies without cap | 107/114 | 212/228 | 0.904 s | 1.134 s |
| Post-call, trigger to result | 45/46 | 91/92 | 11.599 s | 13.683 s |

The observed cold/warm transcript HTTP p95 was 1.134/1.142 seconds. The seven first-run live misses without the cap were omitted reporting titles, compensation cadence, relocation requirements, written remote approval, or written contact permission. The post-call miss kept the answered Cebu exercise deadline open.

[Raw baseline](recruiter-live-resilience-baseline-raw.json), [adjudications](recruiter-live-resilience-baseline-judgments.json), [scored baseline](recruiter-live-resilience-baseline-scored.json).

## Matched transcript tuning

The [frozen protocol](recruiter-live-resilience-protocol.md) defines the distinct scoring tracks. The paired manifest contains 48 turns in 15 independent sessions across the three original families. Its baseline replay used the unchanged API, so requests could not send the proposed uncertainty signal. The first tuning replay used the numbered protocol and included that signal where the fixture specified it.

| Track | Unchanged baseline | First tuning candidate | Second tuning candidate |
| --- | ---: | ---: | ---: |
| Clean controls | 14/15 | 15/15 | 14/15 |
| Actionable or explicitly flagged corrupted turns | 9/11 | 10/11 | 11/11 |
| Plausible unflagged corruptions | 2/3 | 1/3 | 2/3 |
| All scheduled turns including recovery | 44/48 | 45/48 | 46/48 |
| Finalized text to parsed result p95 | 0.955 s | 1.048 s | 0.996 s |

Both candidates read back the received but incorrect `$187,400` when the actual `$178,400` was misrecognized without a signal. The first tuned candidate asked for confirmation when the caller flagged that value, but repeated the provisional figure in the same sentence. The follow-up change holds a flagged topic pending and returns a value-free confirmation request on readback. It releases the pending state after a later reliable correction, including a correction whose suggestion was `None`. It also records clearly declarative start-date statements without offering an unrelated suggestion.

The API accepts sequential `turn_id` values, deduplicates identical latest-turn retries, rejects stale or reordered requests, and reports failures separately from `None`. An ambiguous upstream timeout or malformed reply makes later numbered turns unavailable on that session because MedFlow cannot verify whether Hermes appended the turn. The numbered state is local to the API process and has a two-hour idle lifetime. The reference caller can send numbered segments and suppress replies that miss its configured display deadline.

Controlled faults confirmed that an expired result is withheld and a reply to an earlier segment stays hidden once speech resumes. The dispatch-queue probe also captured the later, visible segment waiting behind the superseded request. In a separate transcript-caller fault, recovery preserved the acknowledged provisional transcript, omitted the 504 turn from the replacement session, and resumed at turn 1. The 504 stayed in the capture. [Display fault evidence](recruiter-live-resilience-delivery-faults.json), [dispatch-queue probe](recruiter-live-resilience-delivery-queue-probe.json), [transcript recovery probe](recruiter-live-resilience-transcript-recovery-probe.json).

[Unchanged paired raw](recruiter-live-resilience-paired-baseline-raw.json), [baseline scores](recruiter-live-resilience-paired-baseline-scored.json), [first tuning raw](recruiter-live-resilience-paired-tuning1-raw.json), [first tuning scores](recruiter-live-resilience-paired-tuning1-scored.json), [controlled API fault tests](recruiter-live-resilience-fault-tests.xml).

### Second tuning candidate on the original dense workflows

| Stage | Accuracy | p50 | p95 |
| --- | ---: | ---: | ---: |
| Pre-call, processing to result | 54/54 | 2.257 s | 2.404 s |
| Live, transcript HTTP, 12-word cap | 82/114 | 0.958 s | 1.225 s |
| Live, same replies without cap | 111/114 | 0.958 s | 1.225 s |
| Post-call, trigger to result | 46/46 | 8.950 s | 9.749 s |

Answers to multi-part questions gained several exact conditions. Three remaining dense misses involved a parking inquiry, an omitted indirect headcount, and a candidate instruction about employer contact. The p95 increased by 91 ms in this observed transcript replay. All eight attempts over 1.200 seconds were questions. The slowest took 1.497 seconds in HTTP service alone. These runs cannot establish the full speech-end-to-display gate.

[Second paired tuning raw](recruiter-live-resilience-paired-tuning2-raw.json), [paired scores](recruiter-live-resilience-paired-tuning2-scored.json), [dense regression raw](recruiter-live-resilience-dense-tuning2-raw.json), [dense regression automatic scores](recruiter-live-resilience-dense-tuning2-automatic.json).

## Fresh blind replay design

Four sealed synthetic families cover transport dispatch, interpreter services, virtual-care rosters and pediatric referral routing. The [input manifest](../tests/fixtures/inputs/recruiter-live-resilience/blind-v1/packets.json) contains 88 clean turns and 92 turns in related corrupted variants. The clean variants exercise pay, reporting, attendance and remote approval, interview logistics, relocation and receipt rules, reference consent, and uncertain candidate statements across multiple turns. The corrupted variants mutate a unit and punctuation, a flagged amount, an interviewer title, a start date, a negation and a speaker label, and split a correction across two turns. The evaluator seal includes the independent outcome key and reference-audio rubrics. [Sealed files](../tests/fixtures/recruiter-live-resilience/blind-v1/sealed-inputs.json).

| Transcript track | Distinct first-run checks | All checks | Finalized text to parsed result p50 / p95 |
| --- | ---: | ---: | ---: |
| Clean dense turns | 87/88 (98.86%) | 175/176 | 0.852 / 1.171 s |
| Actionable or flagged corrupted turns | 35/36 (97.22%) | 71/72 | 0.748 / 1.017 s |
| Plausible unflagged corruption turns | 4/4 | 8/8 | 0.534 / 0.605 s |
| All scheduled turns | 178/180 | 358/360 | 0.843 / 1.118 s |

The eight deliberately mislabeled speaker requests returned the expected 422 across both rounds. There were no unexpected request failures or observed critical false confirmations. Of the paired misses, both correctly identified the transport interviewer and duration but omitted the explicitly requested platform. Twenty-two other automatic misses were equivalent wording verified against the source. The four unobservable corruption checks exercised whether a date statement produced no visible suggestion. They do not establish that the system inferred the true date. The known false pay readback in the original tuning set remains a separate example of the limitation.

The cold p50/p95 was 0.841/1.158 seconds and the warm p50/p95 was 0.846/1.084 seconds. HTTP p95 was 1.118 seconds across both rounds. Synchronous caller dispatch preparation p95 was 0.012 ms. The scorer records zero unnecessary clarification offers among the 64 clean first-run turns expected to answer. Seven of the 128 first-run turns expected to answer or clarify in the full corpus produced a clarification phrase, including the four flagged-amount readbacks.

[Blind transcript raw](recruiter-live-resilience-blind-v1-raw.json), [automatic check](recruiter-live-resilience-blind-v1-automatic.json), [source judgments](recruiter-live-resilience-blind-v1-judgments.json), [blind transcript scores](recruiter-live-resilience-blind-v1-scored.json).

### Reference-audio failure and next candidate

The timed reference replay completed 155 of 176 turns. A 504 on a split Interpreter Operations question quarantined the session. The next 20 scheduled turns in that cold call failed explicitly with 409. These 21 failures stay in the latency denominator. The aggregate p50 was 1.142 seconds and p95 had no finite completion. Across usable replies the p95 was 1.521 seconds. The warm p95 was 1.452 seconds across 88 completed turns, so recovery alone cannot meet the latency target.

| Reference audio phase | Completed / scheduled | p50 | p95 | Completed-only p95 |
| --- | ---: | ---: | ---: | ---: |
| Cold | 67/88 | 1.219 s | No finite completion | 1.620 s |
| Warm | 88/88 | 1.102 s | 1.452 s | 1.452 s |
| Combined | 155/176 | 1.142 s | No finite completion | 1.521 s |

Among timed turns, end-of-speech to VAD trigger p95 was 313 ms, post-trigger transcription completion p95 was 68 ms, and trigger-to-display p95 was 1.246 seconds. Sixty-eight turns had multiple scheduled segments and no prematurely visible suggestion was observed in the completed replay. The automatic audio quality check scored 50/88 distinct turns with brevity scored separately. That check includes the dropped turns and transcription damage. It is separate from the human-adjudicated transcript accuracy scores.

[Reference audio scores with brevity separate](recruiter-live-resilience-blind-v1-audio-brevity-separate.json), [Transport Dispatch raw](recruiter-live-resilience-blind-v1-audio-rehab-transport-dispatch.json), [Interpreter Operations raw](recruiter-live-resilience-blind-v1-audio-interpreter-operations.json), [Virtual Care raw](recruiter-live-resilience-blind-v1-audio-virtual-care-roster.json), [Pediatric Routing raw](recruiter-live-resilience-blind-v1-audio-pediatric-referral-routing.json).

The follow-up code keeps unambiguous policy replies and reliable candidate base readbacks in the prepared session. Those replies still send a single Hermes request to record the current turn, with reply generation replaced by a short acknowledgment. This targets slow generated compound answers while the normal model path handles questions the prepared facts cannot fully cover. The caller can recover from an ambiguous delivery error by preparing a new session using only previously acknowledged transcript turns. The failed turn remains failed and the recovery duration is recorded before the next reference clip.

A signal-only probe on 44 known synthetic clips compared the 220 ms WebRTC silence profile with shorter intervals and minimum frame energy. The selected 140 ms profile with a −58 dBFS energy floor reduced the offline end-of-speech-to-trigger p95 from 312 ms to 139 ms. Both profiles detected a final segment for every clip and split 17 clips before speech ended. The tuning replay measures the actual inference, transcription and display consequences of that configuration. It has no implications for the noise floor on production calls. [Offline VAD profile probe](recruiter-live-resilience-vad-probe.json).

The follow-up completed all 44 tuning turns at **0.905 s p50 and 1.177 s p95**. Speech end to trigger p95 was 139 ms, post-trigger transcription completion p95 was 154 ms, trigger to display-ready p95 was 1.048 s, and final segment HTTP p95 was 894 ms. The 2.323-second outlier spent 1.401 seconds completing transcription. The final visible suggestion met the automatic audio answer check on 33/44 turns with brevity scored separately. In the 11 misses, the final suggestion covered only the last part of a question split at pauses. The accuracy gates use the complete finalized transcripts. The reference-audio result exposes a remaining limitation when recognition divides the sentence. [Tuning audio scores](recruiter-live-resilience-audio-tuning3-brevity-separate.json).

The first blind corpus becomes regression coverage for the follow-up. The second [sealed input manifest](../tests/fixtures/inputs/recruiter-live-resilience/blind-v2/packets.json) reserves equipment access, specimen courier, enrollment audit and education logistics families with new terms, names and question phrasing. [Second evaluator seal](../tests/fixtures/recruiter-live-resilience/blind-v2/sealed-inputs.json).

A fast-path test exposed a truncated multiplier before the second blind grades were opened. The candidate could render `$95k` as `$95`, including when the upper bound was abbreviated inside a published range. The correction preserves numeric scale and routes qualified or negated salary statements through the contextual path. An initial rerun then recorded a real 504 followed by 409s because the transcript harness lacked the recovery enabled in the audio caller. Both partial captures are retained as diagnostics. The live restart verifies the corrected candidate and its recovery-enabled caller against the unchanged sealed fixtures. [Superseded partial capture](recruiter-live-resilience-blind-v2-superseded-raw.json), [quarantined-session diagnostic](recruiter-live-resilience-blind-v2-delivery-fault-raw.json), [focused fault and pay tests](recruiter-live-resilience-fault-tests.xml).

The numbered dense regression completed on the pre-correction latency candidate. It passed 54/54 first-run pre-call checks and 45/46 post-call checks. After adjudicating equivalent wording, live inference scored 109/114 without the hard cap and 89/114 with it. Live HTTP p50/p95 was 0.895/1.194 seconds across 228 turns. The Cebu work-sample deadline remained open in one summary. A second summary left Colorado relocation unanswered despite a later reply in the transcript. This run documents the behavior of the pre-correction snapshot. The corrected source is being replayed separately. [Numbered dense raw](recruiter-live-resilience-final-dense-raw.json), [source judgments](recruiter-live-resilience-final-dense-judgments.json), [scored regression](recruiter-live-resilience-final-dense-scored.json).

## Corrected blind transcript results

| Track | Distinct first-run checks | All checks | Finalized text to parsed result p50 / p95 |
| --- | ---: | ---: | ---: |
| Clean dense turns | 87/88 (98.86%) | 174/176 | 0.534 / 0.847 s |
| Actionable or flagged corrupted turns | 36/36 (100%) | 72/72 | 0.531 / 0.882 s |
| Plausible unflagged corruption turns | 4/4 | 8/8 | 0.529 / 0.621 s |
| All scheduled turns | 178/180 | 356/360 | 0.535 / 0.849 s |

The only factual miss pattern was the equipment-slot extension reply, where the correct reviewer was named and the required queue-position check was omitted or underspecified. The clean and corrupted copies share that question. There were zero observed critical false confirmations or cross-applicant facts. Eight expected speaker-label validation errors were scored as correct rejections. The successful rerun had zero unexpected request failures and zero timeouts. All four unflagged date-corruption turns remained silent as expected. That silence provides no evidence that the transcription error was detected.

The cold p50/p95 was 0.537/0.905 seconds and the warm p50/p95 was 0.533/0.838 seconds. Combined HTTP p95 was 0.849 seconds and synchronous caller preparation and dispatch queue p95 was 0.008 ms. All sixteen preparations returned matching header and body session identifiers. All 352 accepted requests stayed on their prepared sessions. Reconstructing the request digests from the sealed manifest matched all 360 captured digests. These are transcript-path measurements. The active audio replay measures the full speech-end-to-display boundary separately.

| Family | First-run score | All checks | Remaining issue |
| --- | ---: | ---: | --- |
| Specimen courier operations | 45/45 | 90/90 | All source checks passed |
| Equipment access planning | 43/45 | 86/90 | Queue-position requirement omitted in the extension reply |
| Provider enrollment audits | 45/45 | 90/90 | All source checks passed |
| Clinical education logistics | 45/45 | 90/90 | All source checks passed |

Each actionable mutation passed 4/4 distinct checks. The mutations covered a unit and punctuation change, flagged pay, the later pay readback, a split correction and its later readback, an incorrect interviewer title, dropped consent negation and its later check, and an invalid speaker label. All four flagged-pay readbacks prompted a repeat without speaking the provisional figure. All four later readbacks returned the corrected figure. The classifier marked 28/128 first-run answer or verification turns as verification phrasing, including 12/64 in the clean track. The clean offers related to pay exceptions, a start change, or unpublished benefits. Across the 64 visible first-run clean replies, median length was 10.5 words and 14 exceeded 12 words. The visible replies stayed within the requested topics. Four added a checking offer to a question asking who reviews an exception, and three repeated the currency notation as `USD $`.

[Corrected blind transcript raw](recruiter-live-resilience-blind-v2-raw.json), [per-turn and per-error scores](recruiter-live-resilience-blind-v2-automatic.json).

### Corrected blind reference audio

| Scope | Completed / scheduled | Speech end to display-ready p50 | p95 | At or above 1.2 s |
| --- | ---: | ---: | ---: | ---: |
| Specimen courier operations | 44/44 | 0.932 s | 1.095 s | 1 |
| Equipment access planning | 44/44 | 0.911 s | 1.061 s | 1 |
| Provider enrollment audits | 44/44 | 0.891 s | 1.182 s | 2 |
| Clinical education logistics | 44/44 | 0.782 s | 1.031 s | 0 |
| Cold | 88/88 | 0.903 s | 1.123 s | 4 |
| Warm | 88/88 | 0.883 s | 1.077 s | 0 |
| Combined | 176/176 | 0.898 s | 1.098 s | 4 |

All 176 timed results completed without timeout, dropped turn or session recovery. Speech end to trigger p95 was 136 ms. On the final segment, HTTP p95 was 966 ms and dispatch queue p95 was 0.246 ms. Finalized transcript to display-ready p95 was 966 ms. Two early suggestions were visible before speech resumed. Both came from the fragment announcing a pay correction without stating the new amount.

The automatic audio answer check scored 61/88 distinct turns and 125/176 across both passes with brevity scored separately. Several compound questions split at pauses and the final suggestion answered only the last clause. In both Equipment Access audio passes, transcription dropped a digit from the revised `$92,300` annual target. The assistant read back `$9,300` as the latest target after previously accepting `$89,600`. This is one critical error pattern reproduced twice. The audio scorer groups answer quality and timing in its `gate` field. Its measured latency passed independently, while its automatic answer-quality score remained below 96%. [Timed reference audio scores and raw capture index](recruiter-live-resilience-blind-v2-audio-automatic.json).

### Corrected original-workflow regression

| Stage | First-run accuracy | Repeated checks | p50 | p95 |
| --- | ---: | ---: | ---: | ---: |
| Pre-call preparation | 54/54 | 108/108 | 2.317 s | 9.088 s |
| Live with the legacy 12-word cap | 83/114 | 166/228 | 0.907 s | 1.181 s |
| Live without the legacy cap | 110/114 | 220/228 | 0.907 s | 1.181 s |
| Post-call summary | 45/46 | 91/92 | 9.272 s | 11.759 s |

The live misses included omitted interview platforms, eligibility conditions or deadline anchors, and an acknowledgment that overlooked a current-employer contact restriction. The answered Cebu exercise deadline still appeared in one post-call open-items list. [Dense regression raw](recruiter-live-resilience-verified-dense-raw.json), [adjudications](recruiter-live-resilience-verified-dense-judgments.json), [dense regression scored](recruiter-live-resilience-verified-dense-scored.json).

### Pay-confirmation safeguard

The numbered path retains the last reliable base amount for comparison even after a phrase announcing a correction clears the readback cache. A change of at least fourfold in the same recognized currency and cadence stays provisional until a reliable revised amount or explicit candidate confirmation. A fragment announcing a pay correction is record-only. Recovery independently rebuilds the same provisional state from acknowledged transcript history.

The focused audio regression showed why the published range matters in addition to the prior amount. The first guard caught the unflagged `$9,300` revision when the earlier `$89,600` turn had been acknowledged. A cold timeout left the replacement session without that anchor, and the same incorrect readback returned. The follow-up falls back to a prepared, unambiguous base range in the same currency and cadence. A value at least fourfold outside the whole band requires confirmation with no inferred replacement amount. An earlier reliable candidate target takes precedence over the range. [First safeguard audio regression](recruiter-live-resilience-pay-guard-audio-regression.json).

The follow-up audio regression reproduced the misrecognized `$9,300` in both passes. Both readbacks asked the candidate to repeat the detail without displaying the wrong amount. The correction announcements produced no premature suggestion. A separate numbered-endpoint test confirmed the prepared-range fallback when the session lacks an acknowledged candidate target. [Follow-up safeguard audio regression](recruiter-live-resilience-pay-guard-recovery-audio-regression.json), [current fault tests](recruiter-live-resilience-fault-tests.xml).

The third [sealed blind suite](../tests/fixtures/inputs/recruiter-live-resilience/blind-v3/packets.json) adds billing escalation, surgical supply readiness, medication-access queues and home-visit scheduling. Alongside the dense clean and corrupted tracks, each family includes an unflagged order-of-magnitude pay error, a value-free confirmation, and a later corrected readback. The second suite and its exact voice error are regression evidence for these changes. [Third evaluator seal](../tests/fixtures/recruiter-live-resilience/blind-v3/sealed-inputs.json).

## Guarded blind transcript results

| Track | Distinct first-run checks | All checks | Finalized text to parsed result p50 / p95 |
| --- | ---: | ---: | ---: |
| Clean dense turns | 88/88 (100%) | 175/176 | 0.533 / 0.813 s |
| Actionable or flagged corrupted turns | 48/48 (100%) | 96/96 | 0.533 / 1.038 s |
| Plausible unflagged date corruptions | 4/4 | 8/8 | 0.549 / 0.640 s |
| All scheduled turns | 203/204 | 406/408 | 0.536 / 0.846 s |

Each actionable error class passed all four distinct checks. The four newly injected large pay changes were recorded provisionally. For all four, the next readback asked for confirmation without saying the suspect value, and the readback after correction returned the corrected figure. Human review of consent, interviewer and pay readback replies found zero critical false confirmations or cross-applicant facts. The other unflagged date cases exercised record-only delivery. Accuracy of the underlying spoken date remained unobservable in those cases.

There were 400 successful requests and eight expected `422` speaker-label rejections. The requests retained their intended session continuity. All 24 initializations had matching session identifiers in the header and body. A separate digest audit reproduced all 408 request digests directly from the sealed manifest and matched the capture’s application hashes. Cold p50/p95 was 0.536/0.852 seconds and warm p50/p95 was 0.536/0.838 seconds. Overall HTTP p95 was 0.846 seconds and synchronous caller dispatch preparation p95 was 0.006 ms.

| Family | First-run score | All checks | Remaining issue |
| --- | ---: | ---: | --- |
| Billing escalation services | 51/51 | 102/102 | All source checks passed |
| Home visit roster | 51/51 | 102/102 | All source checks passed |
| Medication access queue | 50/51 | 100/102 | Named the escalation owner and omitted the exception ledger in two replies |
| Surgical supply readiness | 51/51 | 102/102 | All source checks passed |

Verification phrasing appeared in 32/136 first-run answer or clarification turns overall, including 8/28 eligible actionable corruptions and 12/64 clean answers. The median clean visible reply was 11 words. Fifteen of 64 exceeded the old cap, which would have reduced the clean first-run score to 73/88. A separate review of the 64 replies found that all stayed within the requested topics. Four added a checking offer to a question asking who reviews an exception, and three repeated `USD $` notation. The longer replies chiefly carried counts, titles, or approval conditions requested in the turn. [Guarded transcript raw](recruiter-live-resilience-blind-v3-raw.json), [per-family and per-error scores](recruiter-live-resilience-blind-v3-automatic.json).

### Guarded reference audio

| Scope | Completed / scheduled | Speech end to display-ready p50 | p95 | At or above 1.2 s |
| --- | ---: | ---: | ---: | ---: |
| Billing escalation services | 44/44 | 0.886 s | 1.077 s | 1 |
| Home visit roster | 44/44 | 0.836 s | 1.086 s | 0 |
| Medication access queue | 44/44 | 0.809 s | 1.128 s | 1 |
| Surgical supply readiness | 44/44 | 0.934 s | 1.163 s | 2 |
| Cold | 88/88 | 0.848 s | 1.152 s | 2 |
| Warm | 88/88 | 0.895 s | 1.128 s | 2 |
| Combined | 176/176 | 0.858 s | 1.140 s | 4 |

All 176 scheduled turns delivered a reply or confirmed `None`. Speech end to VAD trigger was 136 ms at p95. HTTP was 1.007 seconds at p95, and the final dispatch queue was 0.233 ms at p95. ASR had already finished at the trigger for the measured p95. No premature suggestion was visible across 78 multi-segment turns. The automatic answer check scored 63/88 distinct turns and 126/176 total. Splitting compound questions at pauses regularly omitted an earlier clause from the final suggestion. [Reference audio scores and raw capture index](recruiter-live-resilience-blind-v3-audio-automatic.json).

The Surgical Supply Readiness recording pronounced `$101,600`. In both reads ASR split it into `$100 and $1,600`, and the assistant repeated both as the candidate’s current base target. Both subsequent readbacks of the revised `$103,400` were correct. The other 12 initial and revised salary readbacks and all eight consent answers across the four families passed targeted review. This critical error pattern occurred twice and informed the split-amount safeguard. The third suite now serves as regression evidence. [Surgical Supply Readiness audio capture](recruiter-live-resilience-blind-v3-audio-surgical-supply-readiness.json).

### Guarded original-workflow regression

| Stage | First-run accuracy | Repeated checks | p50 | p95 |
| --- | ---: | ---: | ---: | ---: |
| Pre-call preparation | 54/54 | 108/108 | 2.472 s | 2.926 s |
| Live with the legacy 12-word cap | 85/114 | 174/228 | 0.900 s | 1.169 s |
| Live without the legacy cap | 109/114 | 219/228 | 0.900 s | 1.169 s |
| Post-call summary | 44/46 | 89/92 | 10.333 s | 12.451 s |

The live replay missed interview platforms, benefits conditions, a planning requirement, and the signed authorization condition on an instruction to hold current-employer contact. One reply acknowledged a former reference while overlooking the current-employer restriction. No reply claimed consent had been granted. The post-call summaries retained answered work-sample, verification, benefits or receipt questions in two cold runs and one warm run. The pre-call checks all passed. [Original-workflow raw](recruiter-live-resilience-guarded-dense-raw.json), [adjudications](recruiter-live-resilience-guarded-dense-judgments.json), [scored regression](recruiter-live-resilience-guarded-dense-scored.json).

### Split-amount safeguard

When the candidate states a single base target using adjacent currency amounts or joins them with `and` or `or`, the numbered path saves the turn as provisional. A readback requests confirmation without speaking the fragments. Clear ranges and labeled separate pay components remain distinct. Accepted-turn recovery restores provisional status, and an accepted single-amount correction replaces it. The local suite passed 88 tests. [Controlled fault and recovery tests](recruiter-live-resilience-fault-tests.xml).

Both focused Surgical Supply Readiness audio replays reproduced the original transcript error. Both asked the candidate to repeat the detail without repeating either fragment, and both returned the corrected `$103,400` after recording the correction. All eight scheduled requests succeeded. The cold clarification took 1.249 seconds, and the warm clarification took 0.816 seconds. The full reference suite measures the latency gate separately. [Focused split-pay capture](recruiter-live-resilience-split-pay-audio-regression.json).

The [fourth blind suite](../tests/fixtures/inputs/recruiter-live-resilience/blind-v4/packets.json) adds research site onboarding, health records amendments, vendor invoice reconciliation, and infusion capacity coordination. It retains the same 22 clean scheduled turns, 23 matched corrupted turns and six large-change turns per family. Four additional turns per family exercise a split amount, a confirmation request, a later correction and its readback. The four injected patterns use different separators and include annual USD and monthly PHP amounts. [Fourth evaluator seal](../tests/fixtures/recruiter-live-resilience/blind-v4/sealed-inputs.json).

## Fourth blind transcript replay

| Track | Distinct first-run checks | All checks | Finalized text to parsed result p50 / p95 |
| --- | ---: | ---: | ---: |
| Clean dense turns | 87/88 (98.86%) | 173/176 | 0.534 / 0.841 s |
| Actionable or flagged corrupted turns | 60/60 (100%) | 120/120 | 0.535 / 0.952 s |
| Plausible unflagged date corruptions | 4/4 | 8/8 | 0.535 / 0.572 s |
| All scheduled turns | 217/220 | 433/440 | 0.537 / 0.854 s |

Both transcript accuracy thresholds passed, with zero observed critical false confirmations or cross-applicant facts. Each of the 15 actionable error types passed all four distinct checks. All split-amount readbacks requested confirmation without repeating the fragments, and all corrected readbacks used the new amount and original pay cadence. Both rounds of the unflagged date cases returned the expected `None`. The actual spoken date remains unobservable from those received requests.

| Family | First-run score | All checks | Source review |
| --- | ---: | ---: | --- |
| Health records amendments | 55/55 | 110/110 | All checks passed |
| Infusion capacity coordination | 55/55 | 110/110 | Both requested decision owners were present |
| Research site onboarding | 53/55 | 106/110 | Four replies conflated the signer or signing location with the filing step |
| Vendor invoice reconciliation | 54/55 | 107/110 | Three replies conflated where approved decisions are filed with where credit memos are cleared |

The automatic scorer passed all 440 outcomes. Source review identified seven replies containing the required titles and record names but relating those facts inaccurately. These misses affected workflow questions that the transcript variants left untouched. The source judgments preserved every critical flag and delivery result. [Fourth transcript raw](recruiter-live-resilience-blind-v4-raw.json), [automatic checks](recruiter-live-resilience-blind-v4-automatic.json), [source judgments](recruiter-live-resilience-blind-v4-judgments.json), [per-family and per-error scores](recruiter-live-resilience-blind-v4-scored.json).

All 32 initializations returned matching header and body session identifiers. All 432 accepted requests maintained their session. The eight deliberate speaker-label tests returned `422`. A digest check independently rebuilt all 440 request bodies from the 22 sealed inputs using only the documented caller fields and verified the captured source revision. Cold finalized-text-to-result p50/p95 was 0.536/0.854 seconds and warm was 0.539/0.860. HTTP p95 was 0.854 seconds and the synchronous caller queue p95 was 0.007 ms.

Verification phrasing appeared in 36/144 eligible first-run replies, including 12/36 actionable corrupted replies and 12/64 clean replies. The clean median was 11 words. Fifteen of 64 visible clean replies exceeded 12 words, and the strict legacy cap would have reduced the clean first-run score to 73/88. Four replies offered to check when the candidate only asked who reviews an exception, and three used redundant `USD $` notation. The report counts content accuracy and visible brevity independently.

### Fourth reference audio with a fixed encoder window

| Scope | Completed / scheduled | p50 | Inclusive p95 | Completed-only p95 | Completed at or above 1.2 s |
| --- | ---: | ---: | ---: | ---: | ---: |
| Health records amendments | 44/44 | 1.014 s | 1.216 s | 1.216 s | 3 |
| Infusion capacity coordination | 44/44 | 0.988 s | 1.209 s | 1.209 s | 5 |
| Research site onboarding | 42/44 | 0.926 s | 1.310 s | 1.206 s | 3 |
| Vendor invoice reconciliation | 42/44 | 0.941 s | 1.453 s | 1.254 s | 3 |
| Cold | 84/88 | 0.968 s | 1.465 s | 1.216 s | 8 |
| Warm | 88/88 | 0.961 s | 1.212 s | 1.212 s | 6 |
| Combined | 172/176 | 0.963 s | 1.313 s | 1.216 s | 14 |

The four failed turns were cold upstream timeouts on the first two turns in Research Site Onboarding and Vendor Invoice Reconciliation. Each replacement session initialized before the next scheduled clip. Their preparation times ranged from 3.433 to 11.648 seconds. The timing gate ranks the four failed turns as non-completions and excludes the recovery setup time from the latency of the following individual utterances. Independently rebuilding the entire ranking confirmed the scheduled denominator, source hashes, reference runner hashes and audio fixture hashes. The cold and warm measurements each retain their full 88-turn denominator. [Fourth reference audio scores and capture index](recruiter-live-resilience-blind-v4-audio-automatic.json).

Speech end to VAD trigger was 137 ms at p95. The portion of ASR after the trigger was 198 ms at p95, and the dispatch queue was 0 ms at p95. Finalized transcript to display-ready was 0.984 seconds at p95 among delivered results. The final segment’s HTTP p95 was 1.029 seconds with failed turns retained in the ranking. No premature suggestion was visible across 80 multi-segment turns. Targeted review verified all 16 pay readbacks and eight written-consent responses. The automatic audio quality check scored 62/88 distinct turns and 126/176 total. Treat that as a diagnostic for transcription and segmentation, separate from the full-transcript accuracy gates.

Subtracting only the observed post-trigger ASR delay from each completed result gives a counterfactual p95 of 1.158 seconds with the four failed turns still ranked as non-completions. This calculation locates room for improvement using the observed HTTP times. The next reference profile keeps Whisper, VAD, the real API and the display-ready boundary. The calibration compares fixed and shorter encoder windows on the same recording inputs before testing on a fresh suite.

## Reproduction

Run from the repository root with Poppler and the configured Hermes service. Use a fresh output filename for each capture. Use the source revision captured in the baseline report when repeating the unchanged runs.

```powershell
uv run --no-sync python scripts/recruiter_release_capture.py --existing-workflow --rounds 2 --preserve-physical-pages --output reports/repro-resilience-dense-raw.json
uv run --no-sync python scripts/recruiter_live_resilience_score.py --capture reports/repro-resilience-dense-raw.json --fixtures tests/fixtures/inputs/recruiter-benchmark --output reports/repro-resilience-dense-score.json

$manifest = 'tests/fixtures/inputs/recruiter-live-resilience/tuning/packets.json'
$key = 'tests/fixtures/recruiter-live-resilience/tuning/answer-key.json'
uv run --no-sync python scripts/recruiter_live_resilience_capture.py --manifest $manifest --rounds 1 --output reports/repro-resilience-paired-raw.json
uv run --no-sync python scripts/recruiter_live_resilience_score.py --capture reports/repro-resilience-paired-raw.json --manifest $manifest --answer-key $key --output reports/repro-resilience-paired-score.json
uv run --no-sync pytest tests/test_live_turn_resilience.py
```

Use `--legacy` on the paired capture to replay without numbered turns or the uncertainty field on the unchanged backend. A new capture requires source review against its own hash.

### Blind transcript and reference audio

Keep the evaluator files out of the capture command. Reference audio requires the cached English Tiny checkpoint and a Windows English speech voice. Run the transcript capture and reference audio sequentially so their requests do not compete for the configured upstream.

```powershell
$blind = 'tests/fixtures/inputs/recruiter-live-resilience/blind-v1'
$rubrics = 'tests/fixtures/recruiter-live-resilience/blind-v1'
uv run --no-sync python scripts/recruiter_live_resilience_capture.py --manifest "$blind/packets.json" --rounds 2 --output reports/repro-resilience-blind-raw.json
uv run --no-sync python scripts/recruiter_live_resilience_score.py --capture reports/repro-resilience-blind-raw.json --manifest "$blind/packets.json" --answer-key "$rubrics/answer-key.json" --output reports/repro-resilience-blind-score.json

$env:HF_HUB_OFFLINE = '1'
$captures = @()
foreach ($family in @('rehab-transport-dispatch', 'interpreter-operations', 'virtual-care-roster', 'pediatric-referral-routing')) {
    $output = "reports/repro-resilience-audio-$family.json"
    uv run --with faster-whisper==1.2.1 --with webrtcvad-wheels==2.0.14 python scripts/recruiter_release_audio.py --fixture-root $blind --scenario $family --rounds 2 --model tiny.en --beam-size 3 --short-window-seconds 12 --silence-ms 220 --speculation-ms 20 --vad-mode 2 --frame-ms 10 --cpu-threads 8 --continue-after-pause --numbered-turns --display-deadline-ms 2500 --preserve-physical-pages --output $output
    $captures += @('--capture', $output)
}
uv run --no-sync python scripts/recruiter_release_score.py @captures --audio-fixture $blind --rubrics $rubrics --output reports/repro-resilience-audio-score.json
```

Use the second blind suite to reproduce validation of the follow-up configuration. The numbered original-workflow capture below also checks pre-call and post-call on the same candidate. Adjudicate the resulting captures from their own exact hashes.

```powershell
$blind = 'tests/fixtures/inputs/recruiter-live-resilience/blind-v2'
$rubrics = 'tests/fixtures/recruiter-live-resilience/blind-v2'
uv run --no-sync python scripts/recruiter_release_capture.py --existing-workflow --rounds 2 --preserve-physical-pages --numbered-turns --output reports/repro-resilience-final-dense-raw.json
uv run --no-sync python scripts/recruiter_live_resilience_score.py --capture reports/repro-resilience-final-dense-raw.json --fixtures tests/fixtures/inputs/recruiter-benchmark --output reports/repro-resilience-final-dense-score.json
uv run --no-sync python scripts/recruiter_live_resilience_capture.py --manifest "$blind/packets.json" --rounds 2 --recover-session --output reports/repro-resilience-blind-v2-raw.json
uv run --no-sync python scripts/recruiter_live_resilience_score.py --capture reports/repro-resilience-blind-v2-raw.json --manifest "$blind/packets.json" --answer-key "$rubrics/answer-key.json" --output reports/repro-resilience-blind-v2-score.json

$env:HF_HUB_OFFLINE = '1'
$captures = @()
foreach ($family in @('specimen-courier-operations', 'equipment-access-planning', 'provider-enrollment-audits', 'clinical-education-logistics')) {
    $output = "reports/repro-resilience-v2-audio-$family.json"
    uv run --with faster-whisper==1.2.1 --with webrtcvad-wheels==2.0.14 python scripts/recruiter_release_audio.py --fixture-root $blind --scenario $family --rounds 2 --model tiny.en --beam-size 3 --short-window-seconds 12 --silence-ms 140 --minimum-speech-dbfs -58 --speculation-ms 20 --vad-mode 2 --frame-ms 10 --cpu-threads 8 --continue-after-pause --numbered-turns --recover-session --display-deadline-ms 2500 --preserve-physical-pages --output $output
    $captures += @('--capture', $output)
}
uv run --no-sync python scripts/recruiter_release_score.py @captures --audio-fixture $blind --rubrics $rubrics --brevity-separate --output reports/repro-resilience-v2-audio-score.json
uv run --with faster-whisper==1.2.1 --with webrtcvad-wheels==2.0.14 python scripts/recruiter_live_resilience_delivery_probe.py --output reports/repro-resilience-delivery-faults.json
```

For the pay-safeguard candidate, set `$blind` and `$rubrics` to the corresponding `blind-v3` directories. Keep the audio settings above and replay `billing-escalation-services`, `surgical-supply-readiness`, `medication-access-queue`, and `home-visit-roster`. To reproduce the isolated dropped-digit regression, use the same audio command on `blind-v2`, select `equipment-access-planning`, and add `--turn 6 --turn 8 --turn 9`.

### Split-amount candidate

Use the same runtime, source revision and reference audio settings for the isolated regression and the fresh validation. Run the real-upstream captures sequentially. The reference runner is the speech-end-to-display boundary. The dense capture uses a synchronous HTTP replay and adds the original pre-call and post-call checks.

```powershell
$env:HF_HUB_OFFLINE = '1'
$audio = @('--rounds', '2', '--model', 'tiny.en', '--beam-size', '3', '--short-window-seconds', '12', '--silence-ms', '140', '--minimum-speech-dbfs', '-58', '--speculation-ms', '20', '--vad-mode', '2', '--frame-ms', '10', '--cpu-threads', '8', '--continue-after-pause', '--numbered-turns', '--recover-session', '--display-deadline-ms', '2500', '--preserve-physical-pages')
uv run --with faster-whisper==1.2.1 --with webrtcvad-wheels==2.0.14 python scripts/recruiter_release_audio.py --fixture-root tests/fixtures/inputs/recruiter-live-resilience/blind-v3 --scenario surgical-supply-readiness --turn 6 --turn 7 --turn 8 --turn 9 @audio --output reports/repro-split-pay-audio.json

$blind = 'tests/fixtures/inputs/recruiter-live-resilience/blind-v4'
$rubrics = 'tests/fixtures/recruiter-live-resilience/blind-v4'
uv run --no-sync python scripts/recruiter_live_resilience_capture.py --manifest "$blind/packets.json" --rounds 2 --recover-session --output reports/repro-resilience-v4-raw.json
uv run --no-sync python scripts/recruiter_live_resilience_score.py --capture reports/repro-resilience-v4-raw.json --manifest "$blind/packets.json" --answer-key "$rubrics/answer-key.json" --output reports/repro-resilience-v4-score.json

$captures = @()
foreach ($family in @('research-site-onboarding', 'health-records-amendments', 'vendor-invoice-reconciliation', 'infusion-capacity-coordination')) {
    $output = "reports/repro-resilience-v4-audio-$family.json"
    uv run --with faster-whisper==1.2.1 --with webrtcvad-wheels==2.0.14 python scripts/recruiter_release_audio.py --fixture-root $blind --scenario $family @audio --output $output
    $captures += @('--capture', $output)
}
uv run --no-sync python scripts/recruiter_release_score.py @captures --audio-fixture $blind --rubrics $rubrics --brevity-separate --output reports/repro-resilience-v4-audio-score.json
uv run --no-sync python scripts/recruiter_release_capture.py --existing-workflow --rounds 2 --preserve-physical-pages --numbered-turns --output reports/repro-resilience-v4-dense-raw.json
uv run --no-sync python scripts/recruiter_live_resilience_score.py --capture reports/repro-resilience-v4-dense-raw.json --fixtures tests/fixtures/inputs/recruiter-benchmark --output reports/repro-resilience-v4-dense-score.json
```

### Encoder-window calibration

Use the existing fixed 12-second window as the control. The offline probe reuses each synthesized utterance across encoder windows. It records decode latency and transcript differences. Run it after live timing captures finish to avoid competing with their ASR workers.

```powershell
$env:HF_HUB_OFFLINE = '1'
uv run --with faster-whisper==1.2.1 --with webrtcvad-wheels==2.0.14 python scripts/recruiter_live_resilience_asr_probe.py --fixtures tests/fixtures/inputs/recruiter-live-resilience/blind-v4 --families research-site-onboarding health-records-amendments vendor-invoice-reconciliation infusion-capacity-coordination --output reports/repro-resilience-asr-window-probe.json
uv run --with faster-whisper==1.2.1 --with webrtcvad-wheels==2.0.14 python scripts/recruiter_live_resilience_asr_probe.py --fixtures tests/fixtures/inputs/recruiter-live-resilience/blind-v3 --families surgical-supply-readiness --output reports/repro-resilience-asr-pay-probe.json
```
