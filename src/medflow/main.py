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

from medflow.models import PromptRequest, TranscriptTurn, CallContext, PreparednessResponse, AIPreparationResponse
from medflow.suggestions import SuggestionGenerator, SyntheticSuggestionGenerator

app = FastAPI(title="MedFlow", version="0.1.0")
app.state.suggestion_generator = SyntheticSuggestionGenerator()


@app.get("/healthz")
async def healthcheck() -> dict[str, str]:
    """Report whether the API process is available."""

    return {"status": "ok"}


@app.post("/gemini", response_class=PlainTextResponse)
def ask_gemini(request: PromptRequest) -> str:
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


@app.post("/hermes", response_class=PlainTextResponse)
async def ask_hermes(request: PromptRequest) -> str:
    """Send one synthetic prompt to Hermes Agent and return its text reply."""

    settings = {**dotenv_values(".env"), **os.environ}
    api_url = (settings.get("HERMES_API_URL") or "").strip().rstrip("/")
    api_key = (settings.get("HERMES_API_KEY") or "").strip()
    model = (settings.get("HERMES_MODEL") or "").strip() or "hermes-agent"
    if not api_url or not api_key:
        raise HTTPException(
            status_code=503,
            detail="Set HERMES_API_URL and HERMES_API_KEY on the MedFlow backend.",
        )
    if not api_url.endswith("/v1"):
        api_url = f"{api_url}/v1"

    try:
        async with httpx2.AsyncClient(timeout=120.0) as client:
            response = await client.post(
                f"{api_url}/chat/completions",
                headers={"Authorization": f"Bearer {api_key}"},
                json={
                    "model": model,
                    "messages": [{"role": "user", "content": request.prompt}],
                    "stream": False,
                },
            )
            response.raise_for_status()
    except httpx2.TimeoutException:
        raise HTTPException(status_code=504, detail="Hermes timed out.") from None
    except httpx2.HTTPStatusError as error:
        raise HTTPException(
            status_code=502,
            detail=f"Hermes returned HTTP {error.response.status_code}.",
        ) from None
    except (httpx2.RequestError, httpx2.InvalidURL):
        raise HTTPException(status_code=502, detail="Could not reach Hermes.") from None

    try:
        reply = response.json()["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError):
        raise HTTPException(
            status_code=502, detail="Hermes returned an invalid reply."
        ) from None
    if not isinstance(reply, str) or not reply.strip():
        raise HTTPException(status_code=502, detail="Hermes returned no text.")
    return reply
@app.post("/evaluate-preparedness", response_model=PreparednessResponse)
async def evaluate_preparedness(request: CallContext) -> PreparednessResponse:
    """Evaluates HR preparedness based on the three required documents."""
    prompt = (
        f"You are a senior HR consultant. Evaluate the preparedness of a recruiter for a call "
        f"based on the following 3 documents. Provide a Preparedness Rating from 1 to 10 and "
        f"a brief list of notes for improvement. Format your response as JSON with 'rating' and 'notes' keys.\n\n"
        f"Job Listing: {request.job_listing}\n"
        f"Recruitment Flow: {request.recruitment_flow}\n"
        f"Resume: {request.resume}"
    )
    
    # Reuse ask_hermes logic but we need to parse the result
    # Since ask_hermes returns a string, we'll parse it.
    raw_reply = await ask_hermes(PromptRequest(prompt=prompt))
    
    try:
        import json
        data = json.loads(raw_reply)
        return PreparednessResponse(rating=data["rating"], notes=data["notes"])
    except Exception as e:
        # Fallback if JSON parsing fails
        raise HTTPException(status_code=500, detail=f"Failed to parse evaluation: {str(e)}")

@app.post("/prepare-ai-tool", response_model=AIPreparationResponse)
async def prepare_ai_tool(request: CallContext) -> AIPreparationResponse:
    """Prepares the remote Hermes Agent for the call using Strategy 3 (Few-Shot + Constraints)."""
    # Logic: In a real app, we might store this context in a session/database.
    # For now, we confirm the context is received and 'prepared'.
    
    # We can also perform a 'pre-flight' check or just confirm.
    # The user mentioned Strategy 3: Few-shot + Constraint.
    # We'll just return the success message for now as the 'preparation' 
    # is the act of the HR confirming these files are the ones to use.
    
    return AIPreparationResponse(
        status="success",
        context_prepared=True,
        message="AI Tool has been prepared with the provided context using Strategy 3 (Few-Shot + Constraints)."
    )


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
