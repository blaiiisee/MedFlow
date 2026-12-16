"""Run from repo root with Pillow and reportlab installed for PDF generation.

Run extract then evaluate with the same output directory. One JSON file per
stage per case makes completed requests resumable without rerolling failures.
"""
import argparse
import asyncio
import json
import time
from io import BytesIO
from itertools import product
from pathlib import Path

import httpx2
from fastapi import HTTPException

from medflow import main
from medflow.models import CallContext
from medflow.ocr_client import connection_settings
from medflow.preparedness import interview_identity

from benchmark_identity import normalized, score


def pdf(lines, scan=False):
    from PIL import Image, ImageDraw, ImageFont
    from reportlab.pdfgen.canvas import Canvas

    buffer = BytesIO()
    if scan:
        image = Image.new("RGB", (1224, 1584), "white")
        draw = ImageDraw.Draw(image)
        for i, line in enumerate(lines):
            font = ImageFont.truetype("arial.ttf", 36 if not i else 26)
            draw.text((80, 90 + i * 50), line, font=font, fill="black")
        image.save(buffer, "PDF", resolution=144)
    else:
        page = Canvas(buffer, pagesize=(612, 792), invariant=1)
        for i, line in enumerate(lines):
            page.setFont("Helvetica", 18 if not i else 13)
            page.drawString(40, 740 - i * 25, line)
        page.save()
    return buffer.getvalue()


