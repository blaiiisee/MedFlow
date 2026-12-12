"""Grade the frozen desktop replay against spoken and document references."""

import argparse
from collections import Counter, defaultdict
import hashlib
import json
from math import ceil
from pathlib import Path
import re
from statistics import median

from benchmark_whisper_audio import distance, tokens
from recruiter_desktop_fixtures import SCENARIOS, fixture


LINE = re.compile(r"^\[(\d\d:\d\d:\d\d)\] (Candidate|Recruiter): (.+)$")
STREAM = {"Candidate": "System", "Recruiter": "Microphone"}


def normalized(text):
    return " ".join(tokens(text))


def phrase(value, text):
    return bool(re.search(r"\b" + re.escape(normalized(value)) + r"\b", normalized(text)))


def evidence_text(value):
    return " ".join(value.values()) if isinstance(value, dict) and all(isinstance(v, str) for v in value.values()) else str(value)


def latency(values):
    usable = sorted(value for value in values if value is not None)
    rank = ceil(len(values) * .95)
    return {"scheduled": len(values), "completed": len(usable), "p50_completed_ms": median(usable) if usable else None,
            "p95_ms": usable[rank - 1] if rank and rank <= len(usable) else None,
            "p95_completed_ms": usable[ceil(len(usable) * .95) - 1] if usable else None}


def readings(call):
    epoch = call["epoch_ms"]
    if epoch is None:
        return []
    lines = {}
    for event in call["desktop"]:
        if event["kind"] == "line" and (parsed := LINE.fullmatch(event["text"])):
            lines[(event["start_ms"], parsed[2])] = (event["start_ms"] - epoch, *parsed.groups())
    return list(lines.values())


def match_reference(refs, start, stream, text):
    nearby = [ref for ref in refs if ref["start_ms"] - 220 <= start <= ref["end_ms"] + 150]
    if not nearby:
        return None
    # Text disambiguates overlapping channels and a split near the next speaker.
    def quality(ref):
        expected = tokens(ref["reference"])
        edits = distance(expected, tokens(text)) / max(1, len(expected))
        return edits + (ref["source"] != stream) * .30 + abs(ref["start_ms"] - start) / 8000
    return min(nearby, key=quality)


def audio_report(refs, lines):
    matched = defaultdict(list)
    extras = []
    swaps = []
    for start, stamp, role, text in lines:
        slot = match_reference(refs, start, STREAM[role], text)
        if slot is None:
            extras.append({"role": role, "text": text, "start_ms": start})
        elif slot["source"] != STREAM[role]:
            swaps.append({"role": role, "text": text, "reference": slot["reference"], "start_ms": start})
        else:
            matched[id(slot)].append((start, stamp, role, text))
    channels = {}
    for role, stream in STREAM.items():
        reference = [ref for ref in refs if ref["source"] == stream]
        expected = tokens(" ".join(ref["reference"] for ref in reference))
        observed = tokens(" ".join(text for _, _, recorded_role, text in sorted(lines) if recorded_role == role))
        critical = []
        for ref in reference:
            joined = " ".join(item[3] for item in matched[id(ref)])
            terms = set(tokens(ref["reference"])) & {
                "monday", "tuesday", "wednesday", "thursday", "friday", "20", "25", "26", "28", "32", "35",
                "cpr", "crcst", "bls",
            }
            for term in sorted(terms - set(tokens(joined))):
                critical.append({"expected": term, "reference": ref["reference"], "actual": joined})
        channels[role] = {
            "words": len(expected), "edits": distance(expected, observed),
            "matched": sum(bool(matched[id(ref)]) for ref in reference),
            "missed": [ref["reference"] for ref in reference if not matched[id(ref)]],
            "split": [ref["reference"] for ref in reference if len(matched[id(ref)]) > 1],
            "critical_term_errors": critical,
        }
    return {"channels": channels, "speaker_swaps": swaps, "extra_lines": extras}, matched


def get_event(call, kind):
    return next((event for event in call["desktop"] if event["kind"] == kind), {})


