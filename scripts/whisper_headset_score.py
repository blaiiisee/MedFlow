"""Request-level accuracy checks. Only numeric diagnostics and fixed labels leave this module."""

import re
from collections import Counter
from dataclasses import asdict
from math import ceil
from statistics import median

from benchmark_desktop_live_suggestions import SPEAKER_LINE
from benchmark_whisper_audio import distance
from benchmark_whisper_context import normalized
from whisper_headset_audio import MIC, SCRIPT, SYSTEM


def words(text):
    text = text.lower().replace("’", "'").replace("-", " ")
    for short, expanded in (
        ("i've", "i have"),
        ("what's", "what is"),
        ("you'd", "you would"),
        ("i'm", "i am"),
        ("crna", "certified registered nurse anesthetist"),
        ("a c l s", "acls"),
    ):
        text = re.sub(r"\b" + short + r"\b", expanded, text)
    text = re.sub(r"\btwo hundred (?:and )?fifty\b", "250", text)
    text = re.sub(r"\b(?:an|per) hour\b", "per hour", text)
    return normalized(text)


# Preserve order and polarity when checking the high-impact terms on each side.
KEYWORDS = {
    "saturday", "sunday", "march", "renewal", "supervision", "travel", "covered",
    "xenon",
    "health",
    "anesthesia",
    "nurse",
    "anesthetist",
    "registered",
    "certified",
    "acls",
    "next",
    "year",
    "september",
    "florida",
    "texas",
    "only",
    "pending",
    "dollar",
    "dollars",
    "hour",
    "january",
    "weekend",
    "weekends",
    "overnight",
    "shifts",
    "yes",
    "no",
    "not",
    "cannot",
    "never",
    "independently",
    "compensation",
    "malpractice",
    "coverage",
    "credentialing",
    "availability",
    "licensed",
    "expiration",
    "expire",
    "currently",
    "before",
    "after",
    "years",
}


def facts(text):
    return [w for w in words(text) if w.isdigit() or w in KEYWORDS]


def assess(takes, predictions):
    """Cheap score for cached segment screening, without simulating HTTP timing."""
    totals = [0, 0]
    errors = [0, 0]
    correct = critical = extra = 0
    for take, (mic, candidate) in zip(takes, predictions, strict=True):
        exact = len(candidate) == 1 and bool(mic)
        valid = exact
        extra += max(0, len(candidate) - 1)
        for i, (ref, observed) in enumerate(
            ((take.question, mic), (take.answer, candidate))
        ):
            got = " ".join(observed)
            expected, actual = words(ref), words(got)
            totals[i] += len(expected)
            errors[i] += distance(expected, actual)
            exact &= expected == actual
            valid &= facts(ref) == facts(got)
        correct += int(exact)
        critical += int(valid)
    return {
        "correct": correct,
        "facts_correct": critical,
        "extra_answers": extra,
        "mic_wer": round(100 * errors[0] / max(1, totals[0]), 3),
        "system_wer": round(100 * errors[1] / max(1, totals[1]), 3),
    }


def find_turn(takes, started):
    return next(
        (i for i, t in enumerate(takes) if t.start <= started < t.start + t.duration),
        None,
    )


def grouped(takes, segments):
    groups = [[[], []] for _ in takes]
    unknown = 0
    for event in segments:
        if not event["text"].strip():
            continue
        i = find_turn(takes, event["started_ms"])
        if i is None:
            unknown += 1
        else:
            groups[i][int(event["source"] == SYSTEM)].append(event)
    return groups, unknown


def recognized_questions(takes, run):
    groups, _ = grouped(takes, run["segments"])
    return [" ".join(e["text"] for e in mic) for mic, _ in groups]


def context_matches(body, take, events):
    """Require exact new segment provenance, then combine sequential recruiter fragments."""
    lines = [
        SPEAKER_LINE.fullmatch(line) for line in body.get("transcript", "").splitlines()
    ]
    if len(lines) < 2 or not all(lines):
        return False, False
    roles = [m[1] for m in lines]
    if roles != ["Recruiter"] * (len(lines) - 1) + ["Candidate"]:
        return False, False
    stamped = [
        f"[{s['timestamp']}] {'Recruiter' if s['source'] == MIC else 'Candidate'}: {s['text']}"
        for s in sorted(events, key=lambda x: x["started_ms"])
    ]
    if stamped != body["transcript"].splitlines():
        return False, False
    mic = " ".join(line[2] for line in lines[:-1])
    answer = lines[-1][2]
    return (
        words(mic) == words(take.question) and words(answer) == words(take.answer),
        facts(mic) == facts(take.question) and facts(answer) == facts(take.answer),
    )


