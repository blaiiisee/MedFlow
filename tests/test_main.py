import json
from uuid import UUID

import httpx2
from fastapi.testclient import TestClient
from pytest import MonkeyPatch, mark

from medflow.main import app


client = TestClient(app)


def test_healthcheck() -> None:
    response = client.get("/healthz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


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

    first = client.post(
        "/hermes",
        json={"prompt": "Keep this recruiting context.", "reasoning_effort": "max"},
    )

    assert first.status_code == 200
    assert first.json() == {"reply": "ready", "session_id": resumed_session_id}

    transcript = client.post(
        "/hermes",
        json={
            "prompt": "Keep this synthetic transcript.",
            "session_id": first.json()["session_id"],
            "reasoning_effort": "max",
        },
    )
    assert transcript.status_code == 200
    assert transcript.json() == first.json()

    reply = client.post(
        "/hermes",
        json={
            "prompt": "Suggest the next reply.",
            "session_id": transcript.json()["session_id"],
            "reasoning_effort": "low",
        },
    )
    another = client.post("/hermes", json={"prompt": "Reply with ready."})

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


def test_remote_turn_returns_synthetic_answer_and_local_turn_is_silent() -> None:
    with client.websocket_connect("/ws/live") as websocket:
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
    with client.websocket_connect("/ws/live") as websocket:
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


def test_preparedness_seeds_live_suggestions_on_a_separate_session(
    monkeypatch: MonkeyPatch,
) -> None:
    monkeypatch.setenv("HERMES_API_URL", "https://hermes.example")
    monkeypatch.setenv("HERMES_API_KEY", "test-key")
    documents = {
        "job_listing": "Mock listing. Fixed daytime shifts.",
        "recruitment_flow": "Mock hiring flow. Panel interview follows screening.",
        "resume": "Mock resume. Four years of RN experience.",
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
    remote_turn = {"speaker": "remote", "text": "What shift is it?"}

    def respond(request: httpx2.Request) -> httpx2.Response:
        session_id = request.headers["X-Hermes-Session-Id"]
        sessions.append(session_id)
        body = json.loads(request.content)
        prompt = body["messages"][0]["content"]
        turn = len(sessions)
        assert body["model_options"]["reasoning_effort"] == ("high" if turn == 1 else "none")
        if turn == 1:
            assert json.loads(prompt.split("Documents (JSON): ", 1)[1]) == documents
            reply = json.dumps(evaluation)
        elif turn == 2:
            assert json.loads(prompt.split("Briefing (JSON): ", 1)[1]) == evaluation["summary"]
            session_id = live_session
            reply = "READY"
        else:
            assert session_id == live_session
            call_update = json.loads(prompt.split("Call update (JSON): ", 1)[1])
            expected_update = (
                {"new_transcript_turns": [local_turn, remote_turn], "recruiter_request": None}
                if turn == 3
                else {"new_transcript_turns": [], "recruiter_request": "What is the shift?"}
            )
            assert call_update == expected_update
            reply = f"```json\n{json.dumps(suggestion)}\n```"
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

    response = client.post("/evaluate-preparedness", json=documents)

    assert response.status_code == 200
    assert response.json() == evaluation
    assert response.headers["X-Hermes-Session-Id"] == live_session
    assert client.post("/prepare-ai-tool", json=documents).status_code == 404
    with client.websocket_connect(f"/ws/live?session_id={live_session}") as websocket:
        websocket.send_json(local_turn)
        websocket.send_json(remote_turn)
        assert websocket.receive_json() == suggestion

        websocket.send_json({"type": "request_suggestion", "prompt": "What is the shift?"})
        assert websocket.receive_json() == suggestion

    evaluation_id, seed_id, automatic_id, manual_id = sessions
    assert UUID(evaluation_id).version == UUID(seed_id).version == 4
    assert evaluation_id != seed_id
    assert automatic_id == manual_id == live_session


def test_invalid_summary_does_not_seed_a_live_session(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setenv("HERMES_API_URL", "https://hermes.example")
    monkeypatch.setenv("HERMES_API_KEY", "test-key")
    requests: list[httpx2.Request] = []

    def respond(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        reply = json.dumps({"rating": 8, "notes": [], "summary": " "})
        return httpx2.Response(200, json={"choices": [{"message": {"content": reply}}]})

    async_client = httpx2.AsyncClient
    monkeypatch.setattr(
        httpx2,
        "AsyncClient",
        lambda **settings: async_client(transport=httpx2.MockTransport(respond), **settings),
    )

    response = client.post(
        "/evaluate-preparedness",
        json={"job_listing": "Mock job", "recruitment_flow": "Mock flow", "resume": "Mock resume"},
    )

    assert response.status_code == 502
    assert response.json() == {"detail": "Hermes returned invalid structured output."}
    assert "X-Hermes-Session-Id" not in response.headers
    assert len(requests) == 1
