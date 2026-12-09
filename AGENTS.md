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

Schedule inference once when the candidate stops speaking for the configured VAD silence interval. Candidate speech resuming before the interval expires resets the timer. The audio caller detects the pause and sends the finalized transcript to `POST /recruitment/live-call/inference`. Send the `session_id` from `POST /recruitment/prepare-ai-tool` or the last reply, `reasoning_effort` (defaults to `"none"`), and only new `transcript` text including a timestamped candidate line. Transcript lines use `[HH:MM:SS] Recruiter: ...` and `[HH:MM:SS] Candidate: ...`.

The server derives `{candidate_cue}` from the latest candidate line. An ellipsis gives `unfinished`, a question mark gives `question`, a direct instruction introduced by “please” gives `request`, and a standalone acknowledgment gives `acknowledgment`. Other turns use `unspecified` and get a shorter prompt focused on deciding whether a reply is needed. The builder puts new timestamped turns in `<transcript>`. Questions use the packaged [recruiter prompt](src/medflow/recruiter_prompt.md). Explicit requests get a short acknowledgment prompt. Unfinished turns and standalone acknowledgments are forwarded to Hermes for context and return `None` after Hermes accepts the turn. If Hermes returns `None` for a question, the API returns a brief offer to check.

Treat a trimmed reply of `None` as a successful turn with no suggestion to display. Continue the next request on the same session so Hermes can use the transcript turn later.
