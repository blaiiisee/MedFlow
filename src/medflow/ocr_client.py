"""Prepare the existing CallContext from files uploaded to the office backend."""

import asyncio
import os
import re
import unicodedata
from difflib import SequenceMatcher
from ipaddress import ip_address, ip_network
from urllib.parse import urlsplit

import httpx2
from dotenv import dotenv_values
from fastapi import APIRouter, HTTPException, Request
from starlette.datastructures import UploadFile

from medflow.document_text import UNREADABLE_PAGE, uploaded_pdf_pages
from medflow.models import CallContext
from medflow.preparedness import (
    layout_name,
    listing_header_organization,
    native_resume_header,
    resume_header_identity,
)

router = APIRouter()
LABELS = {"job_listing": "Job Listing", "recruitment_flow": "Recruitment Flow", "resume": "Resume"}
LAN = tuple(map(ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))


def connection_settings():
    settings = {**dotenv_values(".env"), **os.environ}
    try:
        url = urlsplit(settings.get("PADDLEOCR_BASE_URL") or "")
        addr = ip_address(url.hostname or "")
        if (url.scheme not in {"http", "https"} or url.username or url.password or url.query
                or url.fragment or url.path.strip("/") or not (addr.is_loopback or any(addr in net for net in LAN))):
            raise ValueError
        key = settings.get("PADDLEOCR_API_KEY")
        seconds = int(settings.get("PADDLEOCR_TIMEOUT_MS") or "180000") / 1000
        if not key or seconds <= 0:
            raise ValueError
        return url.geturl().rstrip("/"), key, seconds
    except ValueError:
        raise HTTPException(503, "Configure the private OCR endpoint, key and timeout on MedFlow.") from None


def _page_headers(page: dict) -> list[str]:
    """Paddle can exclude running headers from its Markdown even on page one."""
    result = page.get("result")
    blocks = result.get("parsing_res_list") if isinstance(result, dict) else None
    if not isinstance(blocks, list):
        return []
    headers = []
    for block in blocks:
        if not isinstance(block, dict) or block.get("block_label") != "header":
            continue
        content = block.get("block_content")
        if not isinstance(content, str):
            continue
        for line in content.splitlines():
            line = " ".join(line.split())
            if line and len(line) <= 160 and line not in headers:
                headers.append(line)
    return headers


def _listing_headers(page: dict, lines: list[str]) -> list[str]:
    return [h for h in _page_headers(page) if lines and h not in lines and listing_header_organization(h)]


def _playbook_page(ocr: list[str], native: str) -> list[str]:
    """Repair omissions only when the text layer preserves the OCR words in order."""
    if "\ufffd" in native or "\x00" in native:
        return ocr
    lines = [line.strip() for line in native.splitlines() if line.strip()]
    # Compare whole words and amounts so a partial number cannot match a different term.
    pattern = r"\d+(?:[.,]\d+)*|\w+|[$%€£₱]"
    words = re.findall(pattern, " ".join(ocr).casefold())
    source = re.findall(pattern, " ".join(lines).casefold())
    if len(source) <= len(words):
        return ocr
    remaining = iter(source)
    if all(word in remaining for word in words):
        return lines
    return ocr


def _resume_layout(page: dict, lines: list[str]) -> list[str]:
    """Recover titles above the body, including sidebars omitted from Markdown."""
    result = page.get("result")
    if not isinstance(result, dict):
        return []
    height = result.get("height")
    blocks = result.get("parsing_res_list")
    if not isinstance(height, (int, float)) or not isinstance(blocks, list):
        return []
    names = []
    first_line = next((line for line in lines if not line.startswith("<")), "")
    for block in blocks:
        if not isinstance(block, dict):
            continue
        box = block.get("block_bbox")
        text = block.get("block_content")
        if (not isinstance(box, list) or len(box) != 4 or not isinstance(box[1], (int, float))
                or box[1] > height * 0.30 or not isinstance(text, str)):
            continue
        kind = block.get("block_label")
        if kind == "table":
            cell = re.search(r"<td[^>]*>([^<]+)</td>", text)
            text = cell[1].replace(r"\n", "\n") if cell else ""
        parts = [line.strip() for line in text.splitlines() if line.strip()]
        prominent = box[1] <= height * 0.14 and (
            kind in ("doc_title", "header") or
            (kind == "paragraph_title" and text.strip() == first_line)
        )
        if box[1] > height * 0.14 and (len(parts) < 2 or " ".join(parts) != first_line):
            continue
        if name := layout_name(parts, prominent=bool(prominent)):
            names.append(name)
            # Markdown joins title and subtitle into one plausible but incorrect name.
            if kind == "doc_title" and len(parts) > 1 and parts[0].casefold() == name.casefold():
                merged = " ".join(parts)
                if merged in lines[:4]:
                    index = lines.index(merged)
                    lines[index:index + 1] = parts
    return names


