from fastapi.testclient import TestClient
from pytest import mark

from medflow.main import app
from medflow.ocr_client import LABELS


@mark.parametrize("path", ["/recruitment/documents/context", "/documents/context"])
def test_uploaded_context_has_physical_pages_and_empty_marker(monkeypatch, path):
    import httpx2

    monkeypatch.setenv("PADDLEOCR_BASE_URL", "http://127.0.0.1:8001")
    monkeypatch.setenv("PADDLEOCR_API_KEY", "synthetic-key")
    async def post(client, url, *, files):
        assert url == "http://127.0.0.1:8001/extract"
        assert client.headers["authorization"] == "Bearer synthetic-key"
        assert files["file"][1].read() == b"synthetic"
        return httpx2.Response(200, request=httpx2.Request("POST", url), json={
            "status": "ok", "page_count": 2, "pages": [
                {"page": 1, "markdown": "# Scope of role\n\nSchedule interviews."},
                {"page": 2, "markdown": ""}]})
    monkeypatch.setattr(httpx2.AsyncClient, "post", post)
    with TestClient(app) as client:
        res = client.post(path, files={key: ("sample.pdf", b"synthetic") for key in LABELS})
    assert res.status_code == 200
    for key, label in LABELS.items():
        assert res.json()[key] == (f"[{label}, page 1]\nScope of role\nSchedule interviews.\n\n"
                                   f"[{label}, page 2]\n[No readable text on this page]")


def test_context_rejects_public_destination(monkeypatch):
    monkeypatch.setenv("PADDLEOCR_BASE_URL", "https://example.org")
    with TestClient(app) as client:
        assert client.post("/recruitment/documents/context").status_code == 503
