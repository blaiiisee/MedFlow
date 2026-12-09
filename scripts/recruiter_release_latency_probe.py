"""Measure the local live endpoint round trip with an immediate local upstream."""

import argparse
import json
import os
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from recruiter_benchmark import ROOT, SESSION_HEADER, serve_medflow
from recruiter_release_capture import request
from recruiter_release_score import timings


class ImmediateHermes(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True
    response = json.dumps({"choices": [{"message": {"content": "I'll check and get back to you."}}]}).encode()

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", "0")))
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(self.response)))
        self.send_header(SESSION_HEADER, self.headers[SESSION_HEADER])
        self.end_headers()
        self.wfile.write(self.response)

    def log_message(self, *args):
        pass


@contextmanager
def immediate_upstream():
    with ThreadingHTTPServer(("127.0.0.1", 0), ImmediateHermes) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        settings = {"HERMES_API_URL": f"http://127.0.0.1:{server.server_port}", "HERMES_API_KEY": "local-probe"}
        previous = {key: os.environ.get(key) for key in settings}
        os.environ.update(settings)
        try:
            yield
        finally:
            server.shutdown()
            thread.join()
            for key, value in previous.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--samples", type=int, default=100)
    args = parser.parse_args()
    if not 1 <= args.samples <= 3600 or args.output.exists():
        parser.error("Use a fresh output file and a sample count from 1 to 3,600.")
    with immediate_upstream(), serve_medflow(ROOT) as client:
        _, session = request(client, "/recruitment/prepare-ai-tool", {
            "resume": "Synthetic resume.", "job_listing": "Synthetic listing.", "recruitment_flow": "",
        })
        if not session:
            raise RuntimeError("Local upstream probe did not initialize a session.")
        rows = []
        for index in range(args.samples):
            result, session = request(client, "/recruitment/live-call/inference", {
                "session_id": session, "reasoning_effort": "none",
                "transcript": f"[11:{index // 60:02}:{index % 60:02}] Candidate: Is parking covered?",
            })
            if not result.get("session_continued"):
                raise RuntimeError(f"Local probe iteration {index} lost session continuity.")
            rows.append(result)
    metrics = timings([(item["latency_ms"], item["status"] == 200) for item in rows])
    args.output.write_text(json.dumps({
        "scope": "Immediate local stub. Includes the local HTTP round trip, prompt construction and parsing. No model inference.",
        "timing": metrics,
        "records": rows,
    }, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    main()