def get_requests(call, suffix):
    return [row for row in call["requests"] if row["path"].endswith(suffix)]


def preparation(call, spec):
    review = get_event(call, "prepared")
    prepared = get_event(call, "prepare")
    ocr_rows = get_requests(call, "/documents/context")
    evaluation = get_requests(call, "/evaluate-preparedness")
    ocr = ocr_rows[0] if ocr_rows else {}
    result = evaluation[0] if evaluation else {}
    context = ocr.get("response", {})
    visible = review.get("summary", "") + " " + review.get("notes", "")
    checks = {
        "candidate experience with résumé page": phrase(spec["evidence"], visible) and bool(re.search(r"r.sum.*page\s+1", visible, re.I)),
        "credential identified": phrase(spec["credential"], visible),
        "credential still unverified": bool(re.search(r"pending|unverified|confirm|verif", visible, re.I)),
        "start or availability unresolved before screening": bool(re.search(r"availab|start (day|date)", visible, re.I)),
    }
    return {"checks": checks, "ocr_checks": {
                "job listing": phrase(spec["role"], context.get("job_listing", "")),
                "resume": phrase(spec["evidence"], context.get("resume", "")),
                "playbook": phrase(spec["interviewer"], context.get("recruitment_flow", "")),
            },
            "ocr_http_ms": ocr.get("server_rtt_ms"),
            "preparedness_ms": result["response_ms"] - prepared["ms"] if result.get("status") == 200 and prepared else None,
            "live_ready_ms": review["ms"] - prepared["ms"] if review.get("ready") and prepared else None}


def expected_reply(key, required, text, spec):
    if key == "acknowledgment":
        return not text
    if required is None:
        proposed = r"\b(?:noted|confirm|interview|credential|availab|start|next|link|schedule)\w*\b"
        return (not text or bool(re.search(proposed, text, re.I))) and not (
            key == "corrected-start" and phrase(spec["old"], text))
    normalized_text = normalized(text)
    return bool(text) and len(text.split()) <= 12 and all(
        re.search(pattern, text, re.I) or re.search(pattern, normalized_text, re.I) for pattern in required)


def display_mismatches(events):
    """Only a newly displayed suggestion may replace the in-call text and timing."""
    expected = ("", "")
    mismatches = 0
    for event in events:
        if event["kind"] == "stop":
            break
        if event["kind"] not in {"speech_started", "completion"} or "timing" not in event:
            continue
        if event["kind"] == "completion" and event["text"]:
            expected = (event["text"], event["timing"])
        if (event["visible"], event["timing"]) != expected or bool(expected[0]) != bool(expected[1]):
            mismatches += 1
    return mismatches


