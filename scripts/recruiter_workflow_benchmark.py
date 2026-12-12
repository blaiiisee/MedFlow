"""Measure three-stage recruiter accuracy and HTTP latency on synthetic fixtures."""

import argparse
import hashlib
import json
import re
from pathlib import Path
from statistics import median

from recruiter_benchmark import FIXTURES, ROOT, SESSION_HEADER, load_scenario, post, score, serve_medflow, stats


SCENARIOS = ("co-revenue-cycle-director", "cebu-clinical-staffing-manager", "nj-nursing-director")
LIVE_PATH = "/recruitment/live-call/inference"
TARGETS = {"pre_call": (30_000, 0.99), "live_call": (1200, 0.98), "post_call": (30_000, 0.99)}


def timed_request(client, path, payload):
    response, elapsed = post(client, path, payload)
    try:
        data = response.json()
    except ValueError:
        data = {"detail": response.text[:500]}
    return response, {"path": path, "status": response.status_code, "latency_ms": elapsed, "response": data}


def fields_for(response, field):
    value = response.get(field, [])
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [
            " ".join(str(item.get(key) or "") for key in ("text", "owner", "due"))
            if isinstance(item, dict) else str(item)
            for item in value
        ]
    return []


def grade_checks(checks, result):
    outcomes = []
    for check in checks:
        texts = fields_for(result["response"], check["field"])
        if check.get("across_items"):
            texts = [" ".join(texts)]
        matched = any(all(re.search(pattern, text, re.I) for pattern in check["match"]) for text in texts)
        passed = result["status"] == 200 and matched != check.get("absent", False)
        outcomes.append({"name": check["name"], "passed": passed})
    return outcomes


def ground_handoff(response, transcript):
    lines = {}
    for line in transcript.splitlines():
        match = re.fullmatch(r"\[(\d{2}:\d{2}:\d{2})\] (Recruiter|Candidate):\s+(.+)", line)
        if match:
            lines.setdefault(match[1], []).append((match[2], match[3]))
    for field in ("key_facts", "open_questions", "action_items"):
        for item in response.get(field, []):
            timestamps = item["timestamps"]
            evidence = [line for stamp in timestamps for line in lines.get(stamp, ())]
            if any(stamp not in lines for stamp in timestamps):
                return False
            quotes = re.findall(r"“([^”]+)”", item["text"])
            if not quotes or any(not any(quote in text for _, text in evidence) for quote in quotes):
                return False
            if field == "action_items":
                if item.get("due") and not any(item["due"] in text for _, text in evidence):
                    return False
                if item.get("owner") and not any(item["owner"] == speaker or item["owner"] in text for speaker, text in evidence):
                    return False
    return True


