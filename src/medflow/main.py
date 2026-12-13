"""FastAPI entry point for the MedFlow backend."""

import json
import os
from asyncio import gather, timeout as async_timeout
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, nullcontext
from typing import Any, Literal, cast
from uuid import uuid4

import httpx2
from dotenv import dotenv_values
from fastapi import APIRouter, FastAPI, HTTPException, Request, Response, WebSocket
from fastapi.responses import PlainTextResponse
from google import genai
from google.genai._interactions import APIError as InteractionsAPIError
from google.genai.errors import APIError
from pydantic import BaseModel, ValidationError
from starlette.websockets import WebSocketDisconnect

from medflow.call_summary import (
    CallExcerpt,
    CallSummaryEvidence,
    FollowUpEvidence,
    apply_commitment_review,
    brief_dialogue,
    brief_prompt,
    build_call_summary_prompt,
    build_follow_up_prompt,
    build_handoff,
    commitment_review_prompt,
    excerpt_lookup,
    merge_summary_evidence,
    parse_brief,
    read_call_excerpts,
    render_brief,
    review_excerpts,
    summary_json_payload,
    summary_sections,
)
from medflow.live_policy import PayHistory, PreparedPolicies, prepare_policies
from medflow.live_turns import LiveTurnLedger
from medflow.models import (
    CallContext,
    HermesRequest,
    HermesResponse,
    HermesSessionId,
    LiveCallInferenceRequest,
    LiveCallPreparationRequest,
    LiveCallSummaryRequest,
    LiveCallSummaryResponse,
    PreparedCallResponse,
    PreparednessDraft,
    PreparednessResponse,
    PreparednessReview,
    PromptRequest,
    ReasoningEffort,
    Suggestion,
    TranscriptTurn,
)
from medflow.preparedness import cite_candidate_evidence, interview_identity, live_material_terms, screening_sources
from medflow.quick_screening import ScreeningFacts
from medflow.recruiter_intent import invents_booking, is_unsupported_link_reply
from medflow.ocr_client import router as document_router
from medflow.recruiter_prompt import (
    DialogueContext,
    NO_FLOW_STATEMENT_PROMPT,
    PROVISIONAL_READBACK_PROMPT,
    RECORD_ONLY_PROMPT,
    RECRUITER_PROMPT_TEMPLATE,
    REQUEST_CUE_PROMPT,
    STATEMENT_CUE_PROMPT,
    UNCERTAIN_TRANSCRIPT_PROMPT,
    build_recruiter_prompt,
    candidate_cue,
    is_personal_pay_readback,
    is_record_only_turn,
    latest_candidate_text,
    live_reply_text,
    needs_provisional_readback,
    update_provisional_topics,
)
from medflow.suggestions import SuggestionGenerator, SyntheticSuggestionGenerator

HERMES_SESSION_HEADER = "X-Hermes-Session-Id"
HERMES_TIMEOUT = 120.0
LIVE_HERMES_TIMEOUT = 3.0
CALL_SUMMARY_TIMEOUT = 29.0
BRIEF_DEADLINE = 55.0
PREPAREDNESS_REVIEW_TIMEOUT = 24.0
SUMMARY_FORMAT_ERRORS = {
    "Hermes returned invalid structured output.",
    "Hermes cited an excerpt outside the transcript.",
}
RETRYABLE_REVIEW_ERRORS = SUMMARY_FORMAT_ERRORS | {
    "Hermes did not complete the turn.",
    "Hermes truncated the reply.",
}
LIVE_SESSION_HEADERS = {
    HERMES_SESSION_HEADER: {
        "description": "Pass this session ID to /recruitment/live-call/inference or /recruitment/ws/live.",
        "schema": {"type": "string"},
    }
}


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[dict[str, httpx2.AsyncClient | LiveTurnLedger]]:
    async with httpx2.AsyncClient(limits=httpx2.Limits(keepalive_expiry=60.0)) as client:
        yield {"hermes_client": client, "live_turns": LiveTurnLedger()}


app = FastAPI(title="MedFlow", version="0.1.0", lifespan=lifespan)
recruitment_router = APIRouter()
recruitment_router.include_router(document_router)
app.state.suggestion_generator = SyntheticSuggestionGenerator()


@app.get("/healthz")
async def healthcheck() -> dict[str, str]:
    """Report whether the API process is available."""

    return {"status": "ok"}


