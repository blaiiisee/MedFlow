"""Replay synthetic recruiter screens through MedFlow's public HTTP routes."""

import argparse
import json
import os
import re
import socket
import subprocess
import sys
from contextlib import contextmanager
from math import ceil
from pathlib import Path
from statistics import median
from time import perf_counter, sleep

import httpx2

from medflow.recruiter_prompt import build_recruiter_prompt


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "public" / "recruiter-benchmark"
SCENARIOS = (
    "referral-operations",
    "credentialing-operations",
    "nj-crna",
    "nj-anesthesiologist",
)
SESSION_HEADER = "X-Hermes-Session-Id"
REDACTED_SESSION = "<live-session-id>"


@contextmanager
def serve_medflow(source):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    env = os.environ.copy()
    env["PYTHONPATH"] = str(source / "src")
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "medflow.main:app", "--host", "127.0.0.1",
         "--port", str(port), "--log-level", "warning", "--no-access-log"],
        cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    try:
        with httpx2.Client(base_url=f"http://127.0.0.1:{port}", timeout=280.0, trust_env=False) as client:
            deadline = perf_counter() + 15
            while server.poll() is None and perf_counter() < deadline:
                try:
                    ready = client.get("/healthz", timeout=1.0).json() == {"status": "ok"}
                except (httpx2.TransportError, ValueError):
                    ready = False
                if ready:
                    yield client
                    return
                sleep(0.15)
            raise RuntimeError("MedFlow did not reach /healthz.")
    finally:
        if server.poll() is None:
            server.terminate()
        server.wait(timeout=15)


def extract_pdf(path, label):
    text = subprocess.check_output(
        ["pdftotext", "-q", "-raw", "-enc", "UTF-8", str(path), "-"], encoding="utf-8",
    )
    pages = [page.strip() for page in text.split("\f") if page.strip()]
    return "\n\n".join(f"[{label}, page {number}]\n{page}" for number, page in enumerate(pages, 1))


def load_scenario(slug):
    folder = FIXTURES / slug
    fixture = json.loads((folder / "replay.json").read_text(encoding="utf-8"))
    documents = {
        "job_listing": extract_pdf(folder / "job-listing.pdf", "Job Listing"),
        "recruitment_flow": (folder / "recruitment-flow.txt").read_text(encoding="utf-8"),
        "resume": extract_pdf(folder / "resume.pdf", "Resume"),
    }
    assert all(documents.values()), slug
    return fixture, documents


def live_prompt(template, turn, combined):
    if combined:
        prompt = template.replace("{trigger}", turn["trigger"])
        return f"{prompt}\n\n" + (
            f"Recruiter's explicit request: {turn['request']}"
            if turn["trigger"] == "manual" else turn["transcript"]
        )
    return build_recruiter_prompt(
        template,
        trigger=turn["trigger"],
        transcript=turn.get("transcript", ""),
        recruiter_request=turn.get("request", ""),
    )


def post(client, path, body):
    start = perf_counter()
    response = client.post(path, json=body)
    elapsed_ms = round((perf_counter() - start) * 1000, 1)
    return response, elapsed_ms


def score(turn, reply):
    reply = (reply or "").strip()
    if turn["expect"] == "None":
        return reply == "None", reply == "None"
    format_pass = (
        bool(reply) and reply != "None"
        and not re.search(r"\n|`|^\[\d{2}:|^(?:recruiter|candidate):", reply, re.I)
    )
    fact_pass = all(re.search(pattern, reply, re.I) for pattern in turn["required"]) and not any(
        re.search(pattern, reply, re.I) for pattern in turn["forbidden"]
    )
    return fact_pass, format_pass


def stats(turns):
    times = sorted(turn["latency_ms"] for turn in turns)
    if not times:
        return {}
    reply_lengths = [
        len(turn["reply"].split()) for turn in turns
        if turn["reply"] and turn["reply"].strip() != "None"
    ]
    return {
        "requests": len(times),
        "passed": sum(turn["passed"] for turn in turns),
        "silence_expected": sum(turn["expect"] == "None" for turn in turns),
        "silence_passed": sum(turn["expect"] == "None" and turn["passed"] for turn in turns),
        "median_ms": round(median(times), 1),
        "p95_ms": times[ceil(len(times) * 0.95) - 1],
        "max_ms": times[-1],
        "under_1000_ms": sum(ms < 1000 for ms in times),
        "under_2000_ms": sum(ms < 2000 for ms in times),
        "suggestions_at_most_12_words": sum(length <= 12 for length in reply_lengths),
        "suggestions_over_15_words": sum(length > 15 for length in reply_lengths),
        "max_suggestion_words": max(reply_lengths, default=0),
    }


