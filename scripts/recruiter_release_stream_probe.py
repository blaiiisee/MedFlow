"""Compare completed Hermes output with and without streaming on a tuning fixture."""

import argparse
import json
import os
from pathlib import Path
from time import perf_counter_ns

import httpx2
from dotenv import dotenv_values

from medflow.document_text import extract_pdf_pages
from medflow.recruiter_prompt import (
    RECORD_ONLY_CUES, RECORD_ONLY_PROMPT, RECRUITER_PROMPT_TEMPLATE,
    REQUEST_CUE_PROMPT, UNSPECIFIED_CUE_PROMPT, build_recruiter_prompt, candidate_cue,
)
from recruiter_benchmark import ROOT, SESSION_HEADER, serve_medflow
from recruiter_release_capture import document_payload, elapsed_ms, read_json, request, sha256
from recruiter_release_score import timings


def prompt_for(transcript):
    cue = candidate_cue(transcript)
    template = {
        "request": REQUEST_CUE_PROMPT,
        "unspecified": UNSPECIFIED_CUE_PROMPT,
        **dict.fromkeys(RECORD_ONLY_CUES, RECORD_ONLY_PROMPT),
    }.get(cue, RECRUITER_PROMPT_TEMPLATE)
    return cue, build_recruiter_prompt(template, transcript=transcript, cue=cue)


def measure(client, url, key, session, body):
    start = perf_counter_ns()
    record = {}
    text = []
    try:
        with client.stream("POST", url, headers={
            "Authorization": f"Bearer {key}", SESSION_HEADER: session,
        }, json=body) as response:
            record.update(
                status=response.status_code, http_version=response.http_version,
                session_continued=response.headers.get(SESSION_HEADER) == session,
                headers_ms=elapsed_ms(start),
            )
            if response.status_code != 200:
                return record
            if not body["stream"]:
                response.read()
                choice = response.json()["choices"][0]
                text.append(choice["message"]["content"])
                record.update(finish_reason=choice.get("finish_reason"), complete_ms=elapsed_ms(start))
            else:
                for line in response.iter_lines():
                    if line == "data: [DONE]":
                        record["done_ms"] = elapsed_ms(start)
                        break
                    if not line.startswith("data:"):
                        continue
                    event = json.loads(line.removeprefix("data:").strip())
                    for choice in event.get("choices", []):
                        content = choice.get("delta", {}).get("content")
                        if content:
                            if not text:
                                record["first_text_ms"] = elapsed_ms(start)
                            text.append(content)
                        if reason := choice.get("finish_reason"):
                            record.update(finish_reason=reason, complete_ms=elapsed_ms(start))
    except (httpx2.RequestError, ValueError, IndexError, KeyError) as error:
        record["error"] = type(error).__name__
    record["reply"] = "".join(text)
    record["valid"] = bool(record.get("session_continued") and record.get("complete_ms") and text
                           and record.get("finish_reason") not in {"error", "cancelled", "length"}
                           and (not body["stream"] or record.get("done_ms")))
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Use a fresh output file.")
    fixture = args.fixture
    settings = dotenv_values(".env") | dict(os.environ)
    url = (settings.get("HERMES_API_URL") or "").strip().rstrip("/")
    key = (settings.get("HERMES_API_KEY") or "").strip()
    if not url or not key:
        parser.error("Set HERMES_API_URL and HERMES_API_KEY as for MedFlow.")
    if not url.endswith("/v1"):
        url += "/v1"
    transcripts = [turn["transcript"] for turn in read_json(fixture)["turns"] if turn["trigger"] == "automatic"]
    docs = document_payload(fixture.parent, {
        "resume": "resume.pdf", "job_listing": "job-listing.pdf", "recruitment_flow": "recruitment-flow.pdf",
    }, extractor=extract_pdf_pages)
    rows = []
    with serve_medflow(ROOT) as app_client, httpx2.Client(timeout=20, trust_env=False) as client:
        sessions = {}
        for stream in (False, True):
            _, sessions[stream] = request(app_client, "/recruitment/prepare-ai-tool", docs)
        if not all(sessions.values()) or sessions[False] == sessions[True]:
            raise RuntimeError("Could not prepare distinct sessions.")
        for turn_id, transcript in enumerate(transcripts, 1):
            cue, prompt = prompt_for(transcript)
            for stream in ((False, True) if turn_id % 2 else (True, False)):
                record = measure(client, url + "/chat/completions", key, sessions[stream], {
                    "model": settings.get("HERMES_MODEL") or "hermes-agent",
                    "messages": [{"role": "user", "content": prompt}],
                    "model_options": {"reasoning_effort": "none"},
                    "stream": stream,
                })
                rows.append({"turn": turn_id, "cue": cue, "stream": stream, **record})
    report = {
        "scope": "Direct Hermes transport diagnostic on the same tuning call in two separately prepared sessions. "
                 "Only complete terminal results count. This is not an audio or accuracy gate.",
        "fixture_sha256": sha256(fixture), "records": rows,
        "complete": {
            mode: timings([(r.get("complete_ms"), r.get("valid", False)) for r in rows if r["stream"] == streaming])
            for mode, streaming in (("buffered", False), ("streamed", True))
        },
    }
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["complete"], indent=2))


if __name__ == "__main__":
    main()
