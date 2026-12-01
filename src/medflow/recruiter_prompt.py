"""Build the standard request prompt for a prepared recruiter call."""

import re
from typing import Literal


CANDIDATE_LINE = re.compile(r"^\[\d{2}:\d{2}:\d{2}\] Candidate:\s*(.*)$")


def build_recruiter_prompt(
    template: str,
    *,
    trigger: Literal["automatic", "manual"],
    transcript: str = "",
    recruiter_request: str = "",
) -> str:
    """Render the shared prompt and carry forward any observable ending cue."""

    cue = "unspecified"
    if trigger == "automatic":
        for line in reversed(transcript.splitlines()):
            match = CANDIDATE_LINE.fullmatch(line.strip())
            if match:
                text = match.group(1).rstrip()
                if text.endswith(("...", "…")):
                    cue = "unfinished"
                elif text.endswith("?"):
                    cue = "question"
                break

    header = template.format(trigger=trigger, candidate_cue=cue)
    return (
        f"{header}\n\n"
        f"<transcript>\n{transcript or '(No new transcript.)'}\n</transcript>\n\n"
        f"<recruiter_request>\n{recruiter_request or '(No manual request.)'}\n</recruiter_request>"
    )