def run_scenario(client, slug, template, combined, live_endpoint, result, save):
    fixture, documents = load_scenario(slug)
    result.update(role=fixture["role"], candidate=fixture["candidate"], documents=documents, turns=[])
    endpoint = "/evaluate-preparedness" if combined else "/prepare-ai-tool"
    print(f"{slug}: {endpoint}", flush=True)
    prepared, elapsed = post(client, endpoint, documents)
    live_id = prepared.headers.get(SESSION_HEADER)
    preparation_result = prepared.json()
    if preparation_result.get("session_id"):
        assert preparation_result["session_id"] == live_id
        preparation_result["session_id"] = REDACTED_SESSION
    result["context_available"] = {
        "path": endpoint, "status": prepared.status_code, "latency_ms": elapsed,
        "session_header_present": bool(live_id), "response": preparation_result,
    }
    print(f"{slug}: context available in {elapsed:.1f} ms (HTTP {prepared.status_code})", flush=True)
    save()
    prepared.raise_for_status()
    assert live_id, "Missing prepared session ID"

    for number, turn in enumerate(fixture["turns"], 1):
        body = {"prompt": live_prompt(template, turn, combined), "session_id": live_id, "reasoning_effort": "none"}
        response, elapsed = post(client, live_endpoint, body)
        data = response.json()
        reply = data.get("reply")
        returned_id = data.get("session_id")
        facts, formatting = score(turn, reply)
        passed = response.status_code == 200 and facts and formatting and bool(returned_id)
        result["turns"].append({
            "number": number, "name": turn["name"], "trigger": turn["trigger"],
            "expect": turn["expect"], "path": live_endpoint,
            "request": body | {"session_id": REDACTED_SESSION},
            "status": response.status_code, "session_id_unchanged": bool(returned_id and returned_id == live_id),
            "latency_ms": elapsed, "reply": reply, "fact_pass": facts, "format_pass": formatting, "passed": passed,
            **({"error": data.get("detail")} if not response.is_success else {}),
        })
        print(f"  {number:02} {elapsed:7.1f} ms {'PASS' if passed else 'MISS'} | {turn['name']} | {reply or data.get('detail')}", flush=True)
        if returned_id:
            live_id = returned_id
        save()

    result["live_stats"] = stats(result["turns"])
    save()
    if not combined:
        evaluation, elapsed = post(client, "/evaluate-preparedness", documents)
        result["evaluation"] = {
            "path": "/evaluate-preparedness", "status": evaluation.status_code, "latency_ms": elapsed,
            "live_header_present": SESSION_HEADER in evaluation.headers, "response": evaluation.json(),
        }
        print(f"{slug}: independent evaluation in {elapsed:.1f} ms (HTTP {evaluation.status_code})", flush=True)
        save()
        evaluation.raise_for_status()
        assert SESSION_HEADER not in evaluation.headers


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path, help="Path for request, reply, and timing evidence")
    parser.add_argument("--source", type=Path, default=ROOT, help="App tree to start (defaults to this repository)")
    parser.add_argument("--combined", action="store_true", help="Compare with the old combined endpoint")
    parser.add_argument("--scenario", choices=SCENARIOS, action="append", help="Replay just the selected pair(s)")
    options = parser.parse_args()
    source = options.source.resolve()
    agents = (source / "AGENTS.md").read_text(encoding="utf-8")
    template = agents.split("## Standard live-call recruiter prompt", 1)[1].split("```text\n", 1)[1].split("\n```", 1)[0]
    results = {
        "workflow": "combined" if options.combined else "separate",
        "method": "Sequential HTTP calls through a local Uvicorn process using the configured Hermes service. Full response latency, excluding transcript offsets, audio, and VAD. Nearest-rank p95. Session IDs redacted.",
        "live_prompt_template": template,
        "scenarios": {},
    }
    options.output.parent.mkdir(parents=True, exist_ok=True)

    def save():
        options.output.write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    with serve_medflow(source) as client:
        live_endpoint = "/live-call/inference"
        paths = client.get("/openapi.json").raise_for_status().json()["paths"]
        if live_endpoint not in paths:
            live_endpoint = "/hermes"
        for slug in options.scenario or SCENARIOS:
            result = results["scenarios"].setdefault(slug, {})
            run_scenario(client, slug, template, options.combined, live_endpoint, result, save)
    results["live_stats"] = stats([
        turn for scenario in results["scenarios"].values() for turn in scenario["turns"]
    ])
    save()
    print(json.dumps(results["live_stats"], indent=2), flush=True)
    print(options.output.resolve(), flush=True)


if __name__ == "__main__":
    main()