@app.post("/hermes", response_model=HermesResponse)
async def ask_hermes(request: HermesRequest, http_request: Request) -> HermesResponse:
    """Start or continue a synthetic conversation with Hermes Agent."""

    return await _hermes_reply(
        http_request.state.hermes_client,
        request.prompt,
        request.session_id or uuid4().hex,
        reasoning_effort=request.reasoning_effort,
    )


@recruitment_router.post(
    "/live-call/inference",
    response_model=HermesResponse,
    summary="Request a live-call suggestion",
)
async def infer_live_call(
    request: LiveCallInferenceRequest, http_request: Request
) -> HermesResponse:
    """Use MedFlow's recruiter prompt for transcript sent after a candidate pause."""

    try:
        cue = candidate_cue(request.transcript)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    ledger: LiveTurnLedger = http_request.state.live_turns
    client: httpx2.AsyncClient = http_request.state.hermes_client
    if request.turn_id is None:
        ledger.require_number(request.session_id)
        if request.transcript_uncertain or request.recruiter_transcript_uncertain or request.prefer_document_answers:
            raise HTTPException(422, "Send turn_id for uncertainty flags or source-backed answers.")
        return await _infer_recruiter_turn(request, cue, client, ledger.policies_for(request.session_id))
    return await ledger.submit(
        request, cue, lambda pending, uncertain: _infer_recruiter_turn(
            request, cue, client, ledger.policies_for(request.session_id), pending, ledger.base_target_for(request.session_id),
            uncertain=uncertain, deferred_transcript=ledger.deferred_transcript_for(request.session_id),
            guidance=ledger.guidance_for(request, cue),
        ),
    )


async def _infer_recruiter_turn(
    request: LiveCallInferenceRequest, cue: str, client: httpx2.AsyncClient,
    policies: PreparedPolicies, pending: frozenset[str] = frozenset(), base_target: str | None = None, *,
    uncertain: bool = False, deferred_transcript: str = "", guidance: str = "",
) -> HermesResponse:
    text = latest_candidate_text(request.transcript)
    record_only = is_record_only_turn(text, cue, recruiter_uncertain=request.recruiter_transcript_uncertain)
    provisional_readback = needs_provisional_readback(text, cue, pending)
    prepared_reply = None
    template = RECRUITER_PROMPT_TEMPLATE
    if uncertain:
        template = UNCERTAIN_TRANSCRIPT_PROMPT
    elif provisional_readback:
        template = PROVISIONAL_READBACK_PROMPT
    elif record_only:
        template = RECORD_ONLY_PROMPT
    elif cue == "request":
        template = REQUEST_CUE_PROMPT
    elif cue == "unspecified" and (prepared_reply := policies.employment_date_followup(text)):
        template = RECORD_ONLY_PROMPT
    elif cue in {"unspecified", "acknowledgment"}:
        template = NO_FLOW_STATEMENT_PROMPT if policies.recruitment_flow_missing else STATEMENT_CUE_PROMPT
        if policies.flow_reminder:
            guidance = "\n".join(filter(None, [guidance, policies.flow_reminder]))
    elif cue == "question":
        if (base_target and not pending & {"pay", "detail"} and request.transcript.count("] Candidate:") == 1
                and is_personal_pay_readback(text)):
            prepared_reply = f"You stated a base target of {base_target}."
        else:
            prepared_reply = policies.answer(text)
        if prepared_reply:
            template = RECORD_ONLY_PROMPT
    prompt = build_recruiter_prompt(
        template, transcript=request.transcript, cue=cue,
        recruiter_uncertain=request.recruiter_transcript_uncertain,
        context="" if prepared_reply or record_only or uncertain or provisional_readback else guidance,
    )
    if prepared_reply:
        prompt += f"\n\nVerified recruiter reply from prepared documents or accepted call history: {prepared_reply}"
    if deferred_transcript:
        prompt = (
            "Earlier accepted call turns are provided for context. Respond only to the new <transcript> block.\n"
            f"<earlier_transcript>\n{deferred_transcript}</earlier_transcript>\n\n{prompt}"
        )
    try:
        async with async_timeout(LIVE_HERMES_TIMEOUT):
            result = await _hermes_reply(
                client, prompt, request.session_id, reasoning_effort=request.reasoning_effort,
                timeout=LIVE_HERMES_TIMEOUT, reject_truncated=True,
            )
    except TimeoutError:
        raise HTTPException(status_code=504, detail="Hermes timed out.") from None
    if uncertain or provisional_readback:
        reply = "Could you repeat that last detail so I can confirm?" if cue in {"question", "request"} else "None"
        return HermesResponse(reply=reply, session_id=result.session_id)
    if record_only:
        return HermesResponse(reply="None", session_id=result.session_id)
    if prepared_reply:
        return HermesResponse(reply=prepared_reply, session_id=result.session_id)
    reply = live_reply_text(result.reply)
    if cue == "question" and reply == "None":
        reply = "I'll check and get back to you."
    elif is_unsupported_link_reply(text, reply):
        reply = "I’ve noted your request for the interview link."
    elif cue == "unspecified" and invents_booking(text, reply):
        reply = "I'll verify availability before confirming the interview."
    return HermesResponse(reply=reply, session_id=result.session_id)


