# MedFlow backend

The [GPU document extraction runbook](ocr/README.md) covers the inference workstation, the browser upload tester, benchmarks, and the office backend's `POST /recruitment/documents/context` integration.

A local FastAPI backend for testing recruiting preparedness and live-call
suggestions with synthetic documents and transcripts. The WebSocket also has
an offline demo mode.

Use the `/recruitment` routes for new recruitment integrations. The previous
unprefixed recruitment URLs still work for existing clients and are hidden
from Swagger. `POST /hermes` and `GET /healthz` are shared endpoints.

## Setup on Windows

Open PowerShell in this directory. Install `uv` if it is not already available,
then create the managed environment:

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
$env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
uv sync --dev
```

Start the development server:

```powershell
uv run uvicorn medflow.main:app --host 127.0.0.1 --port 8000 --reload
```

The server is available only on the local machine. In another PowerShell
window, verify its health:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/healthz | ConvertTo-Json -Compress
```

Expected output:

```text
{"status":"ok"}
```

## Live Windows audio transcription

With the Windows x64 whisper.cpp tools in `%LOCALAPPDATA%\MedFlow\whisper.cpp`
and `ggml-base.en-q8_0.bin` in its `models` folder, run from the MedFlow directory.

```powershell
uv run --extra windows-audio medflow-transcribe
```

Play a synthetic speech clip through the default Windows output. The tool captures
everything sent to that output via WASAPI loopback, including notifications and
other apps. Use headphones during a two-input test to keep playback out of the
microphone. Press **Ctrl+C** to stop.

```powershell
uv run --extra windows-audio medflow-transcribe --source both
uv run --extra windows-audio medflow-transcribe --list-devices
uv run --extra windows-audio medflow-transcribe --source both --system-device 12 --mic-device 7
```

Use the actual device indices from `--list-devices` if the call plays through a
different output or the microphone uses a different input. `--source mic` is
also available. The tool loads whisper.cpp once and uses voice activity detection
on each input. By default, it finalizes after 380 ms of microphone silence
or 480 ms of system-audio silence. The decoder sizes its encoder context to
the buffered clip and includes trailing context.
Override both pauses with `--silence-ms`, or opt into partial previews with
`--partial-ms 1000`. Very long utterances are split at about 20 seconds.

The desktop recruiter workflow launches the helper with
`--profile staffing-balanced`. That profile applies the recruiting vocabulary
to both sources, with a 370 ms mic pause, a 300 ms system-audio pause, and up to
eight decoder threads. The standalone command also accepts this profile.
The desktop can start decoding playback audio after 120 ms of VAD silence.
It publishes the result only after the pause commits and reuses the early
decode only when its audio exactly matches the finalized segment.

The microphone has a separate level floor of `-42` dBFS to reject quiet headset
bleed. If playback still triggers the microphone, try `--mic-min-dbfs -38`.
If your own soft speech gets cut off, try `--mic-min-dbfs -46`. This setting applies
only to the microphone and does not cancel playback that is loud enough to pass it.

To try the recruiter profile, run
`medflow-transcribe --profile staffing-mvp --source both --json-lines`.
It defaults to `ggml-small-q5_1.bin` and manages its own microphone threshold
and pause settings. Omit `--silence-ms` and `--mic-min-dbfs` with this profile.

Use `--model` and `--whisper-server` for custom install paths. The default
model is English-only. Use a multilingual model with `--language auto` or a
specific language code for other languages. The helper sends in-memory audio to a
whisper.cpp process bound to localhost. It prints to the terminal without
writing recordings or transcript files. This standalone test does not call the
MedFlow suggestion endpoints.

### Benchmark both transcription paths

The benchmark synthesizes both speakers and feeds native-rate PCM into the
same capture queues, resampler, voice detector, and decoder used by the Windows
helper. The microphone mix includes quiet speech, background noise, reflections,
and playback bleed. System audio includes reduced bandwidth, noise, and a tone.
It measures dialogue-end to final transcript, including endpoint and decoder
queue time, and reports word error rate and missed, split, merged, or extra lines.

```powershell
$benchmark = Join-Path $env:TEMP ('medflow-asr-' + [guid]::NewGuid() + '.json')
uv run --extra windows-audio python scripts/benchmark_whisper_audio.py --suite validation --realtime --output $benchmark baseline production
```

[Before-and-after benchmark results](reports/whisper-cpp-audio-tuning.md)

