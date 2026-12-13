import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import UUID

import httpx2
from fastapi.testclient import TestClient
from pytest import MonkeyPatch, mark

from medflow.main import app
from medflow.recruiter_prompt import build_recruiter_prompt


client = TestClient(app)


@mark.parametrize(
    ("last_text", "expected_cue"),
    [
        ("I wanted to ask...", "unfinished"),
        ("I wanted to ask…", "unfinished"),
        ("When does it start?", "question"),
        ("And how long", "question"),
        ("Who leads the next interview", "question"),
        ("Yes, absolutely.", "acknowledgment"),
        ("Thanks. After hearing the range, please use my revised figure.", "request"),
        ("Please hold off until I confirm.", "request"),
        ("Thanks, I understand.", "unspecified"),
    ],
)
def test_recruiter_prompt_uses_latest_candidate_cue(last_text, expected_cue) -> None:
    transcript = (
        "[09:00:00] Candidate: Do weekdays count?\n"
        f"[09:00:10] Candidate: {last_text}\n"
        "[09:00:15] Recruiter: Thanks for that."
    )
    prompt = build_recruiter_prompt("Trigger automatic. Cue {candidate_cue}.", transcript=transcript)
    assert prompt == (
        f"Trigger automatic. Cue {expected_cue}.\n\n"
        f"<transcript>\n{transcript}\n</transcript>"
    )


def test_recruiter_prompt_selects_guidance_from_current_candidate_question() -> None:
    transcript = (
        "[09:00:00] Recruiter: We can discuss remote work later.\n"
        "[09:00:12] Candidate: Who reviews the pay request and who must approve it?"
    )
    prompt = build_recruiter_prompt("{policy_guidance}", transcript=transcript)

    assert "Name the approver and repeat all decisions they approve." in prompt
    assert "For remote schedules" not in prompt
    assert prompt.endswith(f"<transcript>\n{transcript}\n</transcript>")


@mark.parametrize(("question", "guidance"), [
    ("Who would I meet next and how long is the meeting?", "only when requested"),
    ("How many onsite training shifts are required?", "confirm with [verifier]"),
    ("Which annual figure did I give you after correcting it?", "recorded turns answered with None"),
    ("And how long is the call?", "immediately preceding candidate question"),
])
def test_recruiter_prompt_adds_common_grounding_instructions(question, guidance) -> None:
    transcript = f"[09:00:10] Candidate: {question}"
    prompt = build_recruiter_prompt("{policy_guidance}", transcript=transcript)
    assert guidance in prompt


def test_healthcheck() -> None:
    response = client.get("/healthz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_openapi_advertises_the_prefixed_recruitment_routes() -> None:
    paths = client.get("/openapi.json").json()["paths"]
    for suffix in (
        "/documents/context",
        "/evaluate-preparedness",
        "/prepare-ai-tool",
        "/live-call/inference",
        "/live-call/summary",
    ):
        assert "post" in paths[f"/recruitment{suffix}"]
        assert suffix not in paths
    assert "post" in paths["/hermes"]
    assert "get" in paths["/healthz"]


@mark.parametrize("api_url", ["https://hermes.example", "https://hermes.example/v1/"])
def test_hermes_starts_and_continues_a_session(
    monkeypatch: MonkeyPatch, api_url: str
) -> None:
    monkeypatch.setenv("HERMES_API_URL", api_url)
    monkeypatch.setenv("HERMES_API_KEY", "test-key")
    monkeypatch.setenv("HERMES_MODEL", "hermes-agent")

    session_ids: list[str] = []
    resumed_session_id = "hermes-resumed-session"
    expected_turns = iter(
        [
            ("Keep this recruiting context.", "max"),
            ("Keep this synthetic transcript.", "max"),
            ("Suggest the next reply.", "low"),
            ("Reply with ready.", None),
        ]
    )

    def respond(request: httpx2.Request) -> httpx2.Response:
        assert str(request.url) == "https://hermes.example/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer test-key"
        session_id = request.headers["X-Hermes-Session-Id"]
        session_ids.append(session_id)
        prompt, effort = next(expected_turns)
        expected_body = {
            "model": "hermes-agent",
            "messages": [{"role": "user", "content": prompt}],
            "stream": False,
        }
        if effort is not None:
            expected_body["model_options"] = {"reasoning_effort": effort}
        assert json.loads(request.content) == expected_body
        response_session_id = resumed_session_id if len(session_ids) == 1 else session_id
        return httpx2.Response(
            200,
            headers={"X-Hermes-Session-Id": response_session_id},
            json={"choices": [{"message": {"content": "ready"}}]},
        )

    async_client = httpx2.AsyncClient
    monkeypatch.setattr(
        httpx2,
        "AsyncClient",
        lambda **settings: async_client(transport=httpx2.MockTransport(respond), **settings),
    )

    with TestClient(app) as running_app:
        first = running_app.post(
            "/hermes",
            json={"prompt": "Keep this recruiting context.", "reasoning_effort": "max"},
        )
        assert first.status_code == 200
        assert first.json() == {"reply": "ready", "session_id": resumed_session_id}

        transcript = running_app.post(
            "/hermes",
            json={
                "prompt": "Keep this synthetic transcript.",
                "session_id": first.json()["session_id"],
                "reasoning_effort": "max",
            },
        )
        assert transcript.status_code == 200
        assert transcript.json() == first.json()

        reply = running_app.post(
            "/hermes",
            json={
                "prompt": "Suggest the next reply.",
                "session_id": transcript.json()["session_id"],
                "reasoning_effort": "low",
            },
        )
        another = running_app.post("/hermes", json={"prompt": "Reply with ready."})

    assert reply.status_code == another.status_code == 200
    assert reply.json() == first.json()
    new_session, transcript_session, reply_session, another_session = session_ids
    assert UUID(new_session).version == UUID(another_session).version == 4
    assert new_session != another_session
    assert transcript_session == reply_session == resumed_session_id
    assert another.json()["session_id"] == another_session


def test_hermes_rejects_invalid_session_id() -> None:
    response = client.post(
        "/hermes", json={"prompt": "Reply with ready.", "session_id": "bad\r\nid"}
    )

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "session_id"]