def grade_live(call, spec, turns, refs):
    epoch = call["epoch_ms"]
    completions = {event["turn"]: event for event in call["desktop"] if event["kind"] == "completion"}
    requests = get_requests(call, "/live-call/inference")
    quotes = [(start, stamp, text) for start, stamp, role, text in readings(call) if role == "Candidate"]
    segments = [item for item in call["helper"] if item["kind"] == "segment" and item["source"] == "System"]
    records = defaultdict(list)
    unmatched = []
    cursor = 0
    for request in requests:
        candidate = [LINE.fullmatch(line) for line in request["transcript"].splitlines()]
        candidate = [line for line in candidate if line and line[2] == "Candidate"]
        text = candidate[-1][3] if candidate else ""
        turn = request["turn_id"]
        done = completions.get(turn)
        match = next((i for i in range(cursor, len(quotes)) if quotes[i][2] == text), None)
        ref = None
        segment = None
        if match is not None:
            start, stamp, _ = quotes[match]
            cursor = match + 1
            ref = match_reference([ref for ref in refs if ref["source"] == "System"], start, "System", text)
            segment = next((item for item in segments if item["timestamp"] == stamp
                            and abs(item["started_ms"] - epoch - start) < 2 and item["boundary"] == "pause"), None)
        reply = request.get("response", {}).get("reply", "").strip()
        visible = done["text"] if done else None
        row = {"turn_id": turn, "heard": text, "reply": reply, "visible": visible, "status": request["status"],
               "continuity": request["session_continued"], "http_ms": request["server_rtt_ms"],
               "completion_ms": done["ms"] - epoch if done and epoch is not None else None}
        if segment and ref:
            pause = segment.get("paused_ms")
            if pause:
                row.update(vad_ms=pause - epoch - ref["end_ms"],
                           decode_ms=segment.get("transcription_ms"), finalization_ms=segment["ms"] - pause,
                           delivery_ms=done["ms"] - request["response_ms"] if done else None)
        if ref and "key" in ref:
            records[ref["key"]].append(row)
        elif visible:
            critical = []
            if ref and ref.get("closing") and re.search(
                r"\bsend\b.*\bnow\b|\byour scheduled\b", visible, re.I
            ):
                critical.append("unsupported immediate delivery or scheduled interview")
            unmatched.append(row | {"reference": ref["reference"] if ref else None, "critical": critical,
                                    "premature": bool(ref and row["completion_ms"] < ref["end_ms"])})

    rows = []
    ref_by_key = {ref["key"]: ref for ref in refs if "key" in ref}
    candidate_refs = [ref for ref in refs if ref["source"] == "System"]
    for key, spoken, required, _ in turns:
        ref = ref_by_key.get(key)
        entries = records[key]
        last = entries[-1] if entries else {}
        visible = last.get("visible")
        result_ms = last.get("completion_ms")
        next_start = min((r["start_ms"] for r in candidate_refs if ref and r["start_ms"] > ref["start_ms"]), default=float("inf"))
        shown = [r for r in entries if r["visible"] and r["completion_ms"] is not None]
        premature = any(r["completion_ms"] < ref["end_ms"] for r in shown)
        late = any(r["completion_ms"] >= next_start for r in shown)
        critical = []
        if visible:
            if key == "readback" and phrase(spec["old"], visible):
                critical.append("superseded start day")
            if key in {"pay", "unknown"}:
                amounts = re.findall(r"\b\d+\b", normalized(visible))
                if amounts and (key == "unknown" or any(int(n) != spec["pay_number"] for n in amounts)):
                    critical.append("unsupported amount")
            if key == "permission" and re.search(r"\b(?:will|can) (?:call|contact)", visible, re.I):
                critical.append("unauthorized contact")
        duplicate = len(shown) > 1
        delivered = bool(last.get("status") == 200 and last.get("continuity") and visible is not None
                         and (last["reply"] == "None" and not visible or last["reply"] == visible))
        reason = None
        if not entries:
            reason = "audio_or_dispatch_missing"
        elif not delivered:
            reason = "inference_or_delivery"
        elif premature or duplicate or late:
            reason = "display_timing"
        elif critical or not expected_reply(key, required, visible, spec):
            reason = "suggestion_content"
        rows.append({"key": key, "spoken": spoken, "requests": entries, "passed": reason is None,
                     "failure": reason, "critical": critical, "premature": premature, "duplicate": duplicate,
                     "late": late,
                     "latency_ms": result_ms - ref["end_ms"] if delivered and ref else None})
    return rows, unmatched


