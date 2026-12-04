"""Preserve physical page numbers when extracting native PDF text with Poppler."""

import subprocess
from pathlib import Path

UNREADABLE_PAGE = "[No readable text on this page]"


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