@mark.parametrize("field", ["prompt", "recruiter_request"])
def test_live_inference_rejects_manual_request_fields(field: str) -> None:
    response = client.post(
        "/recruitment/live-call/inference",
        json={
            "transcript": "[09:00:00] Candidate: When does the role start?",
            "session_id": "prepared-session",
            "reasoning_effort": "none",
            field: "Use a different response format.",
        },
    )

    assert response.status_code == 422
    issue = response.json()["detail"][0]
    assert issue["type"] == "extra_forbidden"
    assert issue["loc"] == ["body", field]


@mark.parametrize(
    "body",
    [
        {},
        {"transcript": "[09:00:00] Recruiter: What should I ask?"},
        {"transcript": "[09:00:00] Candidate: "},
    ],
)
def test_live_inference_requires_candidate_speech(body: dict[str, str]) -> None:
    response = client.post("/recruitment/live-call/inference", json={"session_id": "prepared-session", **body})
    assert response.status_code == 422


@mark.parametrize("path", ["/recruitment/ws/live", "/ws/live"])
def test_remote_turn_returns_synthetic_answer_and_local_turn_is_silent(path: str) -> None:
    with client.websocket_connect(path) as websocket:
        websocket.send_json(
            {"speaker": "local", "text": "Tell me how I can help today."}
        )
        websocket.send_json(
            {"speaker": "remote", "text": "Can you confirm the next steps?"}
        )

        assert websocket.receive_json() == {
            "type": "answer",
            "text": (
                "Acknowledge the question, provide the relevant synthetic "
                "details, and confirm the next action."
            ),
            "source": "synthetic-playbook#answering-questions",
        }


def test_connection_recovers_after_invalid_message() -> None:
    with client.websocket_connect("/recruitment/ws/live") as websocket:
        websocket.send_text("{not valid JSON")

        error = websocket.receive_json()
        assert error["type"] == "error"
        assert error["error"]["code"] == "invalid_message"
        assert error["error"]["details"]

        websocket.send_json(
            {"speaker": "remote", "text": "We need to plan the follow-up."}
        )

        suggestion = websocket.receive_json()
        assert suggestion["type"] == "next_topic"
        assert suggestion["source"] == "synthetic-playbook#next-steps"