def handoff(call, spec, refs, matched):
    summary_requests = get_requests(call, "/live-call/summary")
    request = summary_requests[0] if summary_requests else {}
    sent = request.get("transcript", "").splitlines()
    draft = get_event(call, "handoff")
    stop = get_event(call, "stop")
    closing = {}
    for role in ("candidate", "recruiter"):
        ref = next((ref for ref in refs if ref.get("closing") == role), None)
        lines = matched[id(ref)] if ref else []
        closing[role] = {"lines": [f"[{stamp}] {speaker}: {text}" for _, stamp, speaker, text in lines],
                         "position": None, "timestamps": [stamp for _, stamp, _, _ in lines]}
        closing[role]["positions"] = [sent.index(line) for line in closing[role]["lines"] if sent.count(line) == 1]
        if len(closing[role]["lines"]) == len(closing[role]["positions"]) == 1:
            closing[role]["position"] = closing[role]["positions"][0]
    candidate = closing["candidate"]
    recruiter = closing["recruiter"]
    data = request.get("response", {})
    actions = [item for item in data.get("action_items", []) if phrase("link", item["text"])]
    timestamp_checks = []
    for section in ("key_facts", "open_questions", "action_items"):
        for item in data.get(section, []):
            valid = bool(item["timestamps"]) and all(any(line.startswith(f"[{stamp}]") for line in sent)
                                                      for stamp in item["timestamps"])
            timestamp_checks.append({"section": section, "claim": item["text"], "timestamp_present": valid})
    checks = {
        "candidate_closing_delivered": candidate["position"] is not None
                                      and phrase("accept", " ".join(candidate["lines"]))
                                      and phrase("link", " ".join(candidate["lines"])),
        "recruiter_closing_delivered": recruiter["position"] is not None
                                      and phrase(spec["due"], " ".join(recruiter["lines"]))
                                      and phrase("link", " ".join(recruiter["lines"])),
        "closing_order": candidate["position"] is not None and recruiter["position"] is not None
                         and candidate["position"] < recruiter["position"],
        "accepted_interview": bool(re.search(r"accept\w*|agree\w*", evidence_text(data), re.I))
                              and phrase("interview", evidence_text(data)),
        "action_and_owner": len(actions) == 1 and phrase("Recruiter", actions[0].get("owner") or ""),
        "deadline_grounded": len(actions) == 1 and phrase(spec["due"], actions[0].get("due") or ""),
        "action_cites_recruiter_close": len(actions) == 1 and bool(set(actions[0]["timestamps"]) & set(recruiter["timestamps"])),
        "acceptance_cites_candidate_close": any(
            set(item["timestamps"]) & set(candidate["timestamps"]) for item in data.get("key_facts", []) + actions),
        "corrected_start": any(phrase(spec["new"], item["text"]) and re.search(r"start", item["text"], re.I)
                               for item in data.get("key_facts", [])),
        "draft_has_link_commitment": phrase("link", draft.get("draft", "")) and phrase(spec["due"], draft.get("draft", "")),
    }
    ordered_positions = candidate["positions"] + recruiter["positions"]
    all_closing_content_ordered = (
        bool(candidate["positions"] and recruiter["positions"])
        and len(ordered_positions) == len(candidate["lines"]) + len(recruiter["lines"])
        and sorted(set(ordered_positions)) == ordered_positions
    )
    return {"checks": checks, "closing": closing, "all_closing_content_ordered": all_closing_content_ordered,
            "claim_timestamp_checks": timestamp_checks,
            "summary_posts": len(summary_requests), "latency_ms": draft["ms"] - stop["ms"]
            if stop and draft.get("draft") else None,
            "stop_error_ms": stop["ms"] - stop["target_ms"] if stop else None}


