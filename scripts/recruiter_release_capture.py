"""Capture recruiter release replay responses before grading them."""

import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path
from time import perf_counter_ns, sleep

import httpx2

from medflow.document_text import extract_pdf_pages
from recruiter_benchmark import FIXTURES, ROOT, SESSION_HEADER, extract_pdf, serve_medflow
from recruiter_workflow_benchmark import SCENARIOS


PRE_MANIFEST = ROOT / "tests" / "fixtures" / "inputs" / "recruiter-precall-holdout" / "v1" / "packets.json"
FIELDS = {"resume": "Resume", "job_listing": "Job Listing", "recruitment_flow": "Recruitment Flow"}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def elapsed_ms(start):
    return round((perf_counter_ns() - start) / 1_000_000, 3)


def request(client, route, payload):
    start = perf_counter_ns()
    try:
        response = client.post(route, json=payload)
    except httpx2.TimeoutException:
        return {"status": None, "latency_ms": elapsed_ms(start), "error": "client_timeout"}, None
    except httpx2.TransportError as error:
        return {"status": None, "latency_ms": elapsed_ms(start), "error": type(error).__name__}, None
    timing = elapsed_ms(start)
    try:
        data = response.json()
    except ValueError:
        data = {"unparsed": response.text}
    session = data.pop("session_id", None)
    header = response.headers.get(SESSION_HEADER)
    return {
        "status": response.status_code, "latency_ms": timing, "response": data,
        "session_returned": bool(session), "session_header_present": bool(header),
        "session_header_matches_body": bool(header and header == session),
        "session_continued": bool(session and session == payload.get("session_id")),
    }, header or session


def physical_pages(path):
    """Inspect native text coverage off the timed path without changing baseline inputs."""
    info = subprocess.check_output(["pdfinfo", str(path)], encoding="utf-8", errors="replace")
    pages = int(re.search(r"(?m)^Pages:\s*(\d+)$", info)[1])
    raw = subprocess.check_output(
        ["pdftotext", "-q", "-raw", "-enc", "UTF-8", str(path), "-"], encoding="utf-8",
    )
    return {
        "physical_pages": pages,
        "native_empty_pages": [i for i, page in enumerate(raw.split("\f")[:pages], 1) if not page.strip()],
        "ocr": "off",
    }


def document_payload(folder, files, *, extractor=extract_pdf):
    documents = {}
    for field, label in FIELDS.items():
        filename = files.get(field)
        if not filename:
            documents[field] = ""
            continue
        path = folder / filename
        documents[field] = extractor(path, label) if path.suffix == ".pdf" else path.read_text(encoding="utf-8")
    return documents


def workflow_document_files(folder):
    return {
        field: next((f"{stem}.{extension}" for extension in ("pdf", "txt")
                     if (folder / f"{stem}.{extension}").is_file()), None)
        for field, stem in (("resume", "resume"), ("job_listing", "job-listing"), ("recruitment_flow", "recruitment-flow"))
    }


def run_case(client, case, record, save, *, initialize, extractor, numbered_turns=False):
    start = perf_counter_ns()
    folder, files = case["folder"], case["files"]
    try:
        documents = document_payload(folder, files, extractor=extractor)
    except (OSError, subprocess.SubprocessError) as error:
        record.update(extraction_ms=elapsed_ms(start), extraction_error=type(error).__name__)
        save()
        return
    record["extraction_ms"] = elapsed_ms(start)
    result, _ = request(client, "/recruitment/evaluate-preparedness", documents)
    record.update(
        pre_call=result, document_processing_to_result_ms=elapsed_ms(start),
        input_sha256=hashlib.sha256(json.dumps(documents, ensure_ascii=False, sort_keys=True).encode()).hexdigest(),
        body_lengths={key: len(value) for key, value in documents.items()},
    )
    save()
    print(f"{record['case']} {record['round']} pre {result['status']} {record['document_processing_to_result_ms']} ms", flush=True)

    if initialize:
        # The public workflow initializes from the same documents independently.
        prepared, session = request(client, "/recruitment/prepare-ai-tool", documents)
        record.update(preparation=prepared, document_processing_to_live_ready_ms=elapsed_ms(start))
        save()
    if case["type"] == "pre":
        record["extraction_provenance"] = {
            key: physical_pages(folder / name) if name else {"missing_file": True}
            for key, name in files.items()
        }
        save()
        return

    fixture = case["fixture"]
    turns = [turn["transcript"] for turn in fixture["turns"] if turn["trigger"] == "automatic"]
    record["live_call"] = []
    for number, transcript in enumerate(turns, 1):
        if session and prepared["status"] == 200 and prepared["session_header_matches_body"]:
            payload = {
                "session_id": session, "reasoning_effort": "none", "transcript": transcript,
            }
            if numbered_turns:
                payload["turn_id"] = number
            live, next_session = request(client, "/recruitment/live-call/inference", payload)
            if next_session:
                session = next_session
        else:
            live = {"status": None, "latency_ms": None, "error": "dropped_without_prepared_session"}
        live["turn"] = number
        record["live_call"].append(live)
        save()
    transcript = "\n".join(turns)
    if fixture.get("post_call_tail"):
        transcript += "\n" + fixture["post_call_tail"]
    trigger = perf_counter_ns()
    result, _ = request(client, "/recruitment/live-call/summary", {"transcript": transcript})
    record.update(post_call=result, end_of_call_to_result_ms=elapsed_ms(trigger))
    save()
    record["extraction_provenance"] = {
        key: physical_pages(folder / name) if name and (folder / name).suffix == ".pdf"
        else {"missing_file": not name}
        for key, name in files.items()
    }
    save()
    print(f"{record['case']} {record['round']} post {result['status']} {record['end_of_call_to_result_ms']} ms", flush=True)