def evaluate(takes, run, settings, name, script=SCRIPT):
    groups, unknown = grouped(takes, run["segments"])
    predictions = [[[s["text"] for s in side] for side in group] for group in groups]
    metrics = assess(takes, predictions)
    requests = [[] for _ in takes]
    last = -1
    for j, request in enumerate(run["requests"]):
        started = run["starts"][j] if j < len(run["starts"]) else None
        i = find_turn(takes, started) if started is not None else None
        if i is None:
            unknown += 1
            continue
        body = request["body"]
        sequence = (
            body.get("turn_id") == j + 1
            and body.get("session_id") == run["session"]
            and i >= last
        )
        last = max(last, i)
        requests[i].append((request, sequence))
    correct = critical = missing = early = hallucinations = attributed = 0
    times = []
    details = []
    for i, take in enumerate(takes):
        issues = set()
        mic, candidate = groups[i]
        end = take.start + take.candidate_end
        if words(take.question) != words(script[take.number - 1][0]):
            issues.add("script deviation")
        for source, ref, events in (
            (MIC, take.question, mic),
            (SYSTEM, take.answer, candidate),
        ):
            want = words(ref)
            got = words(" ".join(s["text"] for s in events))
            if got != want:
                issues.add(
                    "microphone recognition"
                    if source == MIC
                    else "candidate recognition"
                )
                if not got or want[0] != got[0]:
                    issues.add("first word mismatch")
                if not got or want[-1] != got[-1]:
                    issues.add("last word mismatch")
                if source == MIC and (
                    not got or take.diagnostics.get("quiet_ms", 0) > 0
                ):
                    issues.add("possible microphone sensitivity")
        stray_mic = [
            s
            for s in mic
            if s["started_ms"] - take.start > take.speech_end + 250
            or s["started_ms"] - take.start < take.speech_start - 350
        ]
        stray_system = [
            s
            for s in candidate
            if not take.candidate_start - 220
            <= s["started_ms"] - take.start
            <= take.candidate_end + 120
        ]
        if stray_mic or stray_system:
            issues.add(
                "possible playback leakage"
                if stray_mic and take.diagnostics.get("possible_leakage")
                else "speech outside expected interval"
            )
        hallucinations += len(stray_mic) + len(stray_system)
        submitted = requests[i]
        if not submitted:
            missing += 1
            issues.add("missing request")
        if len(submitted) > 1 or len(candidate) > 1:
            issues.add("split candidate answer")
        latency = None
        premature = sum(r["received_ms"] < end for r, _ in submitted)
        if premature:
            issues.add("premature request")
            early += premature
        if submitted:
            latency = round(submitted[-1][0]["received_ms"] - end, 1)
            if latency >= 0:
                times.append(latency)
        exact = fact_ok = False
        if len(submitted) == 1:
            request, sequence = submitted[0]
            body = request["body"]
            exact, fact_ok = context_matches(body, take, mic + candidate)
            labels = [
                SPEAKER_LINE.fullmatch(line) for line in body["transcript"].splitlines()
            ]
            roles = [m[1] for m in labels if m]
            if (
                len(labels) >= 2
                and roles == ["Recruiter"] * (len(labels) - 1) + ["Candidate"]
                and not (stray_mic or stray_system)
            ):
                attributed += 1
            else:
                issues.add("speaker attribution")
            if not sequence or (
                not exact
                and all(
                    words(" ".join(side)) == words(ref)
                    for side, ref in zip(predictions[i], (take.question, take.answer))
                )
            ):
                issues.add("request assembly or order")
            exact = (
                exact
                and sequence
                and not premature
                and not stray_mic
                and not stray_system
            )
        if not fact_ok:
            issues.add("critical context mismatch")
        correct += int(exact)
        critical += int(fact_ok)
        details.append(
            {
                "turn": take.number,
                "correct": exact,
                "facts_correct": fact_ok,
                "request_count": len(submitted),
                "latency_ms": latency,
                "issues": sorted(issues),
            }
        )
    times.sort()
    p95 = times[ceil(0.95 * len(times)) - 1] if times else None
    extra = sum(max(0, len(batch) - 1) for batch in requests)
    unpaired = abs(len(run["starts"]) - len(run["requests"]))
    accuracy = (
        correct == critical == attributed == len(takes)
        and max(metrics["mic_wer"], metrics["system_wer"]) <= 5
        and not any((missing, early, hallucinations, extra, unknown, unpaired))
    )
    return metrics | {
        "name": name,
        "settings": asdict(settings),
        "expected": len(takes),
        "correct": correct,
        "facts_correct": critical,
        "attributed": attributed,
        "missing": missing,
        "extra_answers": extra,
        "premature": early,
        "unexpected": unknown + unpaired,
        "hallucinations": hallucinations,
        "p50_ms": median(times) if times else None,
        "p95_ms": p95,
        "turns": details,
        "issue_counts": dict(Counter(x for d in details for x in d["issues"])),
        "passed": bool(accuracy and p95 is not None and p95 <= 1000),
    }


def ranking(row):
    return (
        not row["passed"],
        -row["facts_correct"],
        -row["correct"],
        -row["attributed"],
        row["missing"]
        + row["extra_answers"]
        + row["premature"]
        + row["unexpected"]
        + row["hallucinations"],
        max(row["mic_wer"], row["system_wer"]),
        row["mic_wer"] + row["system_wer"],
        row["p95_ms"] if row["p95_ms"] is not None else float("inf"),
    )


def summary(results):
    best = min(results, key=ranking)
    lines = [
        "# Logi USB Headset results",
        "",
        "| Run | Context | Critical facts | Mic WER | Candidate WER | p95 | Passed |",
        "|---|---:|---:|---:|---:|---:|---|",
    ]
    for row in results:
        latency = (
            f"{row['p95_ms']:.0f} ms" if row["p95_ms"] is not None else "Unavailable"
        )
        lines.append(
            f"| {row['name']} | {row['correct']}/{row['expected']} | {row['facts_correct']}/{row['expected']} "
            f"| {row['mic_wer']:.1f}% | {row['system_wer']:.1f}% | {latency} | {row['passed']} |"
        )
    lines += [
        "",
        f"Best measured result was **{best['name']}**.",
        "This configuration met all targets."
        if best["passed"]
        else "Keep the production settings. Further tuning is needed.",
        "",
        "## Best measured settings",
        "",
    ]
    lines.extend(
        f"- {key.replace('_', ' ')} = {val}" for key, val in best["settings"].items()
    )
    for row in results:
        lines += ["", "## " + row["name"], ""]
        for turn in row["turns"]:
            if turn["issues"]:
                lines.append(f"- Turn {turn['turn']} — " + ", ".join(turn["issues"]))
    return "\n".join(lines) + "\n"
