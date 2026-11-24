from fastapi.testclient import TestClient

from medflow.main import app


client = TestClient(app)


def test_healthcheck() -> None:
    response = client.get("/healthz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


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