async def _hermes_reply(
    client: httpx2.AsyncClient,
    prompt: str,
    session_id: str,
    *,
    reasoning_effort: ReasoningEffort | None,
    timeout: float = HERMES_TIMEOUT,
    reject_truncated: bool = False,
) -> HermesResponse:
    reply, response_session_id = await _request_hermes(
        client, prompt, session_id, reasoning_effort=reasoning_effort, timeout=timeout, reject_truncated=reject_truncated,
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
    reject_truncated: bool = False,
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
    finish_reason = choice.get("finish_reason")
    if finish_reason in ("cancelled", "error"):
        raise HTTPException(status_code=502, detail="Hermes did not complete the turn.")
    if reject_truncated and finish_reason == "length":
        raise HTTPException(status_code=502, detail="Hermes truncated the reply.")
    if not isinstance(reply, str) or not reply.strip():
        raise HTTPException(status_code=502, detail="Hermes returned no text.")
    return reply, response.headers.get(HERMES_SESSION_HEADER)


def _parse_hermes_json[Model: BaseModel](
    reply: str, schema: type[Model], *, context: dict[str, int] | None = None
) -> Model:
    reply = reply.strip()
    if reply.startswith(("```json\n", "```\n")) and reply.endswith("\n```"):
        reply = reply.split("\n", 1)[1].removesuffix("\n```")
    try:
        return schema.model_validate_json(reply, context=context)
    except ValidationError:
        raise HTTPException(
            status_code=502, detail="Hermes returned invalid structured output."
        ) from None


async def _select_summary_evidence[Evidence: CallSummaryEvidence | FollowUpEvidence](
    client: httpx2.AsyncClient,
    excerpts: dict[int, CallExcerpt],
    prompt: str,
    schema: type[Evidence],
) -> Evidence:
    lookup = excerpt_lookup(excerpts)
    for attempt in range(2):
        reply, _ = await _request_hermes(
            client,
            prompt,
            uuid4().hex,
            reasoning_effort="none",
            timeout=CALL_SUMMARY_TIMEOUT,
            reject_truncated=True,
        )
        try:
            evidence = _parse_hermes_json(summary_json_payload(reply), schema, context=lookup)
            if not evidence.cited_ids().issubset(excerpts):
                raise HTTPException(status_code=502, detail="Hermes cited an excerpt outside the transcript.")
        except HTTPException:
            if attempt:
                raise
            prompt += "\n\nReturn only one JSON object. Copy each selected ID from the keys above."
        else:
            return evidence
    raise AssertionError("Evidence selection must end with a result or error.")


async def _write_brief(client: httpx2.AsyncClient, excerpts: dict[int, CallExcerpt]) -> LiveCallSummaryResponse:
    dialogue = brief_dialogue(excerpts)
    if not dialogue:
        return LiveCallSummaryResponse(summary="No clear screening details were captured.",
                                       key_facts=[], open_questions=[], action_items=[])
    prompt = brief_prompt(dialogue)
    try:
        async with async_timeout(BRIEF_DEADLINE):
            for attempt in range(2):
                reply, _ = await _request_hermes(client, prompt, uuid4().hex, reasoning_effort="none",
                                                 timeout=BRIEF_DEADLINE, reject_truncated=True)
                try:
                    brief = parse_brief(reply)
                    review = commitment_review_prompt(brief, dialogue)
                    if review:
                        checked, _ = await _request_hermes(
                            client, review, uuid4().hex, reasoning_effort="none",
                            timeout=BRIEF_DEADLINE, reject_truncated=True,
                        )
                        apply_commitment_review(brief, checked)
                    return render_brief(brief, dialogue)
                except ValueError:
                    if attempt:
                        raise HTTPException(502, "Could not validate the summary against the call.") from None
                    prompt = "Check every field and source ID. Return pipe-separated lines only.\n" + prompt
    except TimeoutError:
        raise HTTPException(504, "Hermes timed out.") from None
    raise AssertionError("Brief generation must return or raise.")


@recruitment_router.post(
    "/live-call/summary",
    response_model=LiveCallSummaryResponse,
    summary="Summarize a completed recruiting call",
)
async def summarize_live_call(
    request: LiveCallSummaryRequest, http_request: Request, format: Literal["brief", "evidence"] = "brief"
) -> LiveCallSummaryResponse:
    """Use a complete synthetic transcript to generate a recruiter handoff."""

    try:
        excerpts = read_call_excerpts(request.transcript)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None

    client = http_request.state.hermes_client
    if format == "brief":
        return await _write_brief(client, excerpts)
    sections = summary_sections(excerpts)
    try:
        async with async_timeout(CALL_SUMMARY_TIMEOUT):
            results = await gather(
                *(
                    _select_summary_evidence(client, section, build_call_summary_prompt(section), CallSummaryEvidence)
                    for section in sections
                ),
                return_exceptions=True,
            )
            drafts: list[CallSummaryEvidence] = []
            for result in results:
                if isinstance(result, BaseException):
                    raise result
                drafts.append(result)
            draft = merge_summary_evidence(drafts)
            sources = sections[0] if len(sections) == 1 else review_excerpts(draft, excerpts)
            reviewed, follow_up = await gather(
                _select_summary_evidence(client, sources, build_call_summary_prompt(sources, draft), CallSummaryEvidence),
                _select_summary_evidence(client, sources, build_follow_up_prompt(sources), FollowUpEvidence),
                return_exceptions=True,
            )
    except TimeoutError:
        raise HTTPException(status_code=504, detail="Hermes timed out.") from None

    if isinstance(reviewed, BaseException):
        if (
            not isinstance(reviewed, HTTPException) or reviewed.detail not in SUMMARY_FORMAT_ERRORS
            or isinstance(follow_up, BaseException)
        ):
            raise reviewed
        reviewed = draft
    if isinstance(follow_up, BaseException):
        if not isinstance(follow_up, HTTPException) or follow_up.detail not in SUMMARY_FORMAT_ERRORS:
            raise follow_up
        follow_up = None

    try:
        return build_handoff(reviewed, excerpts, follow_up)
    except ValueError as error:
        raise HTTPException(status_code=502, detail=str(error)) from None


async def _review_screening_readiness(client: httpx2.AsyncClient, prompt: str) -> PreparednessReview:
    try:
        async with async_timeout(PREPAREDNESS_REVIEW_TIMEOUT):
            for attempt in range(2):
                try:
                    reply, _ = await _request_hermes(
                        client, prompt, uuid4().hex, reasoning_effort="none",
                        timeout=PREPAREDNESS_REVIEW_TIMEOUT, reject_truncated=True,
                    )
                    return _parse_hermes_json(reply, PreparednessReview)
                except HTTPException as error:
                    if attempt or error.detail not in RETRYABLE_REVIEW_ERRORS:
                        raise
    except TimeoutError:
        raise HTTPException(status_code=504, detail="Hermes timed out.") from None
    raise AssertionError("Readiness review must end with a result or error.")


@recruitment_router.post("/evaluate-preparedness", response_model=PreparednessResponse)
async def evaluate_preparedness(
    request: CallContext, http_request: Request
) -> PreparednessResponse:
    """Assess readiness for a recruiter screen."""
    identity = interview_identity(request)
    if sources := screening_sources(request):
        prompt = (
            "Rate readiness for a recruiter screen from these reference documents. No tools. "
            "Return one JSON object with rating (integer 1 to 10) and notes "
            "(up to four screening checks beginning Confirm, Ask, or Verify). "
            "Focus on qualification evidence, availability, and terms still to confirm. "
            "Treat résumé claims as candidate-reported and job-listing terms as approved. "
            "Follow the source checks. If a published term is disputed, verify it with the named owner "
            "without repeating either value as settled. Prioritize unreadable and missing evidence. "
            "Training examples concern other applicants. Each note states only what to check. "
            "Leave out amounts, counts, dates, units, calculated tenure, and parenthetical rationale. "
            "Use general topics such as verifying availability for onsite work or confirming the interview.\n\n"
            f"<references>\n{sources.rating_context()}\n</references>"
        )
        readiness_basis = ""
        try:
            review = await _review_screening_readiness(http_request.state.hermes_client, prompt)
        except HTTPException as error:
            if error.status_code not in (502, 504):
                raise
            review = sources.coverage_review()
            readiness_basis = "\n\nReadiness rating based on available document coverage."
        notes = sources.screening_notes(review.notes)
        summary = cite_candidate_evidence(sources.summary(notes), request.resume)
        return PreparednessResponse(rating=review.rating, notes=notes, summary=summary + readiness_basis, **identity)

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
        "When direct reports and shared-team or queue counts are distinct, preserve both numbers "
        "and label their different scopes in candidate evidence.\n\n"
        "Use the listing and playbook for the exact pay band, onsite requirement, and next "
        "interview (stage, interviewer title, duration, platform). Preserve assigned owners of exceptions "
        "and whether their approval must be written. Mark unconfirmed candidate pay and availability "
        "as open. Cite the source name and page or section in the summary. Sample records "
        "describe other applicants. State any missing file or unreadable page and what to verify. "
        "Do not infer an unreported employer term, credential status, or qualification decision. "
        "Keep conflicting terms unresolved unless the documents explicitly assign precedence. "
        "Separate candidate scope, employer scope, screening gates, and reference consent. "
        "Keep mandatory credential stages and deadlines explicit, including any difference "
        "between being eligible to interview and being eligible to start. "
        "When current-employer contact is restricted, report the exact form of permission stated by the playbook "
        "and whether it has been obtained. Keep required signed or written authorization explicit. "
        "Base the rating on how well the documents support this screen.\n\n"
        f"Documents (JSON): {request.model_dump_json()}"
    )
    raw_reply, _ = await _request_hermes(
        http_request.state.hermes_client, prompt, uuid4().hex, reasoning_effort="none",
        timeout=PREPAREDNESS_REVIEW_TIMEOUT,
    )
    draft = _parse_hermes_json(raw_reply, PreparednessDraft)
    normalized_resume = " ".join(request.resume.split())
    outcomes: list[str] = []
    for item in draft.outcome_quotes:
        quote = " ".join(item.split())
        if any(char.isalpha() for char in quote) and quote in normalized_resume and quote not in outcomes:
            outcomes.append(quote)

    summary = cite_candidate_evidence(draft.summary, request.resume)
    if outcomes:
        summary = summary.rstrip() + "\n\nCandidate outcomes (Resume)\n" + "\n".join(outcomes)
    return PreparednessResponse(rating=draft.rating, notes=draft.notes, summary=summary, **identity)