To verify the staffing profile through the desktop process launcher and
transcript assembler, run the synthetic frontend replay with a .NET 10 SDK
and the desktop project's path. The replay injects PCM at the capture queues.

```powershell
$frontend = '../MedFlow Frontend/MedFlow.Desktop'
$benchmark = Join-Path $env:TEMP ('medflow-frontend-' + [guid]::NewGuid() + '.json')
uv run --extra windows-audio python scripts/benchmark_staffing_frontend.py --frontend $frontend --output $benchmark
```

### Replay audio through live suggestions

The desktop suggestion replay opens the built WPF recruiter window with a
prepared synthetic case. It feeds audio into both capture queues and lets the
window send Whisper's decoded transcript through its normal inference client
to MedFlow and Hermes. The capture records the displayed suggestion, the
desktop's round trip, and the exact request received by the server. Selected
synthetic recruiter lines contain incorrect terms to exercise source conflicts.

```powershell
$desktop = '../MedFlow Frontend/MedFlow.Desktop/bin/Release/net10.0-windows10.0.19041.0/MedFlow.Desktop.dll'
$results = Join-Path $env:TEMP ('medflow-live-' + [guid]::NewGuid() + '.json')
uv run --extra windows-audio python scripts/benchmark_desktop_live_suggestions.py --desktop $desktop --output $results
```

### Replay the complete desktop recruiter workflow

Build the desktop release with the .NET 10 SDK. With MedFlow's configured
Hermes service, the Windows audio extra, the local Whisper model, and Poppler
on PATH, run:

```powershell
$desktop = '../MedFlow Frontend/MedFlow.Desktop/bin/Release/net10.0-windows10.0.19041.0/MedFlow.Desktop.dll'
$results = Join-Path $env:TEMP ('medflow-recruiter-workflow-' + [guid]::NewGuid() + '.json')
uv run --no-sync --extra windows-audio --with reportlab --with pillow --with rapidocr-onnxruntime python scripts/benchmark_desktop_recruiter_workflow.py --desktop $desktop --paddle-url http://192.168.1.95:8001 --output $results
```

The runner uploads synthetic PDFs, sends synthetic audio into both capture
queues, and exercises the normal desktop controls through the editable
handoff. It records the PaddleOCR health and scanned-upload probe and uses
loopback RapidOCR and Poppler if that service is unavailable. Use
`--case imaging-access`, `--case sterile-processing`, or `--case infusion-support`
with a fresh output file to reproduce an individual case. The JSON contains
the per-turn evidence and explicit release gates. The runner finishes writing
the file even when a release gate fails. It uses the desktop clipboard for one
edited-copy check and restores the previous contents.

## Send a prompt to Hermes Agent

Start MedFlow with `HERMES_API_URL` and `HERMES_API_KEY` in its environment or
in the project's ignored `.env` file. `HERMES_API_URL` accepts the Hermes
server URL with or without `/v1`. `HERMES_MODEL` defaults to `hermes-agent`.
Hermes selects the underlying model on the inference server.