def run(client, slug, save, result):
    fixture, documents = load_scenario(slug)
    rubric = json.loads((FIXTURES / slug / "workflow-checks.json").read_text(encoding="utf-8"))
    turns = [turn for turn in fixture["turns"] if turn["trigger"] == "automatic"]
    transcript = "\n".join(turn["transcript"] for turn in turns)
    if fixture.get("post_call_tail"):
        transcript += "\n" + fixture["post_call_tail"]
    result.update(
        input_sha256={
            "documents": hashlib.sha256(json.dumps(documents, ensure_ascii=False).encode()).hexdigest(),
            "transcript": hashlib.sha256(transcript.encode()).hexdigest(),
            "rubric": hashlib.sha256(json.dumps(rubric, ensure_ascii=False).encode()).hexdigest(),
            "live_turns": hashlib.sha256(json.dumps(turns, ensure_ascii=False).encode()).hexdigest(),
        },
        live_call=[],
    )
    _, evaluation = timed_request(client, "/recruitment/evaluate-preparedness", documents)
    evaluation["checks"] = grade_checks(rubric["pre_call"], evaluation)
    result["pre_call"] = evaluation
    save()
    print(f"{slug} pre-call {evaluation['latency_ms']:.0f} ms HTTP {evaluation['status']}", flush=True)

    response, prepared = timed_request(client, "/recruitment/prepare-ai-tool", documents)
    session_id = response.headers.get(SESSION_HEADER)
    prepared["session_established"] = bool(session_id and prepared["response"].get("session_id") == session_id)
    prepared["response"].pop("session_id", None)
    result["preparation"] = prepared
    if not prepared["session_established"]:
        session_id = None
    for turn in turns:
        if session_id:
            _, live = timed_request(client, LIVE_PATH, {
                "session_id": session_id, "transcript": turn["transcript"], "reasoning_effort": "none",
            })
            output = live.pop("response")
            reply = output.get("reply")
            returned_id = output.get("session_id")
            facts, formatting = score(turn, reply)
            passed = live["status"] == 200 and returned_id == session_id and facts and formatting
            live.update(reply=reply, passed=passed, session_preserved=returned_id == session_id)
            if live["status"] != 200:
                live["error"] = output.get("detail")
            session_id = returned_id or session_id
        else:
            live = {"path": LIVE_PATH, "status": None, "latency_ms": None, "reply": None, "passed": False}
        live.update(name=turn["name"], expect=turn["expect"])
        result["live_call"].append(live)
        if not live["passed"]:
            print(f"{slug} live miss {turn['name']}: {live['reply'] or live.get('error')}", flush=True)
        save()
    _, handoff = timed_request(client, "/recruitment/live-call/summary?format=evidence", {"transcript": transcript})
    handoff["checks"] = grade_checks(rubric["post_call"], handoff)
    handoff["checks"].append({
        "name": "Quoted evidence, timestamps and action fields are transcript-grounded",
        "passed": handoff["status"] == 200 and ground_handoff(handoff["response"], transcript),
    })
    result["post_call"] = handoff
    print(f"{slug} post-call {handoff['latency_ms']:.0f} ms HTTP {handoff['status']}", flush=True)
    save()


def aggregate(results):
    stages = {}
    for stage, (max_median, min_accuracy) in TARGETS.items():
        records = [item for result in results for item in (
            result[stage] if stage == "live_call" else [result[stage]]
        )]
        outcomes = [item["passed"] for item in records] if stage == "live_call" else [
            check["passed"] for item in records for check in item["checks"]
        ]
        timed = [item for item in records if item["latency_ms"] is not None]
        median_ms = round(median(item["latency_ms"] for item in timed), 1) if timed else None
        accuracy = sum(outcomes) / len(outcomes)
        stages[stage] = {
            "requests": len(timed), "http_success": sum(item["status"] == 200 for item in records),
            "passed": sum(outcomes), "checks": len(outcomes), "accuracy": accuracy, "median_ms": median_ms,
            "meets_target": median_ms is not None and median_ms < max_median and accuracy >= min_accuracy,
        }
        if stage == "live_call":
            stages[stage]["timing"] = stats(timed)
    return stages


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", choices=SCENARIOS, action="append")
    parser.add_argument("--rounds", type=int, default=1)
    parser.add_argument("--source", type=Path, default=ROOT)
    parser.add_argument("--output", type=Path, required=True)
    options = parser.parse_args()
    if options.rounds < 1:
        parser.error("--rounds must be positive")
    report = {
        "method": "Sequential real HTTP calls including full response time. Live excludes audio and VAD. "
                  "Each live turn scores once, and summary accuracy uses independently specified evidence checks. "
                  "Each summary latency includes the entire HTTP call, including unsuccessful responses.",
        "source_sha256": {
            path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted((options.source / "src" / "medflow").glob("*"))
            if path.suffix in {".py", ".md"}
        },
        "runs": [],
    }
    options.output.parent.mkdir(parents=True, exist_ok=True)

    def save():
        options.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    with serve_medflow(options.source.resolve()) as client:
        for repeat in range(1, options.rounds + 1):
            for slug in options.scenario or SCENARIOS:
                result = {"scenario": slug, "round": repeat}
                report["runs"].append(result)
                run(client, slug, save, result)
    report["metrics"] = aggregate(report["runs"])
    save()
    print(json.dumps(report["metrics"], indent=2), flush=True)


if __name__ == "__main__":
    main()
