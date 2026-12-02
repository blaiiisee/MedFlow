# MedFlow

MedFlow is an AI assistant designed to meet HIPAA requirements and support billers and recruiters at Xenon Health and Level Permanent Healthcare Recruiters during calls. It also supports business development associates at Xenon Health and Level Permanent Healthcare Placement when they call relevant facilities.

Billers and business development associates use RingCentral for calls. Recruiters use Google Meet for interviews.

Before a call, the user uploads relevant documents. MedFlow reviews the materials and provides a preparedness rating and review.

Live-call assistance is MedFlow’s primary feature. It listens to both sides of the call and suggests the next topic to discuss or an answer to a question from the other participant. It draws on the uploaded documents, predefined information from company data, or an internet search skill.

## Proof-of-concept stack

The recommended POC runs locally on a Windows workstation with 16 GB of VRAM and 32 GB of RAM. Use synthetic calls and documents for initial testing, and keep call audio and transcripts in memory by default.

- **Audio capture** — Use a Windows helper to capture microphone and WASAPI process-loopback audio as separate streams. Verify both sides with the RingCentral client and the browser running Google Meet.
- **Backend and transcription** — Use Python and FastAPI. Start with the multilingual `small` model in `faster-whisper` with INT8 on a supported NVIDIA GPU. Evaluate `whisper.cpp` with Vulkan for AMD.
- **Live suggestions** — Use Ollama with Qwen3.5 9B to generate short, source-cited answers or next topics. Stream suggestions over WebSockets to a React and TypeScript side panel.
- **Document preparation** — Extract PDF and DOCX text with `pypdf` and `python-docx`. Index uploads and company playbooks in SQLite FTS5 with page or section references. Use role-specific checklists for preparedness ratings and missing items. Limit optional web search to public queries.
- **Benchmark** — Compare local suggestions with Gemini 3.5 Flash using synthetic inputs. Measure two-sided capture quality, source accuracy, end-of-question to suggestion latency, and peak VRAM. Use four seconds at the 95th percentile as an initial latency target and evaluate Qwen3.5 4B if the 9B model misses it.

## Standard live-call recruiter prompt

Use the session ID from `POST /prepare-ai-tool` on every `POST /live-call/inference` request and set `reasoning_effort` to `"none"`. Set `{trigger}` to `automatic` for a VAD-triggered turn or `manual` for an explicit recruiter request. For automatic turns set `{candidate_cue}` to `unfinished` if the latest candidate line ends in an ellipsis, `question` if it ends in a question mark, or `unspecified` otherwise. Use `unspecified` for manual requests. Append the same two input blocks to each request. Put only new timestamped turns in `<transcript>` and the manual instruction in `<recruiter_request>`. Use `(No new transcript.)` or `(No manual request.)` for an empty block. Transcript lines use `[HH:MM:SS] Recruiter: ...` and `[HH:MM:SS] Candidate: ...`.

```text
Trigger {trigger}. Candidate cue {candidate_cue}. Use only the prepared documents and call history. No tools.

For automatic requests, an unfinished cue records the turn and returns exactly None. A question cue calls for an answer to the final candidate question. With an unspecified cue, answer a clear request and return exactly None for acknowledgments, evidence alone, or unfinished speech. For manual requests, follow <recruiter_request>.

Give one direct recruiter sentence that answers all parts. Aim for about 12 words, with room for necessary facts. Name the status or proof required to interview and the certification deadline when asked. Preserve the full deadline, including its starting event such as hire or checklist receipt. Give exact onsite days and recurrence, benefit dates and conditions, and the next interview's stage, duration, and platform. Use compact exact pay ranges with k on both amounts for whole thousands. For pending exceptions, say you'll check with the named owner. Offer to check unknown facts. Use the candidate's latest statement. Example records describe other applicants. Return only the sentence or None.
```

Treat a trimmed reply of `None` as a successful turn with no suggestion to display. Continue the next request on the same session so Hermes can use the transcript turn later.
