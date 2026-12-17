"""Preserve physical page numbers when extracting native PDF text."""

import json
import subprocess
import sys
from io import BytesIO
from pathlib import Path

UNREADABLE_PAGE = "[No readable text on this page]"


def uploaded_pdf_pages(content: bytes, page_count: int, *, first_only: bool = False) -> list[str]:
    """Bound PDF parsing time and keep parser diagnostics out of request logs."""
    if not content.startswith(b"%PDF-"):
        return []
    command = [sys.executable, "-m", "medflow.document_text", str(page_count)]
    if first_only:
        command.append("--first-only")
    try:
        output = subprocess.check_output(
            command, input=content, stderr=subprocess.DEVNULL, timeout=10,
        )
        return json.loads(output)
    except (OSError, subprocess.SubprocessError, ValueError):
        return []


def extract_pdf_pages(path: Path, label: str) -> str:
    text = subprocess.check_output(
        ["pdftotext", "-q", "-raw", "-enc", "UTF-8", str(path), "-"], encoding="utf-8",
    )
    # Poppler terminates each physical page with a form feed, including empty pages.
    pages = text.removesuffix("\f").split("\f")
    return "\n\n".join(
        f"[{label}, page {number}]\n{page.strip() or UNREADABLE_PAGE}"
        for number, page in enumerate(pages, 1)
    )


if __name__ == "__main__":
    from pypdf import PdfReader

    reader = PdfReader(BytesIO(sys.stdin.buffer.read()), strict=True)
    if len(reader.pages) != int(sys.argv[1]):
        sys.exit(1)
    pages = reader.pages[:1] if "--first-only" in sys.argv else reader.pages
    json.dump([page.extract_text() for page in pages], sys.stdout)
