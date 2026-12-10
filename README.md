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
on each input. By default, it prints one final line after 500 ms of silence.
Tune the pause with `--silence-ms`, or opt into partial previews with
`--partial-ms 1000`. Very long utterances are split at about 20 seconds.

The microphone has a separate level floor of `-42` dBFS to reject quiet headset
bleed. If playback still triggers the microphone, try `--mic-min-dbfs -38`.
If your own soft speech gets cut off, try `--mic-min-dbfs -46`. This setting applies
only to the microphone and does not cancel playback that is loud enough to pass it.

Use `--model` and `--whisper-server` for custom install paths. The default
model is English-only. Use a multilingual model with `--language auto` or a
specific language code for other languages. The helper sends in-memory audio to a
whisper.cpp process bound to localhost. It prints to the terminal without
writing recordings or transcript files. This standalone test does not call the
MedFlow suggestion endpoints.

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
  a source-attributed `summary`. The recruiter can request it before or after
  session initialization.

After the caller's VAD detects a candidate pause, send the new timestamped
transcript to `POST /recruitment/live-call/inference` once using the prepared session ID.
Include at least one candidate line. The backend accepts finalized text and
builds the prompt from the [standard recruiter template](src/medflow/recruiter_prompt.md).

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
numbered turn. Such a detail stays provisional until confirmed or corrected.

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
`action_items`, with transcript timestamps for each item. The handoff keeps
amounts, deadlines, and conditions in the speakers' own words. MedFlow uses
fresh Hermes sessions to select and review evidence within a 29-second inference
deadline. Use synthetic calls because Hermes persists session messages.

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
