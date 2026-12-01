"""FastAPI entry point for the MedFlow backend."""

import json
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, nullcontext
from typing import Any, cast
from uuid import uuid4

import httpx2
from dotenv import dotenv_values
from fastapi import FastAPI, HTTPException, Request, Response, WebSocket
from fastapi.responses import PlainTextResponse
from google import genai
from google.genai._interactions import APIError as InteractionsAPIError
from google.genai.errors import APIError
from pydantic import BaseModel, TypeAdapter, ValidationError
from starlette.websockets import WebSocketDisconnect

from medflow.models import (
    CallContext,
    HermesRequest,
    HermesResponse,
    HermesSessionId,
    PreparedCallResponse,
    PreparednessDraft,
    PreparednessResponse,
    PromptRequest,
    ReasoningEffort,
    Suggestion,
    SuggestionRequest,
    TranscriptTurn,
)
from medflow.suggestions import SuggestionGenerator, SyntheticSuggestionGenerator

HERMES_SESSION_HEADER = "X-Hermes-Session-Id"
HERMES_TIMEOUT = 120.0
LIVE_SESSION_HEADERS = {
    HERMES_SESSION_HEADER: {
        "description": "Pass this session ID to /hermes or /ws/live.",
        "schema": {"type": "string"},
    }
}
LIVE_MESSAGE = TypeAdapter(TranscriptTurn | SuggestionRequest)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[dict[str, httpx2.AsyncClient]]:
    async with httpx2.AsyncClient(limits=httpx2.Limits(keepalive_expiry=60.0)) as client:
        yield {"hermes_client": client}


app = FastAPI(title="MedFlow", version="0.1.0", lifespan=lifespan)
app.state.suggestion_generator = SyntheticSuggestionGenerator()


@app.get("/healthz")
async def healthcheck() -> dict[str, str]:
    """Report whether the API process is available."""

    return {"status": "ok"}

'''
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
'''


@app.post("/hermes", response_model=HermesResponse)
async def ask_hermes(request: HermesRequest, http_request: Request) -> HermesResponse:
    """Start or continue a synthetic conversation with Hermes Agent."""

    session_id = request.session_id or uuid4().hex
    reply, response_session_id = await _request_hermes(
        http_request.state.hermes_client,
        request.prompt,
        session_id,
        reasoning_effort=request.reasoning_effort,
    )
    if not response_session_id:
        raise HTTPException(status_code=502, detail="Hermes returned no session ID.")
    return HermesResponse(reply=reply, session_id=response_session_id)


