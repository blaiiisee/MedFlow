"""Build the standard request prompt for a prepared recruiter call."""

import re
from importlib.resources import files


CANDIDATE_LINE = re.compile(r"^\[\d{2}:\d{2}:\d{2}\] Candidate:\s*(\S.*)$")
DIRECT_REQUEST = re.compile(r"(?:^|[,.!?;]\s+)please\s+[\w'’-]+\s+\S", re.IGNORECASE)
_ACK_WORDS = r"yes|yeah|yep|ok(?:ay)?|sure|absolutely|thanks|thank you|great|perfect"
SIMPLE_ACKNOWLEDGMENT = re.compile(
    rf"(?:{_ACK_WORDS})(?:[ ,.!]+(?:{_ACK_WORDS}))*[.!]*", re.IGNORECASE
)
RECRUITER_PROMPT_TEMPLATE = (
    files("medflow").joinpath("recruiter_prompt.md").read_text(encoding="utf-8").strip()
)
RECORD_ONLY_CUES = {"unfinished", "acknowledgment"}
RECORD_ONLY_PROMPT = (
    "Trigger automatic. Candidate cue {candidate_cue}. "
    "Record this transcript in the call context. No tools. Reply exactly None."
)
REQUEST_CUE_PROMPT = (
    "Trigger automatic. Candidate cue {candidate_cue}. No tools. "
    "Acknowledge the latest candidate instruction in one short recruiter sentence. "
    "Repeat any revised value exactly and keep it attributed to the candidate. For a restriction, "
    "name who or what it applies to and repeat the condition that lifts it."
)
UNSPECIFIED_CUE_PROMPT = (
    "Trigger automatic. Candidate cue {candidate_cue}. "
    "Decide from the latest candidate speech whether the candidate explicitly asks the recruiter "
    "a question or gives the recruiter a direct instruction. Reply exactly None for statements, "
    "evidence, availability, preferences, and acknowledgments. Otherwise answer the request "
    "with one short recruiter sentence using the prepared documents and call history. No tools."
)
QUESTION_GUIDANCE = (
    (
        re.compile(r"\b(?:mobility|relocat\w*)\b.*\b(?:limit|cap|eligib\w*|qualif\w*|reimburs\w*)\b", re.I),
        'For relocation eligibility, use the sourced pattern "Up to [cap] with [required approval] '
        'if your pre-hire home is at least [road distance] from the site and you move closer."',
    ),
    (
        re.compile(r"\bremote\b", re.I),
        'For remote schedules, name the owner, written approval, onsite period and usual days. '
        'State the allowance and recurrence as "up to [number of days] per [period]."',
    ),
    (
        re.compile(r"\bsign[ -]on\b", re.I),
        'State the standard sign-on policy, then "[sponsor] can request up to [ceiling] for [approver] review."',
    ),
    (
        re.compile(r"\breferences?\b|\b(?:contact\w*|call)\b.*\b(?:employer|permission)\b", re.I),
        "For reference requirements give the count and required former role when asked. "
        "Use the playbook's exact consent type for current-employer contact.",
    ),
    (
        re.compile(r"\bwho\b.*\b(?:approv\w*|signs? off|reviews?)\b", re.I),
        "Name the approver and repeat all decisions they approve. Include the reviewer when asked "
        "for one. Say in writing only for approvals documented as written.",
    ),
    (
        re.compile(r"\b(?:pending|filing proof)\b.*\binterview\b|\binterview\b.*\bpending\b", re.I),
        'For pending credentials, combine both requirements in one sentence: "You can interview '
        'with [proof] and must have active [credential] by [deadline]."',
    ),
)


def _latest_candidate_text(transcript: str) -> str:
    for line in reversed(transcript.splitlines()):
        match = CANDIDATE_LINE.fullmatch(line.strip())
        if match:
            return match.group(1)
    raise ValueError("Transcript must include a timestamped Candidate line with speech.")


def candidate_cue(transcript: str) -> str:
    """Classify observable cues in the newest candidate speech."""
    text = _latest_candidate_text(transcript)
    if text.endswith(("...", "…")):
        return "unfinished"
    if text.endswith("?"):
        return "question"
    if DIRECT_REQUEST.search(text):
        return "request"
    if SIMPLE_ACKNOWLEDGMENT.fullmatch(text):
        return "acknowledgment"
    return "unspecified"


def build_recruiter_prompt(template: str, *, transcript: str, cue: str | None = None) -> str:
    """Render the shared prompt for the newest transcript."""
    guidance = ""
    if "{policy_guidance}" in template:
        text = _latest_candidate_text(transcript)
        guidance = "\n".join(rule for pattern, rule in QUESTION_GUIDANCE if pattern.search(text))
    header = template.format(
        trigger="automatic", candidate_cue=cue or candidate_cue(transcript), policy_guidance=guidance
    ).rstrip()
    return f"{header}\n\n<transcript>\n{transcript}\n</transcript>"