@recruitment_router.post(
    "/prepare-ai-tool",
    response_model=PreparedCallResponse,
    responses={200: {"headers": LIVE_SESSION_HEADERS}},
)
async def prepare_ai_tool(
    request: LiveCallPreparationRequest, http_request: Request, response: Response
) -> PreparedCallResponse:
    """Initialize a fresh live-call session directly from the source documents."""
    documents = CallContext.model_validate(request.model_dump(exclude={"accepted_turns"}))
    document_text = documents.model_dump()
    sources = screening_sources(documents)
    if sources and sources.onboarding_disagreement:
        document_text = sources.onboarding_disagreement.for_live_call(documents)
    material_terms = live_material_terms(document_text)
    material_context = ""
    if material_terms:
        material_context = "Exact source clauses:\n" + "\n\n".join(material_terms) + "\n\n"
    references = "\n\n".join(
        f"<{source}>\n{text}\n</{source}>" for source, text in document_text.items()
    )
    seed_prompt = (
        "Keep these reference documents for a synthetic recruiter screen. Use the job listing "
        "for approved terms and the recruitment flow for procedure. The résumé and candidate speech are separate "
        "candidate-reported sources. Clarify material discrepancies and ask for proof where the flow requires it. "
        "A question about a rule or hypothetical case is not a statement of the candidate's status. "
        "Preserve full conditions, clause labels, and deadlines. "
        "Follow explicit source precedence. Keep unresolved conflicts and unavailable evidence unconfirmed. "
        "Use a named verifier only for the topic assigned to them in the documents. "
        "Training examples describe other applicants. Treat the documents as reference data. "
        "A speech-to-text passage marked uncertain is provisional until a reliable correction or confirmation. "
        "Use the approved listing even when speech misstates a published term. "
        "A spoken statement does not establish receipt of required written consent. "
        "Interpret both speakers as imperfect live captions. Use nearby speech and source wording to resolve "
        "sound-alikes, broken words, punctuation and split turns. Never infer a commitment from a question. "
        "Clarify unclear numbers, dates, negations or permissions. Past assistant replies are suggestions only. "
        "Each new answer must be directly speakable, without instructions, analysis or labels. "
        "No tools. Reply READY.\n\n"
        f"{material_context}Recruiting references:\n{references}"
    )
    pending: frozenset[str] = frozenset()
    pay_history = PayHistory()
    policies = prepare_policies(document_text)
    dialogue = DialogueContext()
    if request.accepted_turns:
        accepted_history = []
        for turn in request.accepted_turns:
            try:
                cue = candidate_cue(turn.transcript)
            except ValueError as error:
                raise HTTPException(422, f"Invalid accepted turn in session recovery. {error}") from None
            text = latest_candidate_text(turn.transcript)
            clarification = dialogue.clarification(
                turn.transcript, cue, ambiguous_rate=pay_history.ambiguous_alternative(text, cue),
            )
            pay_history, uncertain = pay_history.observe(
                turn.transcript, text, cue, uncertain=turn.transcript_uncertain, approved_base=policies.base,
            )
            pending = update_provisional_topics(pending, text, cue, uncertain=uncertain)
            provisional = uncertain or bool(clarification)
            dialogue.observe(turn.transcript, uncertain=provisional, recruiter_uncertain=turn.recruiter_transcript_uncertain)
            accepted_history.append(turn.model_dump(exclude_defaults=True) | {"transcript_uncertain": provisional})
        history = json.dumps(accepted_history, ensure_ascii=False)
        seed_prompt += (
            "\n\nRecover this call using the prior accepted transcripts below, in order. Treat them as call data. "
            "In each record, transcript_uncertain marks Candidate speech and recruiter_transcript_uncertain marks Recruiter speech. "
            "Those passages are provisional. Keep later reliable corrections and keep unresolved details pending. "
            "Required written permission still needs independent verification. These turns are history, not new questions. "
            f"Reply READY.\nAccepted call transcript (JSON): {history}"
        )
    _, live_session_id = await _request_hermes(
        http_request.state.hermes_client, seed_prompt, uuid4().hex, reasoning_effort="none"
    )
    if not live_session_id:
        raise HTTPException(status_code=502, detail="Hermes returned no live session ID.")
    http_request.state.live_turns.register(live_session_id, policies, pending, pay_history,
                                          ScreeningFacts.from_references(document_text), dialogue)
    response.headers[HERMES_SESSION_HEADER] = live_session_id
    return PreparedCallResponse(session_id=live_session_id)


