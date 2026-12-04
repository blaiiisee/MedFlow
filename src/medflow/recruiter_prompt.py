"""Build the standard request prompt for a prepared recruiter call."""

import re
from importlib.resources import files

from medflow.audio_turns import DURATION_FOLLOWUP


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
    "Acknowledge the latest candidate instruction in one recruiter sentence of at most 12 words. "
    "Start with 'I've noted' for revised values and give the exact value and units. For a restriction, "
    "name who or what it applies to and repeat the condition that lifts it."
)
UNSPECIFIED_CUE_PROMPT = (
    "Trigger automatic. Candidate cue {candidate_cue}. "
    "Decide from the latest candidate speech whether the candidate explicitly asks the recruiter "
    "a question or gives the recruiter a direct instruction. Reply exactly None for statements, "
    "evidence, availability, preferences, and acknowledgments. Otherwise answer the request "
    "in one recruiter sentence of at most 12 words using the prepared documents and call history. No tools."
)
QUESTION_GUIDANCE = (
    (
        DURATION_FOLLOWUP,
        "If this completes the immediately preceding candidate question about who they meet, "
        'answer both parts as "You’ll meet the [role] for [duration] minutes."',
    ),
    (
        re.compile(
            r"\b(?:interviewer|next (?:interview|round|meeting|conversation)|stage (?:2|two)|"
            r"who(?:m|'s)?\b[^?]*\bnext)\b", re.I
        ),
        'When asked who and how long, say "You’ll meet the [role] for [duration] minutes." '
        "Include the stage or platform only when requested.",
    ),
    (
        re.compile(r"\b(?:orientation|onboarding|training shifts?)\b", re.I),
        'For a disputed requirement with an assigned verifier, say "I’ll confirm with [verifier]." '
        "Give an exact count only when it is confirmed for that requirement.",
    ),
    (
        re.compile(
            r"\b(?:repeat|read back|recall|restate|heard|using)\b[^?]*\b(?:annual|salary|pay|target|figure|amount)\b|"
            r"\b(?:annual|salary|pay|target|figure|amount)\b[^?]*\b(?:give|gave|heard|stated|using|correction)\b", re.I
        ),
        "For a readback, retrieve the latest candidate-stated amount, including recorded turns answered with None. "
        "Use the exact amount and cadence. If the requested revision is absent, offer to reconfirm it.",
    ),
    (
        re.compile(r"\b(?:mobility|relocat\w*)\b.*\b(?:limit|cap|eligib\w*|qualif\w*|reimburs\w*)\b", re.I),
        'For relocation eligibility, give the cap and all sourced conditions. When applicable say '
        '"with written approval if your pre-hire home is at least [road distance] away and you move closer."',
    ),
    (
        re.compile(r"\bremote\b", re.I),
        'When asked about the recurring remote schedule, use "[owner] may approve [allowance per '
        'week/month] in writing, normally [usual days]" for those documented terms.',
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
    (
        re.compile(r"\b(?:reports? directly|direct reports?|budgeted headcount)\b", re.I),
        "Include the budgeted FTE when asked, and label the direct and indirect report counts.",
    ),
    (
        re.compile(r"\b(?:could|can|may) I start\b|\bstart.date exception\b", re.I),
        'For a different start date, say "I’ll check with [named decision owner]" if the sources explicitly '
        "assign that owner to start timing. Otherwise offer to check. Leave the date pending.",
    ),
    (
        re.compile(r"\b(?:hmo|medical|coverage)\b.*\b(?:elect\w*|enrol\w*|start)\b", re.I),
        'For the given start date, use the matching worked example when available. Say "Coverage starts '
        '[date/day] if you enroll [deadline from hire]". If the plan also requires eligibility '
        'confirmation, keep "and eligibility is confirmed" in the same sentence.',
    ),
    (
        re.compile(r"\b(?:when|which date)\b.*\b(?:incentive|first full (?:fiscal|calendar) quarter)\b", re.I),
        "When a start date is supplied, give the actual eligibility date using the published quarter starts.",
    ),
    (
        re.compile(r"\bshifts?\b.*\b(?:start\b.*\bend|end\b.*\bstart)\b", re.I),
        'For overnight hours, say "[days] at [start time] to [end time] the next day."',
    ),
    (
        re.compile(r"\b(?:fully onsite|initial.*onsite|initial.*on-site|onsite at the beginning)\b", re.I),
        'For the initial onsite requirement, say "The first [duration and unit] are onsite" and give the anchor.',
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