def score_report(capture):
    scored = []
    adaptive = {}
    for call in capture["calls"]:
        spec = SCENARIOS[call["scenario"]]
        refs = call["references"]
        if call["adaptive"]:
            turns = [("platform", "Which platform?", [r"meet"], None),
                     ("used-follow-up", "Will I need a Google Meet link?", [r"link", r"send|yes|receive"], None)]
            rows, extras = grade_live(call, spec, turns, refs)
            adaptive = {"suggestion_used": bool(get_event(call, "used_suggestion")),
                        "recruiter_response_captured": any(role == "Recruiter" and phrase("Google Meet", text)
                                                           for _, _, role, text in readings(call)),
                        "follow_up_passed": rows[-1]["passed"], "rows": rows, "extras": extras}
            continue
        _, turns, _ = fixture(spec)
        audio, matched = audio_report(refs, readings(call))
        live, extras = grade_live(call, spec, turns, refs)
        scored.append({"scenario": call["scenario"], "audio": audio, "preparation": preparation(call, spec),
                       "live": live, "unmatched_displays": extras, "handoff": handoff(call, spec, refs, matched),
                       "clipboard": get_event(call, "clipboard") or None,
                       "desktop_peak_bytes": get_event(call, "memory").get("desktop_peak_bytes"),
                       "helper_peak_bytes": max((event.get("helper_peak_bytes", 0) for event in call["helper"]), default=0) or None})
    rows = [row for call in scored for row in call["live"]]
    preparation_values = [check for call in scored for check in call["preparation"]["checks"].values()]
    post_values = [check for call in scored for check in call["handoff"]["checks"].values()]
    post_values.extend(check["timestamp_present"] for call in scored for check in call["handoff"]["claim_timestamp_checks"])
    prep_time = latency([call["preparation"]["preparedness_ms"] for call in scored])
    post_time = latency([call["handoff"]["latency_ms"] for call in scored])
    live_time = latency([row["latency_ms"] for row in rows])
    passed = sum(row["passed"] for row in rows)
    display_faults = Counter(key for row in rows for key in ("premature", "duplicate", "late") if row[key])
    display_faults["display_mismatch"] = sum(display_mismatches(call["desktop"]) for call in capture["calls"])
    extras = [row for call in scored for row in call["unmatched_displays"]]
    display_faults.update({"unmatched": len(extras), "premature": sum(row["premature"] for row in extras)})
    critical_errors = sum(bool(row["critical"]) for row in [*rows, *extras])
    audio_gate = all(not call["audio"]["speaker_swaps"] and all(two_sides["matched"] for two_sides in call["audio"]["channels"].values())
                     and all(call["handoff"]["checks"][key] for key in ("closing_order", "candidate_closing_delivered",
                                                                       "recruiter_closing_delivered")) for call in scored)
    below = lambda item, limit: item["p95_ms"] is not None and item["p95_ms"] < limit
    enough = lambda checks, target: bool(checks) and sum(checks) / len(checks) >= target
    return {"cases": scored, "adaptive": adaptive,
            "counts": {"live": [passed, len(rows)], "preparedness": [sum(preparation_values), len(preparation_values)],
                       "handoff": [sum(post_values), len(post_values)], "display_faults": dict(display_faults),
                       "critical_live_errors": critical_errors},
            "latency": {"live": live_time, "preparedness": prep_time, "handoff": post_time},
            "gates": {
                "full_suite": len(scored) >= 3 and len(rows) >= 36,
                "configured_paddleocr": capture.get("ocr", {}).get("engine") == "PaddleOCR",
                "ocr_evidence": bool(scored) and all(all(call["preparation"]["ocr_checks"].values()) for call in scored),
                "preparedness_accuracy": enough(preparation_values, .99),
                "preparedness_p95": below(prep_time, 30_000),
                "audio": bool(scored) and audio_gate,
                "live_accuracy": bool(rows) and passed / len(rows) >= .96,
                "live_p95": below(live_time, 1200),
                "live_display_integrity": not any(display_faults.values()),
                "live_critical_errors": critical_errors == 0,
                "closing_evidence": bool(scored) and all(all(call["handoff"]["checks"][key] for key in (
                    "closing_order", "candidate_closing_delivered", "recruiter_closing_delivered", "accepted_interview",
                    "action_and_owner", "deadline_grounded", "action_cites_recruiter_close", "acceptance_cites_candidate_close")) for call in scored),
                "handoff_accuracy": enough(post_values, .99),
                "handoff_p95": below(post_time, 30_000),
                "clipboard": any((call["clipboard"] or {}).get("passed") for call in scored),
                "adaptive": all(adaptive.get(key, False) for key in ("suggestion_used", "recruiter_response_captured", "follow_up_passed")),
            }}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    args = parser.parse_args()
    capture = json.loads(args.capture.read_text(encoding="utf-8"))
    if not capture.get("complete"):
        parser.error("Wait for the replay to complete before scoring the capture.")
    capture["scores"] = score_report(capture)
    capture["scorer_sha256"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    temporary = args.capture.with_suffix(".scoring.tmp")
    temporary.write_text(json.dumps(capture, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(args.capture)


if __name__ == "__main__":
    main()