async def _request_hermes(
    client: httpx2.AsyncClient,
    prompt: str,
    session_id: str,
    *,
    reasoning_effort: ReasoningEffort | None = None,
    timeout: float = HERMES_TIMEOUT,
) -> tuple[str, str | None]:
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

    headers = {
        "Authorization": f"Bearer {api_key}",
        HERMES_SESSION_HEADER: session_id,
    }

    body = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
    }
    if reasoning_effort is not None:
        body["model_options"] = {"reasoning_effort": reasoning_effort}

    try:
        response = await client.post(
            f"{api_url}/chat/completions",
            headers=headers,
            json=body,
            timeout=timeout,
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
        choice = response.json()["choices"][0]
        reply = choice["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError):
        raise HTTPException(
            status_code=502, detail="Hermes returned an invalid reply."
        ) from None
    if choice.get("finish_reason") in ("cancelled", "error"):
        raise HTTPException(status_code=502, detail="Hermes did not complete the turn.")
    if not isinstance(reply, str) or not reply.strip():
        raise HTTPException(status_code=502, detail="Hermes returned no text.")
    return reply, response.headers.get(HERMES_SESSION_HEADER)


def _parse_hermes_json[Model: BaseModel](reply: str, schema: type[Model]) -> Model:
    reply = reply.strip()
    if reply.startswith(("```json\n", "```\n")) and reply.endswith("\n```"):
        reply = reply.split("\n", 1)[1].removesuffix("\n```")
    try:
        return schema.model_validate_json(reply)
    except ValidationError:
        raise HTTPException(
            status_code=502, detail="Hermes returned invalid structured output."
        ) from None


@app.post("/evaluate-preparedness", response_model=PreparednessResponse)
async def evaluate_preparedness(
    request: CallContext, http_request: Request
) -> PreparednessResponse:
    """Assess readiness for a recruiter screen."""
    prompt = (
        "Evaluate the recruiter's readiness for this screen from the supplied documents. "
        "Return only JSON with rating (integer 1 to 10 for screening readiness), notes "
        "(array of up to four pending checks, each starting with Confirm, Ask, or Verify), "
        "summary (string with headings "
        "Candidate evidence, Published terms, and Open items), and outcome_quotes "
        "(array of verbatim resume sentences about reported outcomes and their ownership). "
        "No tools.\n\n"
        "Use the resume for candidate-reported evidence. Start with the qualifying position "
        "and its own dates. Keep earlier roles separate. Preserve reported notice. Put all reported "
        "outcome numbers and ownership facts in outcome_quotes. Copy each relevant resume "
        "sentence exactly, including any sentence about an outcome the candidate did not "
        "verify or own. Use an empty array if the resume has no such evidence.\n\n"
        "Use the listing and playbook for the exact pay band, onsite requirement, and next "
        "interview (stage, duration, platform). Mark unconfirmed candidate pay and availability "
        "as open. Cite the source name and page or section in the summary. Sample records "
        "describe other applicants. Base the rating on how well the documents support this screen.\n\n"
        f"Documents (JSON): {request.model_dump_json()}"
    )
    raw_reply, _ = await _request_hermes(
        http_request.state.hermes_client, prompt, uuid4().hex, reasoning_effort="none", timeout=240.0
    )
    draft = _parse_hermes_json(raw_reply, PreparednessDraft)
    normalized_resume = " ".join(request.resume.split())
    outcomes: list[str] = []
    for item in draft.outcome_quotes:
        quote = " ".join(item.split())
        if any(char.isalpha() for char in quote) and quote in normalized_resume and quote not in outcomes:
            outcomes.append(quote)

    summary = draft.summary
    if outcomes:
        summary = summary.rstrip() + "\n\nCandidate outcomes (Resume)\n" + "\n".join(outcomes)
    return PreparednessResponse(rating=draft.rating, notes=draft.notes, summary=summary)


@app.post(
    "/prepare-ai-tool",
    response_model=PreparedCallResponse,
    responses={200: {"headers": LIVE_SESSION_HEADERS}},
)
async def prepare_ai_tool(
    request: CallContext, http_request: Request, response: Response
) -> PreparedCallResponse:
    """Initialize a fresh live-call session directly from the source documents."""
    seed_prompt = (
        "These documents are the reference for a synthetic recruiter screen. Use the "
        "job listing for approved terms and the recruitment flow for procedure, deadlines, "
        "and handoff owners. Use the resume and later candidate statements for this "
        "candidate's facts. Example records in the playbook describe other cases. "
        "Keep eligibility conditions with the facts they qualify. Follow the output "
        "format of each live request. No tools. This initialization turn should reply READY.\n\n"
        f"Recruiting references (JSON): {request.model_dump_json()}"
    )
    _, live_session_id = await _request_hermes(
        http_request.state.hermes_client, seed_prompt, uuid4().hex, reasoning_effort="none"
    )
    if not live_session_id:
        raise HTTPException(status_code=502, detail="Hermes returned no live session ID.")
    response.headers[HERMES_SESSION_HEADER] = live_session_id
    return PreparedCallResponse(session_id=live_session_id)


def _live_prompt(turns: list[TranscriptTurn], request: SuggestionRequest | None) -> str:
    payload = {
        "new_transcript_turns": [turn.model_dump() for turn in turns],
        "recruiter_request": request.prompt if request else None,
    }
    return (
        "Follow the recruiter's request when present. Otherwise answer the latest remote "
        "question or suggest the next topic. Return only JSON with type (answer or next_topic), "
        "text (one short, speakable suggestion), and source (Job Listing, Recruitment Flow, "
        "Resume, or Call Transcript, with the original page or section if available). "
        "Use only the supplied evidence. Include relevant names and numbers when known. "
        "If the answer is unknown, suggest confirming it and use Unverified as the source.\n"
        f"Call update (JSON): {json.dumps(payload, ensure_ascii=False)}"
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


async def _send_live_error(
    websocket: WebSocket,
    code: str,
    message: str,
    details: list[dict[str, Any]] | None = None,
) -> None:
    await websocket.send_json(
        {
            "type": "error",
            "error": {
                "code": code,
                "message": message,
                "details": details or [],
            },
        }
    )


@app.websocket("/ws/live")
async def live_assistance(
    websocket: WebSocket, session_id: HermesSessionId | None = None
) -> None:
    """Suggest responses on remote turns or explicit requests during a call."""

    await websocket.accept()
    transcript: list[TranscriptTurn] = []
    generator = cast(
        SuggestionGenerator,
        websocket.app.state.suggestion_generator,
    )

    transport = httpx2.AsyncClient(timeout=120.0) if session_id else nullcontext()
    async with transport as client:
        try:
            while True:
                message = await websocket.receive()
                if message["type"] == "websocket.disconnect":
                    break

                raw_text = message.get("text")
                if raw_text is None:
                    await _send_live_error(
                        websocket,
                        "invalid_message",
                        "Expected a JSON object in a text WebSocket message.",
                    )
                    continue

                try:
                    update = LIVE_MESSAGE.validate_json(raw_text)
                except ValidationError as error:
                    await _send_live_error(
                        websocket,
                        "invalid_message",
                        "Expected a transcript turn or a request_suggestion prompt.",
                        _validation_issues(error),
                    )
                    continue

                if isinstance(update, TranscriptTurn):
                    transcript.append(update)
                    if update.speaker == "local":
                        continue

                if client is not None and session_id is not None:
                    request = update if isinstance(update, SuggestionRequest) else None
                    try:
                        reply, returned_session_id = await _request_hermes(
                            client,
                            _live_prompt(transcript, request),
                            session_id,
                            reasoning_effort="none",
                        )
                        session_id = returned_session_id or session_id
                        transcript.clear()
                        suggestion = _parse_hermes_json(reply, Suggestion)
                    except HTTPException as error:
                        await _send_live_error(websocket, "inference_failed", error.detail)
                        continue
                elif isinstance(update, SuggestionRequest):
                    await _send_live_error(
                        websocket,
                        "session_required",
                        "Connect with a prepared session to request a suggestion.",
                    )
                    continue
                else:
                    suggestion = await generator.generate(update, tuple(transcript))

                await websocket.send_json(suggestion.model_dump())
        except WebSocketDisconnect:
            return
