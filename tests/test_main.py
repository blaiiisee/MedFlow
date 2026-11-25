import json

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
def test_hermes_forwards_a_prompt_and_returns_the_reply(
    monkeypatch: MonkeyPatch, api_url: str
) -> None:
    monkeypatch.setenv("HERMES_API_URL", api_url)
    monkeypatch.setenv("HERMES_API_KEY", "test-key")
    monkeypatch.setenv("HERMES_MODEL", "hermes-agent")

    def respond(request: httpx2.Request) -> httpx2.Response:
        assert str(request.url) == "https://hermes.example/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer test-key"
        assert json.loads(request.content) == {
            "model": "hermes-agent",
            "messages": [{"role": "user", "content": "Reply with ready."}],
            "stream": False,
        }
        return httpx2.Response(200, json={"choices": [{"message": {"content": "ready"}}]})

    async_client = httpx2.AsyncClient
    monkeypatch.setattr(
        httpx2,
        "AsyncClient",
        lambda **settings: async_client(transport=httpx2.MockTransport(respond), **settings),
    )

    response = client.post("/hermes", json={"prompt": "Reply with ready."})

    assert response.status_code == 200
    assert response.text == "ready"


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
