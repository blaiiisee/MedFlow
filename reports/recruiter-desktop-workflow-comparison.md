# Recruiter replay gate fixes

The final Windows release build passed all 15 replay gates on December 11, 2026. The rerun used the same three scored scenarios, 36 candidate turns, and separate adaptive call as the baseline. PDF hashes and audio reference annotations matched. PaddleOCR at `192.168.1.95:8001` passed both health and scanned-upload checks.

| Measure | Baseline | Final release rerun |
| --- | ---: | ---: |
| Live suggestion accuracy | 34/36 (94.4%) | **36/36 (100%)** |
| Speech end to displayed suggestion or confirmed `None`, p50 / p95 | 1.76 s / 2.09 s | **0.72 s / 0.78 s** |
| Stale displays carried into the next turn | 28 | **0** |
| Late / premature / unmatched displays | 1 / 3 / 6 | **0 / 0 / 0** |
| Critical unsupported live suggestions | 2 | **0** |
| Preparedness evidence accuracy | 9/12 | **12/12** |
| Preparedness p95 | 10.68 s | **7.56 s** |
| Recruiter microphone / candidate playback word error rate | 0.00% / 1.12% | 0.00% / 1.12% |
| Candidate closing remarks split across transcript lines | 3/3 | **0/3** |
| Candidate acceptance retained and timestamped in handoff | 0/3 | **3/3** |
| Handoff evidence checks | 45/57 | **60/60** |
| Stop to editable draft, p95 | 14.54 s | **6.34 s** |
| Adaptive suggestion use | Follow-up exceeded the 12-word limit | **Passed** |

All three final handoffs kept the recruiter’s commitment, owner, deadline, and evidence timestamp alongside the candidate’s acceptance. Both closing lines reached the summary endpoint once and in order in each call. The edited clipboard check passed.

## Changes behind the result

- Handoffs now retain and cite explicit interview acceptance. A later withdrawal removes it. The desktop joins an acceptance with its adjacent link request when the recruiter has not intervened.
- The transcription helper reports speech starts. The desktop clears the visible suggestion at that boundary and suppresses an in-flight reply if the conversation has moved on.
- Recognized, unambiguous questions can use document terms or the candidate’s latest reliable statement directly. MedFlow supplies deferred context when a later turn needs Hermes. The measured latency applies to this replay’s turn mix. Open-ended Hermes response latency remains unmeasured by the fast-path result.
- Preparedness reviews cite the résumé page when their candidate evidence matches a passage on that page. Link handling keeps documented availability conditions and avoids unsupported send times or scheduling claims.

## Verification

The .NET release build succeeded with zero warnings, and 145 backend tests passed. The final desktop assembly SHA-256 was `aad5b155f8dc533c29e2e942fd67c04cba35ba8c8af2bfc8a3df592794ffa97a`. The replay uses simulated Windows capture queues. Physical audio routing and Google Meet transport were outside its scope.

[Baseline report](recruiter-desktop-workflow.md) · [Baseline evidence](recruiter-desktop-workflow-paddle.json) · [Final replay evidence](recruiter-desktop-workflow-fixed.json) · [Repeatable command](../README.md#replay-the-complete-desktop-recruiter-workflow)
