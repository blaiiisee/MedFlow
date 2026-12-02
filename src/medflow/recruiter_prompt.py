"""Build the standard request prompt for a prepared recruiter call."""

import re
from importlib.resources import files


CANDIDATE_LINE = re.compile(r"^\[\d{2}:\d{2}:\d{2}\] Candidate:\s*(\S.*)$")
RECRUITER_PROMPT_TEMPLATE = (
    files("medflow").joinpath("recruiter_prompt.md").read_text(encoding="utf-8").strip()
)


def build_recruiter_prompt(template: str, *, transcript: str) -> str:
    """Render the shared prompt from the most recent candidate line."""

    for line in reversed(transcript.splitlines()):
        match = CANDIDATE_LINE.fullmatch(line.strip())
        if match is None:
            continue
        text = match.group(1)
        cue = "unspecified"
        if text.endswith(("...", "…")):
            cue = "unfinished"
        elif text.endswith("?"):
            cue = "question"
        header = template.format(trigger="automatic", candidate_cue=cue)
        return f"{header}\n\n<transcript>\n{transcript}\n</transcript>"
    raise ValueError("Transcript must include a timestamped Candidate line with speech.")