def test_live_session_can_be_used_before_evaluation(
    monkeypatch: MonkeyPatch,
) -> None:
    monkeypatch.setenv("HERMES_API_URL", "https://hermes.example")
    monkeypatch.setenv("HERMES_API_KEY", "test-key")
    documents = {
        "job_listing": "Mock listing. Fixed daytime shifts.",
        "recruitment_flow": "Mock hiring flow. Panel interview follows screening.",
        "resume": "Mock resume. Four years of RN experience. Completed 11\nverified checks.",
    }
    evaluation = {
        "rating": 8,
        "notes": ["Confirm availability."],
        "summary": "Job listing: fixed daytime shifts. Recruitment flow: panel interview.",
    }
    suggestion = {"type": "answer", "text": "The shifts are daytime.", "source": "Job listing"}
    sessions: list[str] = []
    live_session = "prepared-hermes-session"
    local_turn = {"speaker": "local", "text": "Let's discuss the role."}
    remote_acknowledgment = {"speaker": "remote", "text": "Okay, thanks."}
    remote_turn = {"speaker": "remote", "text": "What shift is it?"}

    def respond(request: httpx2.Request) -> httpx2.Response:
        session_id = request.headers["X-Hermes-Session-Id"]
        sessions.append(session_id)
        body = json.loads(request.content)
        prompt = body["messages"][0]["content"]
        turn = len(sessions)
        assert body["model_options"]["reasoning_effort"] == "none"
        if turn == 1:
            references = prompt.split("Recruiting references:\n", 1)[1]
            assert references == "\n\n".join(
                f"<{source}>\n{text}\n</{source}>" for source, text in documents.items()
            )
            session_id = live_session
            reply = "READY"
        elif turn == 4:
            assert json.loads(prompt.split("Documents (JSON): ", 1)[1]) == documents
            reply = json.dumps(
                evaluation | {"outcome_quotes": ["Completed 11 verified checks.", "Completed 75 checks."]}
            )
        else:
            assert session_id == live_session
            assert "return exactly None" in prompt
            assert "return only JSON with type" in prompt
            call_update = json.loads(prompt.split("Call update (JSON): ", 1)[1])
            expected_turns = [local_turn, remote_acknowledgment] if turn == 2 else [remote_turn]
            assert call_update == {"new_transcript_turns": expected_turns}
            reply = (
                " None "
                if turn == 2
                else f"```json\n{json.dumps(suggestion)}\n```"
            )
        return httpx2.Response(
            200,
            headers={"X-Hermes-Session-Id": session_id},
            json={"choices": [{"message": {"content": reply}}]},
        )

    async_client = httpx2.AsyncClient
    monkeypatch.setattr(
        httpx2,
        "AsyncClient",
        lambda **settings: async_client(transport=httpx2.MockTransport(respond), **settings),
    )

    with TestClient(app) as running_app:
        response = running_app.post("/recruitment/prepare-ai-tool", json=documents)
        assert response.status_code == 200
        assert response.json() == {"session_id": live_session}
        assert response.headers["X-Hermes-Session-Id"] == live_session
        assert len(sessions) == 1

        with running_app.websocket_connect(f"/recruitment/ws/live?session_id={live_session}") as websocket:
            websocket.send_json(local_turn)
            websocket.send_json(remote_acknowledgment)
            websocket.send_json({"type": "request_suggestion", "prompt": "What is the shift?"})
            assert websocket.receive_json()["error"]["code"] == "invalid_message"
            assert len(sessions) == 2
            websocket.send_json(remote_turn)
            assert websocket.receive_json() == suggestion

        review = running_app.post("/recruitment/evaluate-preparedness", json=documents)
        assert review.status_code == 200
        assert review.json() == evaluation | {
            "candidate_name": None, "job_title": None, "facility_name": None,
            "summary": evaluation["summary"] + "\n\nCandidate outcomes (Resume)\nCompleted 11 verified checks."
        }
        assert "X-Hermes-Session-Id" not in review.headers

    seed_id, acknowledgment_id, question_id, evaluation_id = sessions
    assert UUID(evaluation_id).version == UUID(seed_id).version == 4
    assert evaluation_id != seed_id
    assert acknowledgment_id == question_id == live_session