def suite_cases(manifest_path, scenarios, workflow_root):
    if manifest_path:
        manifest = read_json(manifest_path)
        folder = manifest_path.parent
        for name, checksum in manifest["sha256"].items():
            if sha256(folder / name) != checksum:
                raise ValueError(f"Document hash mismatch: {name}")
        for case in manifest["cases"]:
            yield {"id": case["id"], "type": "pre", "folder": folder, "files": {key: case[key] for key in FIELDS}}
    else:
        for slug in scenarios:
            folder = workflow_root / slug
            yield {
                "id": slug, "type": "workflow", "folder": folder,
                "files": workflow_document_files(folder),
                "fixture": read_json(folder / "replay.json"),
            }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--pre-manifest", type=Path)
    mode.add_argument("--existing-workflow", action="store_true")
    mode.add_argument("--workflow-root", type=Path)
    parser.add_argument("--scenario", action="append")
    parser.add_argument("--source", type=Path, default=ROOT)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--initialize", action="store_true")
    parser.add_argument("--preserve-physical-pages", action="store_true")
    parser.add_argument("--numbered-turns", action="store_true")
    options = parser.parse_args()
    if options.rounds < 1 or options.output.exists():
        parser.error("Use a positive round count and a fresh output path.")
    workflow_root = options.workflow_root or FIXTURES
    scenarios = options.scenario or (
        sorted(path.parent.name for path in workflow_root.glob("*/replay.json")) if options.workflow_root else SCENARIOS
    )
    cases = list(suite_cases(options.pre_manifest, scenarios, workflow_root))
    if not cases:
        parser.error("No replay cases were selected.")
    report = {
        "state": "running", "schema_version": 1,
        "suite": str(options.pre_manifest or options.workflow_root or "existing_workflow"),
        "planned_case_runs": len(cases) * options.rounds,
        "fixture_sha256": {
            case["id"]: sha256(case["folder"] / "replay.json") for case in cases if "fixture" in case
        } if not options.pre_manifest else {"manifest": sha256(options.pre_manifest)},
        "source_sha256": {
            path.name: sha256(path) for path in sorted((options.source / "src" / "medflow").iterdir())
            if path.suffix in {".py", ".md"}
        },
        "extraction": (
            "Page-preserving pdftotext -raw. Empty pages are marked in requests and audited off-clock."
            if options.preserve_physical_pages
            else "Legacy pdftotext -raw. Empty pages are omitted from requests and audited off-clock."
        ),
        "live_timing": "Transcript-only HTTP replay. Audio, VAD and transcription are outside these records.",
        "numbered_turns": options.numbered_turns,
        "cold_definition": "Fresh local Uvicorn process per case in round 1. Hermes provider cold state is unknown.",
        "runs": [],
    }
    options.output.parent.mkdir(parents=True, exist_ok=True)

    def save():
        staging = options.output.with_suffix(".tmp")
        staging.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        for attempt in range(10):
            try:
                staging.replace(options.output)
            except PermissionError:
                if attempt == 9:
                    raise
                sleep(.05 * (attempt + 1))
            else:
                return

    def capture(client, case, repeat):
        record = {"case": case["id"], "round": repeat, "phase": "cold" if repeat == 1 else "warm"}
        report["runs"].append(record)
        run_case(
            client, case, record, save, initialize=options.initialize or case["type"] == "workflow",
            extractor=extract_pdf_pages if options.preserve_physical_pages else extract_pdf, numbered_turns=options.numbered_turns,
        )

    save()
    for case in cases:
        with serve_medflow(options.source.resolve()) as client:
            capture(client, case, 1)
    if options.rounds > 1:
        with serve_medflow(options.source.resolve()) as client:
            client.get("/openapi.json").raise_for_status()
            for repeat in range(2, options.rounds + 1):
                offset = (repeat - 1) % len(cases)
                for case in cases[offset:] + cases[:offset]:
                    capture(client, case, repeat)
    report["state"] = "complete"
    save()


if __name__ == "__main__":
    main()