Open [MedFlow API docs](http://127.0.0.1:8000/docs), expand `POST /hermes`, and
choose **Try it out**. Omit `session_id` to start a new conversation.

```json
{"prompt":"Give me one follow-up question for a mock billing call."}
```

The response is JSON with `reply` and `session_id` fields. Copy the returned
`session_id` into the next request so Hermes can use the prior turns.

```json
{"prompt":"Make that question more specific.","session_id":"379b7d80a7b646398a1f64f04c6fb0c9"}
```

Optionally set `reasoning_effort` on each request. The effective effort depends
on the model and provider. Omitting the field uses Hermes' default.

Hermes stores the conversation history on its server. Use synthetic prompts
for this endpoint.

## Prepare a recruiting call

In the API docs, send the text of the three synthetic documents in
`job_listing`, `recruitment_flow`, and `resume`. Both pre-call endpoints take
this body.

For PDF inputs, preserve the physical page numbers in the text you paste into
Swagger. The extractor below requires Poppler's `pdftotext`. It labels pages
and identifies pages without native text so the preparedness result can flag
unavailable evidence.

```powershell
uv run python -c "from pathlib import Path; from medflow.document_text import extract_pdf_pages; print(extract_pdf_pages(Path('public/job-listing-sample.pdf'), 'Job Listing'))"
```

Use `Resume` or `Recruitment Flow` as the label for those PDFs. Send an empty
string for a missing document.

- `POST /recruitment/prepare-ai-tool` initializes a fresh Hermes session directly from
  the three documents. It returns `session_id` in the body and
  `X-Hermes-Session-Id` in the response headers. Live inference can begin as
  soon as this request completes.
- `POST /recruitment/evaluate-preparedness` independently returns `rating`, `notes`, and
  a source-attributed `summary`. It also returns nullable `candidate_name`,
  `job_title`, and `facility_name` fields from the résumé and listing. Missing
  or ambiguous fields stay null. The recruiter can request the review before
  or after session initialization.

After the caller's VAD detects a candidate pause, send the new timestamped
transcript to `POST /recruitment/live-call/inference` once using the prepared session ID.
Include at least one candidate line. The backend accepts finalized text and
uses the [standard recruiter template](src/medflow/recruiter_prompt.md) for questions.
An objection can trigger a suggested follow-up even when the candidate speaks in a
statement. A completed screening answer can trigger the next applicable topic
from the uploaded Recruitment Flow.

```json
{
  "transcript": "[10:14:12] Recruiter: I have your target noted.\n[10:14:18] Candidate: Can the company make a pay exception?",
  "session_id": "PASTE_LIVE_SESSION_ID",
  "reasoning_effort": "none",
  "turn_id": 1
}
```

`reasoning_effort` defaults to `"none"`. The response contains `reply` and
`session_id`. Use the returned session ID for the next turn. A `reply` of
`"None"` means the turn added context and there is no suggestion to display.

Use consecutive `turn_id` values starting at 1 for ordered delivery. To retry a
turn, send the same number and unchanged content. When the caller detects a
material transcription ambiguity, set `transcript_uncertain` to `true` on the
numbered turn for candidate speech or `recruiter_transcript_uncertain` for
recruiter speech. Use both flags when both speakers are affected. Include these
flags when recovering previously accepted turns.

The Windows desktop also sends `prefer_document_answers: true` with numbered
turns. MedFlow can answer a narrow question from unambiguous document evidence
or record a turn without a suggestion. It holds bounded accepted context in
memory and supplies it to Hermes on the next turn that needs model inference.
The Windows audio helper emits speech-start events so the desktop can clear a
previous suggestion and discard replies that arrive after the conversation moves on.

A timeout can leave MedFlow unsure whether Hermes recorded a turn. The API
keeps that result separate from `"None"` and can return `409` on a later turn.
To recover, call `/recruitment/prepare-ai-tool` with the original documents and
`accepted_turns` in order. Each entry contains `transcript` and, when applicable,
`transcript_uncertain`. Include only turns that received a successful reply.
Start again at turn 1 on the replacement session.

Connect to `/recruitment/ws/live?session_id=<live-session-id>` using that header value.
Send a `remote` turn after the caller's VAD detects a candidate pause. Local
turns are buffered and included with the next remote turn. The WebSocket uses
`reasoning_effort: "none"` and emits `type`, `text`, and `source` when Hermes
returns a suggestion. A `None` reply produces no event. If Hermes fails to
return a valid suggestion, the WebSocket sends an
`inference_failed` error and stays open. Use synthetic data for the prepared
workflow because Hermes stores its sessions, including the transcript text it
receives. [Hermes session storage](https://github.com/NousResearch/hermes-agent/blob/main/website/docs/user-guide/sessions.md)

## Summarize a completed call

After hangup, send the complete finalized transcript, including closing remarks,
to `POST /recruitment/live-call/summary` in [Swagger UI](http://127.0.0.1:8000/docs).
The request takes only `transcript`, using timestamped `Recruiter` and
`Candidate` lines, up to 100,000 characters. Swagger includes a synthetic
example under **Try it out**.

The response contains `summary`, `key_facts`, `open_questions`, and
`action_items`, with transcript timestamps for each item. The desktop displays a quick summary paragraph
and plain-language bullets. The backend collapses repeated passages and marks
suspect dates and possible lost decimals before requesting a draft. When an
hourly rate is unclear, the brief adds a timestamped recruiter verification
question and replaces unsupported dollar figures with `[rate to verify]`.
Clear targets and schedule conditions remain visible. Review
details against the call before acting, especially permissions and numbers.
Generation targets 20 seconds with a shared 55-second deadline including
one validation retry. The desktop waits up to 58 seconds. The legacy
quote-based benchmark uses `?format=evidence` with its 29-second deadline. Use synthetic calls because Hermes persists session messages.

### Replay the three-stage recruiter workflow

Run the Colorado revenue cycle, Cebu staffing, and New Jersey Nursing Director
fixtures against the configured Hermes service.

```powershell
uv run python scripts/recruiter_workflow_benchmark.py --output reports/recruiter-workflow.json
```

The report includes HTTP medians and claim-level checks for the two summaries.
Live accuracy is scored per automatic transcript turn, including expected
`None` replies. The live timing starts when the finalized transcript is submitted.

## Try the offline WebSocket

Keep the server running, then run this in another PowerShell window:

```powershell
@'
import asyncio
import json
import websockets

async def main():
    async with websockets.connect("ws://127.0.0.1:8000/recruitment/ws/live") as websocket:
        await websocket.send(json.dumps({
            "speaker": "remote",
            "text": "Can you confirm the next steps?",
        }))
        print(await websocket.recv())

asyncio.run(main())
'@ | uv run python -
```

The deterministic mock classifies that question as an answer and prints:

```text
{"type":"answer","text":"Acknowledge the question, provide the relevant synthetic details, and confirm the next action.","source":"synthetic-playbook#answering-questions"}
```

Valid speakers are `local` and `remote`. A local turn is retained as
in-memory context for the connection but produces no message. Invalid input
returns an `invalid_message` error without closing the connection, allowing the
client to correct and retry. Transcript content is held only in per-connection
memory and is not logged by the application.

## Run tests

```powershell
uv run pytest
```

The four demo samples live in `public/`. Replay inputs and evaluation keys live
under `tests/fixtures/inputs/` and `tests/fixtures/`, respectively.

### Replay transcription errors on both sides

The synthetic suite covers answers, next playbook topics, objections,
clarifications, and turns that should remain silent. Each scenario includes a
spoken reference and a variant with plausible ASR substitutions, split turns, or
speaker-specific uncertainty. The evaluator requires more than 95% correct,
zero critical fact errors, and every measured server RTT below 1.2 s.

| Suite | Main cases |
| --- | --- |
| `v1` | Interview, compensation, credentialing, reference consent, and schedule errors |
| `v2-tenure-dates` | Résumé date conflicts, year substitutions, and misheard weekdays |
| `v3-scope-credentials` | Direct versus indirect reports, unlisted credentials, and transposed certificate IDs |
| `v4-numbers-authority` | Pay cadence, uncertain amounts, contribution, and decision ownership |
| `v5-context-recovery` | Ambiguous acknowledgments, split questions, uncertain corrections, and release authority |

Choose the suite below and grade it independently. Repeat the commands with
each suite name to exercise all four new sets.

```powershell
$suite = 'v2-tenure-dates'
$manifest = "tests/fixtures/inputs/recruiter-whisper-replay/$suite/packets.json"
$key = "tests/fixtures/recruiter-whisper-replay/$suite/answer-key.json"
$capture = Join-Path $env:TEMP ('medflow-live-' + [guid]::NewGuid() + '.json')
uv run --no-sync python scripts/recruiter_live_resilience_capture.py --manifest $manifest --output $capture --rounds 2 --recover-session
uv run --no-sync python scripts/recruiter_live_resilience_score.py --manifest $manifest --answer-key $key --capture $capture --output ($capture + '.score.json') --live-gate
```

For a replay using actual whisper.cpp output, generate a fresh manifest with
the Windows speech voices and the configured local whisper.cpp model. Pass the
decoded manifest to the same capture and score commands with the original
answer key. Decoding happens before the timed HTTP requests.

```powershell
$decoded = Join-Path $env:TEMP ('medflow-asr-' + [guid]::NewGuid() + '.json')
uv run --no-sync python scripts/recruiter_whisper_cpp_replay.py --manifest $manifest --output $decoded
```

To replay the synthetic recruiter screens through Hermes, install Poppler's
`pdftotext`, configure Hermes, and run:

```powershell
uv run python scripts/recruiter_benchmark.py --output (Join-Path $env:TEMP 'recruiter-replay.json')
```

To run just the New Jersey anesthesia screens, select both scenarios:

```powershell
uv run python scripts/recruiter_benchmark.py --scenario nj-crna --scenario nj-anesthesiologist --output (Join-Path $env:TEMP 'nj-anesthesia-replay.json')
```

## Run the Gemini smoke test

Set `GEMINI_API_KEY` in PowerShell or in the project's ignored `.env` file.
Run this command from the project root:

```powershell
uv run --dev python scripts/gemini_smoke.py
```

The script sends one synthetic prompt through the Gemini Interactions API with
`store=False` and prints the reply. It defaults to `gemini-4-hydrogen`. Set
`GEMINI_MODEL` to override it for the smoke test.

### Headset v3 model comparison

```powershell
uv run --locked --extra windows-audio python scripts/benchmark_whisper_context.py live-v3 --output reports/whisper-v3.json
```

Use a fresh report name. Close other playback, click **Start**, and follow the quiet, normal, softer and conversational calibration prompts. Read the 16 recruiter lines once. In review, listen back to individual mic takes and correct any differences between the script and what you said. **Confirm all as shown** accepts the current edit and the remaining displayed references. Pausing or repeating a line causes a baseline replay from accepted takes.

The first 12 exchanges screen fixed and calibrated thresholds, rolling noise estimates, gain, segmentation and vocabulary. Both installed English-decoding models run on CPU. The comparison covers all four Base and Small pairings. Three finalists replay the entire interview in real time, including four exchanges excluded from selection. Allow at least three times the interview duration after review, plus screening and startup time.

Select a dashboard row for per-turn diagnostics. The Markdown and JSON results include the original 12 and held-out scores. Ten correct original contexts is an improvement milestone. A recommendation requires all 16 contexts, accurate critical terms, clean speaker attribution and timing, at most 5% word error per channel and p95 at most one second overall and on held-out turns. The benchmark stores only settings, timings, metrics and fixed error categories. Changes apply only to this benchmark.

### Live Logi USB Headset benchmark

Run this command from the backend checkout with the built Windows desktop app, local .NET 10 SDK, Windows English speech voice and base.en-q8_0 model installed.

```powershell
uv run --locked --extra windows-audio python scripts/benchmark_whisper_context.py live-mic --output reports/whisper-live-mic.json
```

Use a fresh report filename. Close unrelated audio playback because the headset loopback captures the entire playback endpoint. Click **Start**, stay quiet for five seconds and read the calibration line. Read each of the 12 recruiter questions at your normal pace. The simulated candidate replies after 1.2 seconds of continuous quiet. Pause or repeat restarts the current line and triggers a fresh baseline replay using the accepted takes. **Stop** discards the session.

Review the wording you actually spoke and select **Compare settings**. The benchmark screens up to 144 combinations of microphone thresholds, silence durations, vocabulary and decoder noise suppression. The two highest-ranked alternatives replay in real time through the desktop and a local inference recorder. Keep the window open through comparison. Microphone and loopback audio, transcript text, corrections and request bodies stay in memory.

The Markdown summary shows errors by turn, calibration and the best measured settings. JSON includes the screening estimates and measured results. A correct request contains the complete new recruiter question, possibly across multiple timestamped lines, and exactly one candidate answer. The test checks critical terms, numbers, speaker labels, request order and session continuity. The p95 target is one second from the aligned end of the recorded candidate voice to local request arrival. Correlation and out-of-turn audio flags indicate possible leakage or background speech. The benchmark leaves workstation settings and production defaults untouched.

### Quick desktop Whisper context benchmark

Run a synthetic microphone and system-audio call at normal speed through the built Windows desktop app. A localhost recorder prepares a session and receives each actual inference request. Run from the backend checkout with the Windows audio extra, the local .NET 10 SDK, installed Windows English speech voices and the two whisper.cpp models.

```powershell
uv run --locked --extra windows-audio python scripts/benchmark_whisper_context.py quick --output reports/context-quick.json
uv run --locked --extra windows-audio python scripts/benchmark_whisper_context.py compare --output reports/context-compare.json
uv run --locked --extra windows-audio python scripts/benchmark_whisper_context.py validate --model small --output reports/context-heldout.json
```

Use a fresh output name each run. Quick plays one 90-second call, compare plays identical audio through base and small, and validate plays three held-out calls with the selected model. Pass `--desktop`, `--models` or `--dotnet` to select local installations. Try one benchmark-only override per quick run using `--prompt`, `--threads`, `--mic-ms`, `--system-ms`, `--speculate-ms`, `--context-padding-ms` or `--suppress-noise`.

The Markdown summary and JSON diagnostics cover per-channel word errors, turn boundaries, actual submitted context and speech-end-to-request latency. The scorer accepts normalized numeric forms and predefined equivalent wording. Each expected request must contain its new timestamped lines in order, retain the speaker and meaning, and use the prepared session and next turn number. Passing also requires at most 5% WER per speaker and p95 request arrival within one second. Exit code 1 indicates a failed gate. With 12 candidate turns, nearest-rank p95 equals the slowest request.
