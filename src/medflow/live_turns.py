"""Order numbered turns and contain ambiguous upstream failures within a call."""

from asyncio import Task, create_task, shield
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from hashlib import sha256
from time import monotonic

from fastapi import HTTPException

from medflow.live_policy import PayHistory, PreparedPolicies
from medflow.models import HermesResponse, LiveCallInferenceRequest
from medflow.recruiter_prompt import latest_candidate_text, update_provisional_topics


SESSION_TTL_SECONDS = 2 * 60 * 60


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


class LiveTurnLedger:
    """Keep recent turn outcomes in the local API process without retaining transcript text."""

    def __init__(self) -> None:
        self._sessions: dict[str, LiveSession] = {}

    def register(
        self, session_id: str, policies: PreparedPolicies | None = None,
        provisional_topics: frozenset[str] = frozenset(), pay_history: PayHistory | None = None,
    ) -> None:
        cutoff = monotonic() - SESSION_TTL_SECONDS
        self._sessions = {key: value for key, value in self._sessions.items() if value.touched_at >= cutoff}
        if existing := self._sessions.get(session_id):
            existing.needs_recovery = True
            raise HTTPException(502, "Hermes reused a prepared session ID. Prepare the call again.")
        self._sessions[session_id] = LiveSession(
            session_id, policies or PreparedPolicies(), provisional_topics=provisional_topics, pay_history=pay_history or PayHistory(),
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
            result = await infer(session.provisional_topics, uncertain)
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
        session.provisional_topics = update_provisional_topics(session.provisional_topics, text, cue, uncertain=uncertain)
        session.pay_history = pay_history
        self._sessions[result.session_id] = session
        return result

    @staticmethod
    async def _result(task: Task[HermesResponse | HTTPException]) -> HermesResponse:
        # A caller timing out must not cancel a running upstream turn or clear its deduplication state.
        result = await shield(task)
        if isinstance(result, HTTPException):
            raise HTTPException(result.status_code, result.detail, result.headers)
        return result
