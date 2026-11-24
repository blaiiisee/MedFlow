"""FastAPI entry point for the MedFlow backend."""

import os
from typing import Any, cast

import httpx2
from dotenv import dotenv_values
from fastapi import FastAPI, HTTPException, WebSocket
from fastapi.responses import PlainTextResponse
from google import genai
from google.genai._interactions import APIError as InteractionsAPIError
from google.genai.errors import APIError
from pydantic import ValidationError
from starlette.websockets import WebSocketDisconnect

from medflow.models import GeminiPrompt, TranscriptTurn
from medflow.suggestions import SuggestionGenerator, SyntheticSuggestionGenerator

app = FastAPI(title="MedFlow", version="0.1.0")
app.state.suggestion_generator = SyntheticSuggestionGenerator()


@app.get("/healthz")
async def healthcheck() -> dict[str, str]:
    """Report whether the API process is available."""

    return {"status": "ok"}


@app.post("/gemini", response_class=PlainTextResponse)
def ask_gemini(request: GeminiPrompt) -> str:
    """Send a synthetic prompt to Gemini 3.6 Flash and return its reply as text."""

    api_key = (os.getenv("GEMINI_API_KEY") or "").strip()
    if not api_key:
        api_key = (dotenv_values(".env").get("GEMINI_API_KEY") or "").strip()
    if not api_key:
        raise HTTPException(status_code=503, detail="GEMINI_API_KEY is not configured.")

    try:
        with genai.Client(
            api_key=api_key,
            http_options=genai.types.HttpOptions(
                timeout=30_000,
                retry_options=genai.types.HttpRetryOptions(attempts=1),
            ),
        ) as client:
            interaction = client.interactions.create(
                model="gemini-3.6-flash",
                input=request.prompt,
                store=False,
            )
    except httpx2.TimeoutException:
        raise HTTPException(status_code=504, detail="Gemini timed out.") from None
    except (InteractionsAPIError, APIError) as error:
        upstream_status = (
            error.status_code if isinstance(error, InteractionsAPIError) else error.code
        )
        detail = (
            f"Gemini returned HTTP {upstream_status}."
            if upstream_status is not None
            else "Gemini could not complete the request."
        )
        raise HTTPException(status_code=502, detail=detail) from None
    except httpx2.RequestError:
        raise HTTPException(status_code=502, detail="Could not reach Gemini.") from None

    if not interaction.output_text:
        raise HTTPException(status_code=502, detail="Gemini returned no text.")
    return interaction.output_text


def _validation_issues(error: ValidationError) -> list[dict[str, Any]]:
    """Return useful validation details without echoing transcript text."""

    return [
        {
            "location": list(issue["loc"]),
            "message": issue["msg"],
            "type": issue["type"],
        }
        for issue in error.errors(include_input=False, include_url=False)
    ]


async def _send_invalid_message(
    websocket: WebSocket,
    message: str,
    details: list[dict[str, Any]] | None = None,
) -> None:
    await websocket.send_json(
        {
            "type": "error",
            "error": {
                "code": "invalid_message",
                "message": message,
                "details": details or [],
            },
        }
    )


@app.websocket("/ws/live")
async def live_assistance(websocket: WebSocket) -> None:
    """Accept transcript turns and suggest responses to the remote speaker."""

    await websocket.accept()
    transcript: list[TranscriptTurn] = []
    generator = cast(
        SuggestionGenerator,
        websocket.app.state.suggestion_generator,
    )

    try:
        while True:
            message = await websocket.receive()
            if message["type"] == "websocket.disconnect":
                break

            raw_text = message.get("text")
            if raw_text is None:
                await _send_invalid_message(
                    websocket,
                    "Expected a JSON object in a text WebSocket message.",
                )
                continue

            try:
                turn = TranscriptTurn.model_validate_json(raw_text)
            except ValidationError as error:
                await _send_invalid_message(
                    websocket,
                    "Message must contain a valid speaker and non-empty text.",
                    _validation_issues(error),
                )
                continue

            transcript.append(turn)
            if turn.speaker == "remote":
                suggestion = await generator.generate(turn, tuple(transcript))
                await websocket.send_json(suggestion.model_dump())
    except WebSocketDisconnect:
        return