def cases():
    first = "Abel Bruno Cora Diego Elsa Flora Gina Helen Iris Jada Kyle Lucy Mark Nina Oscar Pearl Quinn Rosa Scott Theo Uma Vera Wendy Xavier Yuri"
    last = "Bauer Collins Doyle Evans Fisher Green Hall Jones Kim Lang Martin Nelson Ortiz Price Reed Shaw Turner Weber Young Zhang"
    for i, (given, family) in enumerate(product(first.split(), last.split())):
        name = given + " " + family
        yield dict(id=f"pdf{i:03}", expected=name, scan=bool(i % 2), layout=(i // 2) % 5)


def packet(case):
    name = case["expected"]
    email = name.replace(" ", ".").lower() + "@example.com"
    lines = [
        [name, "Healthcare Recruiter | Boston, MA", email],
        ["Candidate Name: " + name, email, "Recruitment Specialist"],
        [name + ", RN", "Registered Nurse", email],
        [name, "Albany, NY | " + email],
        ["Curriculum Vitae", name, "Billing Analyst", email],
    ][case["layout"]]
    resume = pdf(lines + ["Professional Experience", "Forest Hill Clinic",
                          "Coordinator | May 2021 - Present", "- Scheduled 25 interviews each week.",
                          "Education", "Bachelor of Science"], case["scan"])
    listing = pdf(["Job Title: Recruitment Associate", "Employer: Harbor Vale",
                   "Base pay", "$60,000 per year", "Schedule", "Weekdays onsite",
                   "Next interview", "Meet with the hiring manager."])
    flow = pdf(["Recruiting Playbook", "Confirm the candidate's availability and pay expectations.",
                "Ask for consent before contacting references."])
    return {key: (key + ".pdf", data, "application/pdf") for key, data in
            zip(("resume", "job_listing", "recruitment_flow"), (resume, listing, flow))}


async def request(client, stage, case, **kwargs):
    route, deadline = (("documents/context", 600) if stage == "extract" else ("evaluate-preparedness", 30))
    result = dict(case, stage=stage, deadline=deadline, timeout=False)
    start = time.monotonic()
    try:
        async with asyncio.timeout(deadline):
            response = await client.post("/recruitment/" + route, **kwargs)
        if response.is_success:
            result["data"] = response.json()
        else:
            result["error"] = f"HTTP {response.status_code} {response.text[:180]}"
            result["timeout"] = response.status_code in (408, 504) or "HTTP 504" in response.text
    except (TimeoutError, httpx2.TimeoutException):
        result.update(timeout=True, error="Client deadline exceeded")
    result["seconds"] = round(time.monotonic() - start, 3)
    return result


async def run(folder, stage, limit):
    folder.mkdir(parents=True, exist_ok=True)
    manifest = list(cases())
    manifest_path = folder / "manifest.json"
    if manifest_path.exists() and json.loads(manifest_path.read_bytes()) != manifest:
        raise ValueError("Use a fresh directory for different cases")
    if not manifest_path.exists():
        manifest_path.write_text(json.dumps(manifest))
    async with main.lifespan(main.app) as state:
        async def app(scope, receive, send):
            scope["state"] = state.copy()
            await main.app(scope, receive, send)

        # Observe Hermes timeouts even when the route returns a coverage fallback.
        original = main._review_screening_readiness

        async def observe(*args, **kwargs):
            try:
                return await original(*args, **kwargs)
            except HTTPException as exc:
                if exc.status_code == 504 or "HTTP 504" in str(exc.detail):
                    timed_out.append(str(exc.detail))
                raise

        main._review_screening_readiness = observe
        try:
            async with httpx2.AsyncClient(transport=httpx2.ASGITransport(app), base_url="http://test") as client:
                for case in manifest[:limit]:
                    key = case["id"]
                    path = folder / f"{key}-{stage}.json"
                    if path.exists():
                        continue
                    timed_out = []
                    if stage == "extract":
                        result = await request(client, stage, case, files=packet(case))
                    else:
                        source = folder / f"{key}-extract.json"
                        if not source.exists():
                            break
                        prior = json.loads(source.read_bytes())
                        if "data" not in prior:
                            continue
                        result = await request(client, stage, case, json=prior["data"])
                    if timed_out:
                        result.update(timeout=True, error=timed_out[0])
                    if result["timeout"] and result["error"] != "Client deadline exceeded":
                        result["deadline"] = (connection_settings()[2] if stage == "extract"
                                              else main.PREPAREDNESS_REVIEW_TIMEOUT)
                    path.write_text(json.dumps(result))
                    print(key, result["seconds"], result.get("error", "ok"), flush=True)
        finally:
            main._review_screening_readiness = original


def summarize(folder, limit, extractor=interview_identity):
    """Score API output and replay the identical OCR inputs with a chosen extractor."""
    rows, incidents = [], []
    for case in list(cases())[:limit]:
        key = case["id"]
        source = json.loads((folder / f"{key}-extract.json").read_bytes())
        result = source
        replay = {}
        if "data" in source and not source["timeout"]:
            result = json.loads((folder / f"{key}-evaluate.json").read_bytes())
            if not result["timeout"]:
                replay = extractor(CallContext(**source["data"]))
        if any(result[field] != value for field, value in case.items()):
            raise ValueError(f"{key} does not match the frozen manifest")
        if result["timeout"]:
            incidents.append({k: v for k, v in result.items() if k != "data"})
            continue
        data = result.get("data", {})
        rows.append(dict(case, correct=normalized(data.get("candidate_name")) == normalized(case["expected"]),
                         replay=normalized(replay.get("candidate_name")) == normalized(case["expected"]),
                         returned=data.get("candidate_name"), replayed=replay.get("candidate_name"),
                         title=data.get("job_title") == "Recruitment Associate",
                         facility=data.get("facility_name") == "Harbor Vale",
                         changed=any(data.get(k) != v for k, v in replay.items()), error=result.get("error")))
    return dict(attempted=len(rows) + len(incidents), timeouts=incidents, api=score(rows),
                replay=score([dict(row, correct=row["replay"]) for row in rows]),
                by_format={kind: score([r for r in rows if r["scan"] == scan])
                           for kind, scan in (("text", False), ("image", True))},
                by_layout={i: score([r for r in rows if r["layout"] == i]) for i in range(5)},
                title_correct=sum(r["title"] for r in rows), facility_correct=sum(r["facility"] for r in rows),
                failures=[r for r in rows if not all(r[k] for k in ("correct", "title", "facility"))],
                replay_differences=[r["id"] for r in rows if r["changed"]])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("stage", choices=("extract", "evaluate", "score"))
    parser.add_argument("--limit", type=int, default=500)
    args = parser.parse_args()
    if args.stage == "score":
        print(json.dumps(summarize(args.folder, args.limit), indent=2))
    else:
        asyncio.run(run(args.folder, args.stage, args.limit))