def test_invalid_summary_does_not_seed_a_live_session(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setenv("HERMES_API_URL", "https://hermes.example")
    monkeypatch.setenv("HERMES_API_KEY", "test-key")
    requests: list[httpx2.Request] = []

    def respond(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        reply = json.dumps({"rating": 8, "notes": [], "summary": " ", "outcome_quotes": []})
        return httpx2.Response(200, json={"choices": [{"message": {"content": reply}}]})

    async_client = httpx2.AsyncClient
    monkeypatch.setattr(
        httpx2,
        "AsyncClient",
        lambda **settings: async_client(transport=httpx2.MockTransport(respond), **settings),
    )

    with TestClient(app) as running_app:
        response = running_app.post(
            "/recruitment/evaluate-preparedness",
            json={"job_listing": "Mock job", "recruitment_flow": "Mock flow", "resume": "Mock resume"},
        )

    assert response.status_code == 502
    assert response.json() == {"detail": "Hermes returned invalid structured output."}
    assert "X-Hermes-Session-Id" not in response.headers
    assert len(requests) == 1


@mark.parametrize("has_document_identity", [True, False])
def test_draft_preparedness_uses_document_identity_only(
    monkeypatch: MonkeyPatch, has_document_identity: bool,
) -> None:
    monkeypatch.setenv("HERMES_API_URL", "https://hermes.example")
    monkeypatch.setenv("HERMES_API_KEY", "test-key")
    documents = {
        "resume": ("[Resume, page 1]\nElena Marlowe, MSN, PMHNP-BC\nPsychiatric mental health nurse practitioner"
                   if has_document_identity else "[Resume, page 1]\n[No readable text on this page]"),
        "job_listing": ("[Job Listing, page 1]\nNurse Practitioner\nBerks County, PA 19601 | Part-time | In person\n"
                        "Position\nLevel is recruiting an experienced nurse practitioner for a client\n"
                        "counseling center in Berks County." if has_document_identity else ""),
        "recruitment_flow": "Sample candidate: Example Applicant",
    }
    expected_identity = {
        "candidate_name": "Elena Marlowe" if has_document_identity else None,
        "job_title": "Nurse Practitioner" if has_document_identity else None,
        "facility_name": None,
    }
    draft = {"rating": 8, "notes": ["Confirm availability."], "summary": "Elena Marlowe is ready for a screen."}
    requests = []

    def respond(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        prompt = json.loads(request.content)["messages"][0]["content"]
        assert json.loads(prompt.split("Documents (JSON): ", 1)[1]) == documents
        return httpx2.Response(200, json={"choices": [{"message": {
            "content": json.dumps(draft | {"outcome_quotes": []}),
        }}]})

    async_client = httpx2.AsyncClient
    monkeypatch.setattr(httpx2, "AsyncClient", lambda **settings: async_client(
        transport=httpx2.MockTransport(respond), **settings,
    ))
    with TestClient(app) as app_client:
        response = app_client.post("/recruitment/evaluate-preparedness", json=documents)
    assert response.status_code == 200
    assert response.json() == draft | expected_identity
    assert len(requests) == 1


@mark.parametrize("review_behavior", ["reply", "cancel-once", "timeout"])
def test_structured_preparedness_keeps_source_qualifiers(
    monkeypatch: MonkeyPatch, review_behavior: str
) -> None:
    monkeypatch.setenv("HERMES_API_URL", "https://hermes.example")
    monkeypatch.setenv("HERMES_API_KEY", "test-key")
    documents = {
        "resume": (
            "Candidate: Ari Cruz\nExample Company\nOperations Manager March 2023 - Present\n"
            "• Reduced first response from 41 to 23 minutes. Support owned closure and did not verify savings."
        ),
        "job_listing": (
            "[Job Listing, page 1]\nClinical Operations Director | Suncrest Valley Health\n"
            "[Job Listing, page 2]\nBase and annual incentive\nAnnual base is $120,000 to $145,000.\n"
            "Onsite and remote eligibility\nThe first 32 calendar days are onsite. "
            "Remote work requires written approval.\n"
            "Stage 2 | Director interview\nThe next interview is 35 minutes on Microsoft Teams."
        ),
        "recruitment_flow": "The sign-on example concerns a different applicant.",
    }

    sessions = []

    def respond(request: httpx2.Request) -> httpx2.Response:
        sessions.append(request.headers["X-Hermes-Session-Id"])
        prompt = json.loads(request.content)["messages"][0]["content"]
        assert "up to four screening checks" in prompt
        if review_behavior == "timeout":
            raise httpx2.ReadTimeout("Timed out.", request=request)
        if review_behavior == "cancel-once" and len(sessions) == 1:
            return httpx2.Response(200, json={
                "choices": [{"message": {"content": "Cancelled."}, "finish_reason": "cancelled"}],
            })
        return httpx2.Response(200, json={
            "choices": [{"message": {"content": '{"rating":9,"notes":["Verify direct reports."]}'}}],
        })

    async_client = httpx2.AsyncClient
    monkeypatch.setattr(httpx2, "AsyncClient", lambda **settings: async_client(
        transport=httpx2.MockTransport(respond), **settings,
    ))
    with TestClient(app) as app_client:
        response = app_client.post("/recruitment/evaluate-preparedness", json=documents)

    assert response.status_code == 200
    assert len(sessions) == len(set(sessions)) == 1 + (review_behavior == "cancel-once")
    review = response.json()
    assert review["candidate_name"] == "Ari Cruz"
    assert review["job_title"] == "Clinical Operations Director"
    assert review["facility_name"] == "Suncrest Valley Health"
    summary = review["summary"]
    if review_behavior == "timeout":
        assert response.json()["rating"] == 6
        assert "Readiness rating based on available document coverage." in summary
    else:
        assert response.json()["notes"] == ["Verify direct reports."]
    assert "Operations Manager March 2023 - Present" in summary
    assert "Support owned closure and did not verify savings." in summary
    assert "32 calendar days are onsite. Remote work requires written approval." in summary
    assert "Job Listing p. 2" in summary


def test_live_session_initializes_while_evaluation_is_pending(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setenv("HERMES_API_URL", "https://hermes.example")
    monkeypatch.setenv("HERMES_API_KEY", "test-key")
    documents = {"job_listing": "Mock job", "recruitment_flow": "Mock flow", "resume": "Mock resume"}
    evaluation_started = Event()
    release_evaluation = Event()
    acknowledgment = "[09:00:00] Candidate: Thanks."
    unfinished = "[09:00:02] Candidate: I wanted to ask..."
    question = "[09:00:05] Candidate: When does the role start?"
    unknown = "[09:00:09] Candidate: Is parking covered?"
    answer = "I'll check with the hiring manager."
    expected_live_turns = iter([
        (acknowledgment, "acknowledgment", "none", "I can help."),
        (unfinished, "unfinished", "none", "I can help."),
        (question, "question", "low", answer),
        (unknown, "question", "none", "None"),
    ])

    async def respond(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        prompt = body["messages"][0]["content"]
        session_id = request.headers["X-Hermes-Session-Id"]
        if "Documents (JSON): " in prompt:
            evaluation_started.set()
            assert await asyncio.to_thread(release_evaluation.wait, 5)
            text = json.dumps({"rating": 8, "notes": [], "summary": "Mock review.", "outcome_quotes": []})
        elif "Recruiting references:\n" in prompt:
            text = "READY"
        else:
            transcript, cue, effort, text = next(expected_live_turns)
            assert prompt.startswith(f"Trigger automatic. Candidate cue {cue}.")
            assert f"<transcript>\n{transcript}\n</transcript>" in prompt
            assert "<recruiter_request>" not in prompt
            assert body["model_options"]["reasoning_effort"] == effort
            if cue in {"acknowledgment", "unfinished"}:
                assert "Record this transcript in the call context." in prompt
        return httpx2.Response(
            200,
            headers={"X-Hermes-Session-Id": session_id},
            json={"choices": [{"message": {"content": text}}]},
        )

    async_client = httpx2.AsyncClient
    monkeypatch.setattr(
        httpx2,
        "AsyncClient",
        lambda **settings: async_client(transport=httpx2.MockTransport(respond), **settings),
    )

    with TestClient(app) as running_app, ThreadPoolExecutor(max_workers=1) as executor:
        pending = executor.submit(running_app.post, "/recruitment/evaluate-preparedness", json=documents)
        try:
            assert evaluation_started.wait(5)
            prepared = running_app.post("/recruitment/prepare-ai-tool", json=documents)
            assert prepared.status_code == 200
            session_id = prepared.headers["X-Hermes-Session-Id"]
            live = running_app.post(
                "/recruitment/live-call/inference",
                json={"session_id": session_id, "transcript": acknowledgment},
            )
            assert live.status_code == 200
            assert live.json() == {"session_id": session_id, "reply": "None"}
            recorded = running_app.post(
                "/recruitment/live-call/inference",
                json={"session_id": live.json()["session_id"], "transcript": unfinished},
            )
            assert recorded.status_code == 200
            assert recorded.json() == {"session_id": session_id, "reply": "None"}
            followup = running_app.post(
                "/recruitment/live-call/inference",
                json={
                    "session_id": recorded.json()["session_id"],
                    "transcript": question,
                    "reasoning_effort": "low",
                },
            )
            assert followup.status_code == 200
            assert followup.json() == {"session_id": session_id, "reply": answer}
            check = running_app.post(
                "/recruitment/live-call/inference",
                json={"session_id": followup.json()["session_id"], "transcript": unknown},
            )
            assert check.status_code == 200
            assert check.json() == {
                "session_id": session_id,
                "reply": "I'll check and get back to you.",
            }
            assert not pending.done()
        finally:
            release_evaluation.set()
        assert pending.result(timeout=5).status_code == 200
