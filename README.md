# MedFlow backend

A local FastAPI foundation for testing MedFlow's live-call workflow with
synthetic transcript text and deterministic suggestions. It does not require a
GPU, model download, API key, or network access after dependencies are
installed.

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

## Try the live WebSocket

Keep the server running, then run this in another PowerShell window:

```powershell
@'
import asyncio
import json
import websockets

async def main():
    async with websockets.connect("ws://127.0.0.1:8000/ws/live") as websocket:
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

The suggestion boundary in `medflow.suggestions` is ready for a future local
Ollama/Qwen implementation; the current implementation remains fully offline.

## Run the Gemini smoke test

Set `GEMINI_API_KEY` in PowerShell or in the project's ignored `.env` file.
Run this command from the project root:

```powershell
uv run --dev python scripts/gemini_smoke.py
```

The script sends one synthetic prompt through the Gemini Interactions API with
`store=False` and prints the reply. It defaults to `gemini-4-hydrogen`. Set
`GEMINI_MODEL` to override it for the smoke test.
