# Recruiter desktop workflow replay

December 11, 2026. Three frozen synthetic calls, 36 scored candidate turns, and one separate adaptive call ran through WPF, both capture queues, local whisper.cpp, MedFlow, and the configured Hermes service. PaddleOCR at `192.168.1.95:8001` returned HTTP 200 for health and for the scanned PDF probe. The scored sterile-processing packet used a rasterized job listing and passed the OCR evidence checks.

Both speakers’ complete closing remarks reached the summary endpoint once and in order in all three scored calls. The handoffs kept the recruiter’s link commitment, owner, deadline, and timestamp in all three. Every handoff omitted the candidate’s explicit acceptance and its evidence timestamp.

## Results

| Gate | Observed | Result |
| --- | --- | --- |
| OCR evidence | 9/9 checks, including the scanned listing | Pass |
| Preparedness accuracy ≥99% | 9/12 (75.0%). All three reviews omitted the résumé page citation for candidate experience. | Fail |
| Preparedness p95 <30 s | 10.68 s from Prepare to the preparedness HTTP response. Live-ready p95 was 11.78 s. OCR HTTP time ranged from 1.96 to 4.01 s. | Pass |
| Two-channel capture and one closing line per speaker | Both channels worked, with zero speaker swaps. Each candidate closing remark split into two lines. Every fragment reached the summary endpoint exactly once. | Fail on closing line count |
| Live suggestion accuracy ≥96% | 34/36 (94.4%). Imaging orientation appeared late. The sterile-processing employer-contact acknowledgment exceeded 12 words. | Fail |
| Live speech end to display or confirmed `None`, p95 <1.2 s | 36/36 results, 1.76 s p50 and 2.09 s p95 | Fail |
| Live display integrity | 28 prior suggestions stayed visible into the next candidate turn. One new suggestion arrived after the next turn began. Six displays came from unscored closing fragments, including three before the candidate finished the closing remark. No scored turn produced duplicate displays. | Fail |
| Zero critical live errors | Two extra closing suggestions introduced unsupported commitments. Imaging access promised to send the link immediately. Infusion support described the interview as already scheduled. | Fail |
| Closing handoff evidence and ≥99% accuracy | 45/57 checks (78.9%). All three missed the single-line candidate closing requirement, the corresponding line-order check, the summarized interview acceptance, and its citation. | Fail |
| Stop to editable draft, p95 <30 s | 3/3 drafts, 7.40 s p50 and 14.54 s p95 | Pass |
| Edited copy | Copied draft matched the edited text on imaging access | Pass |
| Adaptive suggestion use | The recruiter used the Google Meet suggestion. Whisper captured the spoken reply, and the next suggestion correctly conditioned sending the link on confirmed availability. At 13 words, it exceeded the 12-word limit. | Fail on brevity |

Live latency p95 by stage was 585 ms from speech end to VAD commit, 113 ms from commit to the helper’s final segment event, 1,395 ms for inference HTTP, and 9 ms from the relay response to desktop text update. Stage percentiles are calculated independently. The desktop replay observes WPF text updates at the UI boundary. It does not measure physical display refresh.

## Audio and closing details

| Channel | Word edits | Word error rate | Matched utterances | Missed | Split | Speaker swaps |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Recruiter microphone | 0/48 | 0.00% | 9/9 | 0 | 0 | 0 |
| Candidate playback | 3/267 | 1.12% | 39/39 | 0 | 3 | 0 |

No errors were detected in the tracked amounts, days, and credential codes. Stop was pressed 53–67 ms after the final spoken audio ended. Each final recruiter segment was flushed by Stop.

| Scenario | Candidate acceptance reached API | Recruiter commitment retained in handoff | Candidate acceptance retained |
| --- | --- | --- | --- |
| Imaging access | 21:52:56, followed by link request at 21:52:59 | Recruiter sends link by Friday, cited at 21:53:00 | No |
| Sterile processing | 21:54:26, followed by link request at 21:54:28 | Recruiter sends link by Tuesday, cited at 21:54:29 | No |
| Infusion support | 21:55:45, followed by link request at 21:55:47 | Recruiter sends link by Wednesday, cited at 21:55:49 | No |

Peak working set across the scored cases was 177.5 MiB for the desktop replay process and 73.7 MiB for the transcription helper. The local workstation uses Intel integrated graphics. Peak VRAM for remote PaddleOCR and Hermes was unavailable.

## Reproduce

See the [build and replay command](../README.md#replay-the-complete-desktop-recruiter-workflow). The backend checkout was `9966ffe480ac62b7b95597ab5b22fcdf0106e99e` with local changes. The desktop assembly SHA-256 was `5559a128a06b0824d422b40fdbe9cd30b2cf32929dd7032e4b944a64cb56cad7`. The [raw capture and scores](recruiter-desktop-workflow-paddle.json) include worktree and fixture hashes, OCR responses, per-turn timing and transcripts, actual displayed suggestions, the Stop event, summary input and output, and clipboard verification. The replay exercises the capture queues through the desktop. Physical audio routing and Google Meet transport remain outside this test.

- Reproduce prepared-review citation, closing splits, omissions, and stale displays with any scored `--case`. Inspect `preparation.checks`, `handoff.closing`, `handoff.checks`, and `live[].stale_carried`.
- Reproduce the late orientation reply and immediate-send promise with `--case imaging-access`. Inspect live key `orientation` and the candidate link request in `unmatched_displays`. The adaptive branch also runs with this command.
- Reproduce the long permission reply with `--case sterile-processing`, live key `permission`. Reproduce the unsupported scheduled interview with `--case infusion-support`, candidate link request in `unmatched_displays`.
- To regrade the recorded observations without another call, run `uv run --no-sync --extra windows-audio python scripts/recruiter_desktop_score.py reports/recruiter-desktop-workflow-paddle.json`.
