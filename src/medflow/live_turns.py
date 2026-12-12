"""Order numbered turns and contain ambiguous upstream failures within a call."""

from asyncio import Task, create_task, shield
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from hashlib import sha256
from time import monotonic

from fastapi import HTTPException

from medflow.live_policy import PayHistory, PreparedPolicies
from medflow.models import HermesResponse, LiveCallInferenceRequest
from medflow.quick_screening import INTERVIEWER_QUESTION, START_DAY, ScreeningFacts
from medflow.recruiter_intent import accepts_interview
from medflow.recruiter_prompt import (
    DialogueContext,
    detail_topics,
    is_personal_pay_readback,
    is_record_only_turn,
    latest_candidate_text,
    needs_provisional_readback,
    update_provisional_topics,
)


SESSION_TTL_SECONDS = 2 * 60 * 60
DEFERRED_CONTEXT_LIMIT = 12_000


@dataclass
class LiveTurn:
    number: int
    fingerprint: bytes
    task: Task[HermesResponse | HTTPException] | None = None


@dataclass
class LiveSession:
    session_id: str
    policies: PreparedPolicies = field(default_factory=PreparedPolicies)
    touched_at: float = field(default_factory=monotonic)
    managed: bool = False
    needs_recovery: bool = False
    latest: LiveTurn | None = None
    provisional_topics: frozenset[str] = frozenset()
    pay_history: PayHistory = field(default_factory=PayHistory)
    screening: ScreeningFacts = field(default_factory=ScreeningFacts)
    start_day: str | None = None
    accepted_interview: bool = False
    deferred_transcript: str = ""
    answered_interviewer: bool = False
    dialogue: DialogueContext = field(default_factory=DialogueContext)


