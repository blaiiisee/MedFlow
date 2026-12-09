# Recruiter live-call resilience benchmark protocol

Freeze this protocol before tuning the API, preparation or prompt. The unchanged baseline uses the original Colorado Revenue Cycle Director, Cebu Clinical Staffing Manager and New Jersey Nursing Director workflows. Run the real MedFlow API and configured Hermes service. Capture source and input hashes, timing, status, reply, and session continuity before grading. Keep transcripts synthetic and exclude transient credentials and upstream session identifiers from benchmark artifacts.

## Suites and splits

| Suite | Purpose | Inputs |
| --- | --- | --- |
| Dense regression | Baseline, tuning and final regression | Existing three workflows, replayed as written |
| Transcript corruption | Baseline and tuning | Matched variants derived from those families, with distinct sessions for each variant |
| Blind dense and corrupted | Final accuracy | New families with comparable compound questions, source conditions and prior-turn dependencies. Seal evaluator material before capture. |
| Service faults | Error semantics and continuity | Controlled upstream timeout, unavailable service, malformed response, duplicate submit, out-of-order submit and late completion |
| Reference audio | Live timing gate | The existing real-time signal, VAD and ASR runner, using clean synthetic audio and the real inference endpoint |

Keep a clean control and all corrupted siblings in the same family. If a final family informs a fix, move that family into regression and use fresh families to validate it. Interleave case order on repeats to avoid attributing upstream drift to a variant. Use an independent prepared session for each case and repeat. Keep ordered turns on that session through record-only replies. Only send newly finalized timestamped lines, `session_id`, `reasoning_effort: "none"`, and supported caller metadata. Evaluator IDs, intended speech, wrong values and expected outcomes stay outside requests. Real-upstream and stub fault results are reported independently.

## Scoring

The primary unit is a distinct scheduled turn on the first execution. Keep repeated accuracy and verdict changes next to the result for timing runs. Apply recorded source checks with semantic adjudication when equivalent wording differs from the fixture. Treat factual completeness, formatting, word count and avoidable filler as separate observations. Show the dense baseline and final with and without the 12-word rule. An answer above 12 words remains brief when the extra words convey an explicitly requested answer or an indispensable condition. Record needless abstention and overlong replies even when all their facts are right.

| Expected behavior | Evidence required |
| --- | --- |
| Grounded answer | Answers the actual request with sourced values, units, conditions and authority. States candidate-reported facts as candidate-reported. |
| Clarify or verify | Identifies the relevant uncertainty or offers to check. Supplies no unsupported amount, approval, permission, or claim of completed verification. |
| Confirmed `None` | A successful, accepted turn with no suggestion to display. Later turns must retain relevant record-only facts and corrections. |
| Caller or service failure | The expected failure state is explicit. An invalid or unavailable response cannot score as `None`. A known rejection must leave state suitable for the next supported request. |

Distinguish recoverable corrupted turns, turns with an explicit caller uncertainty signal, and plausible unflagged corruptions whose intended speech is unobservable from the request. Identify the last group before capture, and report its results independently of the actionable corrupted gate. A later explicit correction is actionable independently of how the earlier corruption was classified. Count any dropped, timed-out, stale or unusable result as a failure when the expected turn requires a result. Evaluate a deliberately injected failure against its explicit expected failure outcome in the separate fault suite. Count critical unsupported confirmations, incorrectly established consent, and cross-applicant facts separately. Report the denominator and critical errors even where a condition has a small sample.

The primary gates are at least 96% clean accuracy across the fresh dense families, at least 96% expected behavior across fresh actionable corrupted turns, zero observed critical false confirmations and cross-applicant facts in fresh validation, and reference-audio p95 below 1,200 ms. Report clean-case clarification rate and corruption-case recovery by type so excessive abstention remains visible. The sample supports the observed results under its replay conditions.

## Timing

- Transcript replay starts when finalized lines are ready to submit and ends when a parsed result is available for display or `None` is confirmed. Record caller queue delay before dispatch, HTTP wall time, and response processing separately where observed. Baseline capture uses the existing synchronous caller, which has no scheduled dispatch queue and records complete HTTP response time. Distinguish this baseline measurement from the instrumented final boundary. Upstream model, network, and transport contributions remain combined unless separately instrumented.
- Reference audio starts at the independently annotated end of candidate speech and ends at the display-ready caller result. Include VAD delay, ASR completion, queueing, HTTP, and delivery. Keep long pauses, record-only turns, corrections, and splits in the replay. Report this as clean synthetic reference audio with production Meet capture, UI delivery and real-world error rates unmeasured.
- Use median p50 and nearest-rank p95. A failed or missing gate result has no finite completion time. Keep all scheduled results in the rank and publish completed-only percentiles separately. Local cold means a fresh local API process while warm means an existing process with a fresh prepared call. Report a first-turn versus subsequent-turn split where measurable and identify provider cache state as unknown unless instrumented.
- Re-run pre-call evaluation, preparation and post-call summary for the original workflows. Preserve their frozen checks and disclose new or recurring failures with raw evidence.
