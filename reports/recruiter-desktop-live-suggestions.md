# Desktop recruiter live-suggestion replay

The replay opened the built WPF recruiter window with eight prepared synthetic
cases and used its normal Start Call handler, transcription helper, transcript
assembler, inference client, and suggestion display. The fixture fed both audio
sources at the capture queues. MedFlow received the actual transcript that
Whisper produced, with no transcript correction before dispatch.

The audio included three deliberate recruiter-side policy substitutions, including
an incorrect pay ceiling and interviewer title. Whisper also decoded “routed”
as “rooted,” dropped question punctuation, and changed a spoken reference name
and email address. The actual requests and displayed suggestions were captured
for grading against the existing case keys.

| Measure | Result |
| --- | --- |
| Suggestion accuracy | 37/40 (92.5%) |
| Desktop server RTT under 1.2 s | 40/40 |
| Desktop server RTT median / p95 / maximum | 0.85 s / 1.03 s / 1.11 s |
| Measured MedFlow HTTP boundary maximum | 1.104 s |
| Critical prohibited claims | 0 |

The 38 intended candidate turns generated 40 requests. Two candidate utterances
split across speech pauses and produced extra suggestions. One repeated the
interview invitation, and the other advanced the playbook twice. The third miss
occurred when the candidate said they could only start at seven and the
suggestion asked again what time worked. The latency gate passed. The accuracy
gate of more than 95% failed when extra suggestions were counted.

[Replay command](../README.md#replay-audio-through-live-suggestions)