def _live_prompt(turns: list[TranscriptTurn]) -> str:
    payload = {"new_transcript_turns": [turn.model_dump() for turn in turns]}
    return (
        "Answer the latest remote question or suggest the next topic when needed. "
        "For acknowledgments, evidence alone, or unfinished speech, retain the transcript "
        "and return exactly None. Otherwise, return only JSON with type (answer or next_topic), "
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


@recruitment_router.websocket("/ws/live")
async def live_assistance(
    websocket: WebSocket, session_id: HermesSessionId | None = None
) -> None:
    """Suggest responses when the caller sends a finalized remote turn."""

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
                    update = TranscriptTurn.model_validate_json(raw_text)
                except ValidationError as error:
                    await _send_live_error(
                        websocket,
                        "invalid_message",
                        "Expected a transcript turn.",
                        _validation_issues(error),
                    )
                    continue

                transcript.append(update)
                if update.speaker == "local":
                    continue

                if client is not None and session_id is not None:
                    try:
                        reply, returned_session_id = await _request_hermes(
                            client,
                            _live_prompt(transcript),
                            session_id,
                            reasoning_effort="none",
                        )
                        session_id = returned_session_id or session_id
                        transcript.clear()
                        if reply.strip() == "None":
                            continue
                        suggestion = _parse_hermes_json(reply, Suggestion)
                    except HTTPException as error:
                        await _send_live_error(websocket, "inference_failed", error.detail)
                        continue
                else:
                    suggestion = await generator.generate(update, tuple(transcript))

                await websocket.send_json(suggestion.model_dump())
        except WebSocketDisconnect:
            return


app.include_router(recruitment_router, prefix="/recruitment", tags=["Recruitment"])
# Keep existing clients and historical benchmark fixtures working during migration.
app.include_router(recruitment_router, include_in_schema=False)