class LiveTurnLedger:
    """Deduplicate recent turns and hold bounded unsent context in memory."""

    def __init__(self) -> None:
        self._sessions: dict[str, LiveSession] = {}

    def register(
        self, session_id: str, policies: PreparedPolicies | None = None,
        provisional_topics: frozenset[str] = frozenset(), pay_history: PayHistory | None = None,
        screening: ScreeningFacts | None = None, dialogue: DialogueContext | None = None,
    ) -> None:
        cutoff = monotonic() - SESSION_TTL_SECONDS
        self._sessions = {key: value for key, value in self._sessions.items() if value.touched_at >= cutoff}
        if existing := self._sessions.get(session_id):
            existing.needs_recovery = True
            raise HTTPException(502, "Hermes reused a prepared session ID. Prepare the call again.")
        self._sessions[session_id] = LiveSession(
            session_id, policies or PreparedPolicies(), provisional_topics=provisional_topics, pay_history=pay_history or PayHistory(),
            screening=screening or ScreeningFacts(), dialogue=dialogue or DialogueContext(),
        )

    def policies_for(self, session_id: str) -> PreparedPolicies:
        session = self._sessions.get(session_id)
        if session and not session.needs_recovery and monotonic() - session.touched_at < SESSION_TTL_SECONDS:
            return session.policies
        return PreparedPolicies()

    def require_number(self, session_id: str) -> None:
        session = self._sessions.get(session_id)
        if session and session.needs_recovery:
            raise HTTPException(409, "This live session needs recovery. Prepare a new call session.")
        if session and session.managed:
            raise HTTPException(409, "This call uses numbered live turns. Send its next turn_id.")

    def base_target_for(self, session_id: str) -> str | None:
        session = self._sessions.get(session_id)
        return session.pay_history.target if session and not session.needs_recovery else None

    def deferred_transcript_for(self, session_id: str) -> str:
        session = self._sessions.get(session_id)
        return session.deferred_transcript if session else ""

    def guidance_for(self, request: LiveCallInferenceRequest, cue: str) -> str:
        session = self._sessions[request.session_id]
        return session.dialogue.guidance(request.transcript, cue, deferred=session.deferred_transcript)

    async def submit(
        self, request: LiveCallInferenceRequest, cue: str,
        infer: Callable[[frozenset[str], bool], Awaitable[HermesResponse]],
    ) -> HermesResponse:
        session = self._sessions.get(request.session_id)
        if not session or monotonic() - session.touched_at >= SESSION_TTL_SECONDS:
            raise HTTPException(409, "The numbered live session is unavailable. Prepare a new call session.")
        session.touched_at = monotonic()
        number = request.turn_id
        assert number is not None
        # A retry must carry the same transcript, certainty and model settings. The upstream session may rotate.
        fingerprint = sha256(request.model_dump_json(exclude={"session_id"}).encode()).digest()
        latest = session.latest
        if latest and number == latest.number:
            if fingerprint != latest.fingerprint:
                raise HTTPException(409, "This turn_id was already submitted with different content.")
            if latest.task is not None:
                return await self._result(latest.task)
        if session.needs_recovery:
            raise HTTPException(409, "The previous turn may have reached Hermes. Prepare a new call session.")
        if request.session_id != session.session_id:
            raise HTTPException(409, "Use the session ID returned by the last live turn.")
        if number != (latest.number + 1 if latest else 1) or (latest and latest.task and not latest.task.done()):
            raise HTTPException(409, "The live turn is stale or out of order.")
        session.managed = True
        turn = LiveTurn(number, fingerprint)
        session.latest = turn
        turn.task = create_task(self._run(session, latest, request, cue, infer))
        return await self._result(turn.task)

    async def _run(
        self, session: LiveSession, previous: LiveTurn | None, request: LiveCallInferenceRequest, cue: str,
        infer: Callable[[frozenset[str], bool], Awaitable[HermesResponse]],
    ) -> HermesResponse | HTTPException:
        text = latest_candidate_text(request.transcript)
        pay_history, uncertain = session.pay_history.observe(
            request.transcript, text, cue, uncertain=request.transcript_uncertain, approved_base=session.policies.base,
        )
        try:
            answer = None
            clarification = None
            answered_interviewer = False
            if (request.prefer_document_answers and request.reasoning_effort == "none" and not uncertain
                    and not request.recruiter_transcript_uncertain
                    and request.transcript.count("] Candidate:") == 1
                    and len(session.deferred_transcript) + len(request.transcript) < DEFERRED_CONTEXT_LIMIT):
                start = None if session.provisional_topics & {"start", "detail"} else session.start_day
                answer = session.screening.answer(
                    text, cue, start=start, accepted=session.accepted_interview,
                    follows_interviewer=session.answered_interviewer and "] Recruiter:" not in request.transcript,
                )
                answered_interviewer = bool(answer and INTERVIEWER_QUESTION.fullmatch(text.strip().rstrip("?.!").casefold()))
                if answer is None and is_record_only_turn(text, cue):
                    answer = "None"
                if answer is None:
                    clarification = session.dialogue.clarification(
                        request.transcript, cue, ambiguous_rate=session.pay_history.ambiguous_alternative(text, cue),
                    )
                    answer = clarification
                if answer is None and not needs_provisional_readback(text, cue, session.provisional_topics):
                    if cue == "question":
                        target = session.pay_history.target
                        if target and not session.provisional_topics & {"pay", "detail"} and is_personal_pay_readback(text):
                            answer = f"You stated a base target of {target}."
                        else:
                            answer = session.policies.answer(text)
                    elif cue == "unspecified":
                        answer = session.policies.employment_date_followup(text)
            if answer is None:
                result = await infer(session.provisional_topics, uncertain)
                session.deferred_transcript = ""
            else:
                result = HermesResponse(reply=answer, session_id=session.session_id)
                if clarification:
                    session.deferred_transcript += "Next candidate line is ambiguous. Keep prior confirmed facts.\n"
                session.deferred_transcript += request.transcript.strip() + "\n"
        except HTTPException as error:
            if error.status_code == 503:
                # This status represents local missing configuration. The upstream turn was never sent.
                session.latest = previous
            else:
                # Transport failures or malformed replies cannot prove Hermes never appended the transcript.
                session.needs_recovery = True
            return error
        existing = self._sessions.get(result.session_id)
        if existing and existing is not session:
            session.needs_recovery = True
            existing.needs_recovery = True
            return HTTPException(502, "Hermes returned another prepared call's session ID.")
        session.session_id = result.session_id
        if session.dialogue.repeated_follow_up(result.reply, cue, request.transcript):
            result = HermesResponse(reply="None", session_id=result.session_id)
        session.dialogue.observe(request.transcript, uncertain=uncertain or bool(clarification),
                                 recruiter_uncertain=request.recruiter_transcript_uncertain)
        if result.reply != "None":
            session.dialogue.suggestion = result.reply[:200]
        session.provisional_topics = update_provisional_topics(session.provisional_topics, text, cue, uncertain=uncertain)
        session.pay_history = pay_history
        if cue != "question" and "start" in detail_topics(text):
            start = None if uncertain else START_DAY.fullmatch(text)
            session.start_day = start[1].title() if start else None
        session.accepted_interview = not uncertain and accepts_interview(text)
        session.answered_interviewer = answered_interviewer
        self._sessions[result.session_id] = session
        return result

    @staticmethod
    async def _result(task: Task[HermesResponse | HTTPException]) -> HermesResponse:
        # A caller timing out must not cancel a running upstream turn or clear its deduplication state.
        result = await shield(task)
        if isinstance(result, HTTPException):
            raise HTTPException(result.status_code, result.detail, result.headers)
        return result
