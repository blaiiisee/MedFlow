"""Check HTTP recovery without exhausting the workstation's shared GPU."""

import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from service import app


class FailureTests(unittest.TestCase):
    def test_worker_releases_slot_after_errors(self):
        token = "synthetic-test-key-with-32-characters"
        result = {"page_count": 1, "pages": [], "warnings": [], "markdown": ""}
        with (
            patch.dict(os.environ, {"PADDLEOCR_API_KEY": token}),
            patch("engine.initialize", return_value=object()),
            patch("engine.extract", side_effect=[MemoryError(), RuntimeError("private test detail"), result]),
            TestClient(app, client=("127.0.0.1", 50000)) as api,
        ):
            for expected in (503, 500, 200):
                response = api.post("/extract", files={"file": ("synthetic.pdf", b"%PDF-")},
                                    headers={"Authorization": f"Bearer {token}"})
                self.assertEqual(response.status_code, expected)
                self.assertNotIn("private test detail", response.text)
                self.assertTrue(api.get("/health").json()["ready"])


if __name__ == "__main__":
    unittest.main()