def _same_heading(ocr: str, embedded: str, native: str) -> bool:
    """Prefer embedded spelling for accent loss or a contact-backed OCR typo."""
    def fold(value: str) -> str:
        return "".join(c for c in unicodedata.normalize("NFD", value.casefold())
                       if not unicodedata.combining(c))

    left, right = fold(ocr), fold(embedded)
    if left == right:
        return True
    if len(right) < 12 or left.split()[:1] != right.split()[:1]:
        return False
    surname = right.split()[-1]
    return (len(surname) >= 5 and SequenceMatcher(None, left, right).ratio() >= 0.95
            and any(surname in fold(link) for link in re.findall(
                r"\S+@\S+|(?:https?://|www\.|linkedin\.com/)\S+", native, re.I)))


def _restore_resume_heading(page: dict, lines: list[str], native: str) -> None:
    """Preserve competing names for the identity parser to reject as ambiguous."""
    names = _resume_layout(page, lines)
    embedded = native_resume_header(native) if native else None
    if embedded:
        # PDF letter spacing can lose word boundaries. Keep OCR's spacing when letters agree.
        if all(len(word) == 1 for word in embedded.split()):
            letters = embedded.replace(" ", "").casefold()
            embedded = next((n for n in names if n.replace(" ", "").casefold() == letters), embedded)
        for index, name in enumerate(names):
            if _same_heading(name, embedded, native):
                names[index] = embedded
                for i, line in enumerate(lines[:4]):
                    if line.casefold() == name.casefold():
                        lines[i] = embedded
        names.append(embedded)
    # Keep the first four lines intact for independent heading validation.
    lines[4:4] = [f"Candidate name: {name}" for name in dict.fromkeys(names)]


async def extract_source(client, url, upload, label):
    try:
        response = await client.post(f"{url}/extract", files={
            "file": (upload.filename, upload.file, upload.content_type or "application/octet-stream")
        })
        response.raise_for_status()
    except httpx2.TimeoutException:
        raise HTTPException(504, "Document extraction timed out.") from None
    except httpx2.HTTPStatusError as error:
        status = error.response.status_code
        raise HTTPException(status if status in {413, 415, 422, 429, 503} else 502,
                            f"OCR returned HTTP {status} for {label}.") from None
    except httpx2.RequestError:
        raise HTTPException(502, "Could not reach the document extraction service.") from None
    try:
        data = response.json()
        pages = data["pages"]
        if data["status"] != "ok" or not pages or len(pages) != data["page_count"]:
            raise ValueError
        native = []
        if label in (LABELS["recruitment_flow"], LABELS["resume"]):
            await upload.seek(0)
            native = await asyncio.to_thread(
                uploaded_pdf_pages, await upload.read(), len(pages), first_only=label == LABELS["resume"],
            )
        sections = []
        for number, page in enumerate(pages, 1):
            if page["page"] != number or not isinstance(page["markdown"], str):
                raise ValueError
            # Existing preparedness rules look for plain headings and adjacent evidence lines.
            lines = [re.sub(r"^#{1,6}\s+", "", line.strip())
                     for line in page["markdown"].splitlines() if line.strip()]
            if number == 1 and label == LABELS["job_listing"]:
                lines = _listing_headers(page, lines) + lines
            if number == 1 and label == LABELS["resume"]:
                lines = resume_header_identity(_page_headers(page), lines) + lines
                _restore_resume_heading(page, lines, native[0] if native else "")
            if native and label == LABELS["recruitment_flow"]:
                lines = _playbook_page(lines, native[number - 1])
            content = "\n".join(lines) or UNREADABLE_PAGE
            sections.append(f"[{label}, page {number}]\n{content}")
        return "\n\n".join(sections)
    except (KeyError, TypeError, ValueError):
        raise HTTPException(502, "OCR returned an invalid page result.") from None


@router.post("/documents/context", response_model=CallContext)
async def document_context(request: Request) -> CallContext:
    url, key, seconds = connection_settings()
    length = request.headers.get("content-length", "")
    if not length.isdecimal() or "transfer-encoding" in request.headers:
        raise HTTPException(411, "A fixed Content-Length is required.")
    if int(length) > 3 * 16 * 1024**2 + 65536:
        raise HTTPException(413, "Document packet exceeds the 48 MiB limit.")
    async with request.form(max_files=3, max_fields=0) as form:
        if set(form) != set(LABELS) or not all(isinstance(f, UploadFile) for f in form.values()):
            raise HTTPException(422, "Upload job_listing, recruitment_flow and resume as files.")
        async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {key}"}, timeout=seconds,
                                      trust_env=False, follow_redirects=False) as client:
            sources = {name: await extract_source(client, url, form[name], label)
                       for name, label in LABELS.items()}
        return CallContext(**sources)
