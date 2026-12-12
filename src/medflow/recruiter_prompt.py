"""Build the standard request prompt for a prepared recruiter call."""

import re
from importlib.resources import files

from medflow.audio_turns import DURATION_FOLLOWUP


CANDIDATE_LINE = re.compile(r"^\[\d{2}:\d{2}:\d{2}\] Candidate:\s*(\S.*)$")
DIRECT_REQUEST = re.compile(r"(?:^|[,.!?;]\s+)please\s+[\w'’-]+\s+\S", re.IGNORECASE)
QUESTION_OPENING = re.compile(
    r"^(?:and\s+)?(?:"
    r"(?:who|what|which|when|where|why|how(?: (?:long|far(?: away)?|many|much|soon|often))?)\s+"
    r"(?:is|are|was|were|do|does|did|can|could|will|would|should|may)\b|"
    r"(?:who|what|when|where|why|how)(?:['’]s|['’]re)\b|"
    r"who\s+(?:leads?|runs?|owns?|handles?|reviews?|verifies?|signs?)\b|"
    r"(?:what|which)\s+(?:[\w'-]+\s+){1,5}(?:is|are|was|were|do|does|did|can|could|will|would|should)\s+"
    r"(?:I|we|you|they|it|there|the|my|your|this|that)\b|"
    r"(?:what|which)\s+(?:[\w'-]+\s+){1,5}(?:is|are|was|were)\s+"
    r"(?:on(?:[ -]?site)?|remote|required|approved|published|covered|included|available|next|open|eligible)\b|"
    r"(?:can|could|would|will|should|may)\s+(?:I|we|you|they|the)\b|"
    r"(?:is|are|do|does)\s+(?:it|there|you|that|the|my|your|this)\b)", re.I,
)
_ACK_WORDS = r"yes|yeah|yep|uh[ -]huh|mm[ -]hmm|ok(?:ay)?|sure|absolutely|thanks|thank you|great|perfect"
SIMPLE_ACKNOWLEDGMENT = re.compile(
    rf"(?:{_ACK_WORDS})(?:[ ,.!]+(?:{_ACK_WORDS}))*[.!]*", re.IGNORECASE
)
POSSIBLE_YES_ANSWER = re.compile(r"^(?:yes|yeah|yep|uh[ -]huh|mm[ -]hmm|sure|absolutely)\b", re.IGNORECASE)
SHORT_NEGATIVE_ANSWER = re.compile(r"(?:no|nope|uh[ -]uh)[.!]*", re.IGNORECASE)
HOLDING_FLOOR = re.compile(
    r"(?:I (?:still )?have (?:more|something else) to add|let me (?:finish|think))"
    r"(?: (?:about|on|of) (?:my |an? |the )?[\w'-]+(?: [\w'-]+){0,2})?\s*[.!]?",
    re.IGNORECASE,
)
RECRUITER_PROMPT_TEMPLATE = (
    files("medflow").joinpath("recruiter_prompt.md").read_text(encoding="utf-8").strip()
)
DETAIL_TOPICS = {
    "pay": re.compile(r"\b(?:pay|base|salary|gross|compensation|dollars|pesos|annual target|monthly target)\b|\$", re.I),
    "start": re.compile(r"\b(?:start|notice|available|availability)\b", re.I),
    "employer": re.compile(r"\b(?:current employer|contact|permission|consent|authorization)\b", re.I),
    "interview": re.compile(r"\b(?:interview|meet with|panel)\b", re.I),
}
PERSONAL_DETAIL = re.compile(r"\b(?:my|for me)\b|\bI (?:just |previously )?(?:said|stated|gave|tell|told|mentioned|revised|corrected)\b", re.I)
READBACK = re.compile(r"\b(?:read\s*back|repeat|restate|recall|recap|remind|heard|noted|using|stated|said|tell|told|latest)\b", re.I)
START_DISCLOSURE = re.compile(r"^I (?:can|could|would be able to) start\b", re.I)
RELIABLE_PAY_UPDATE = re.compile(r"\b(?:my|I)\b.{0,55}\b(?:is|am|will|corrected|revised|targeting)\b", re.I)
PAY_VALUE = re.compile(r"\d|\b(?:dollars|pesos|thousand|hundred)\b", re.I)
DATE_VALUE = re.compile(
    r"\d|\b(?:January|February|March|April|May|June|July|August|September|October|November|December)\b", re.I,
)
RECORD_ONLY_PROMPT = (
    "Trigger automatic. Candidate cue {candidate_cue}. "
    "Record this transcript in the call context. No tools. Reply exactly None."
)
UNCERTAIN_TRANSCRIPT_PROMPT = (
    "Trigger automatic. Candidate cue {candidate_cue}. Record this transcript in the call context as "
    "uncertain speech-to-text. Candidate amounts, dates, names, and permissions in this passage are provisional. "
    "A later readback of a provisional detail requires confirmation from the candidate or a later reliable "
    "correction. Preserve earlier reliable statements and the prepared source facts. No tools. Reply exactly None."
)
PROVISIONAL_READBACK_PROMPT = (
    "Trigger automatic. Candidate cue {candidate_cue}. Record this new transcript in context. "
    "Its latest request refers to a provisional detail. Keep that detail pending confirmation. "
    "No tools. Reply exactly None."
)
REQUEST_CUE_PROMPT = (
    "Trigger automatic. Candidate cue {candidate_cue}. No tools. "
    "Acknowledge the latest candidate instruction in one recruiter sentence, usually 8–12 words. "
    "Start with 'I've noted' for revised values and give the exact value and units. For a restriction, "
    "name who or what it applies to and repeat the condition that lifts it. Give priority to a restriction "
    "when the same turn also offers a reference. A request spoken on the call does not supply written consent. "
    "Acknowledge link requests without promising immediate delivery or presenting an interview as scheduled."
)
STATEMENT_CUE_PROMPT = (
    "Trigger automatic. Candidate cue {candidate_cue}. No tools. Output None or one short sentence the recruiter can say directly. "
    "Use reliable speech and prepared documents. In order:\n"
    "1. If the candidate only acknowledges, adds a side comment, or signals they'll continue, think, or correct themselves, output None.\n"
    "2. Address a blocker before advancing. If an above-band amount or conditional schedule is given, offer to verify that exact alternative "
    "with its assigned owner if known. When asking about a stated restriction, name that restriction. Keep conditional consent open. Speech cannot supply "
    "written consent. Never promise exceptions.\n"
    "3. Answer a clear question or instruction. A hypothetical question does not change a candidate's stated facts.\n"
    "4. For a résumé conflict, use the 12 words to ask for the exact disputed detail. Omit the recap of both claims. "
    "For example: 'How many people reported directly to you?' For an unlisted claim, ask for evidence only "
    "if required. A clear correction that agrees with the résumé resolves the earlier discrepancy. Ask only for missing screening details. "
    "A brief yes counts only for a pending question. Ignore earlier suggestions, uncertain speech, and examples as completion evidence.\n"
    "5. Ask about the first applicable uncovered topic in the recruitment flow when the candidate completes a step. "
    "Say the actual question, never a description of the action to take. With no applicable topic, output None."
)
NO_FLOW_STATEMENT_PROMPT = (
    "Trigger automatic. Candidate cue {candidate_cue}. No recruitment playbook was supplied. "
    "Use only the prepared documents and spoken turns. No tools. "
    "For a material objection or constraint, give one short recruiter sentence that asks what would work "
    "or offers to verify the candidate's stated alternative. Leave the owner unnamed. Never promise a change or just repeat published terms. "
    "Answer a clear candidate question or instruction. For any other turn, including a partial or completed "
    "screening answer, output exactly None."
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
            r"who(?:m|['’]s)?\b[^?]*\bnext|who\b[^?]*\binterviews?\s+me)\b", re.I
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
        "Use the exact amount and cadence. Ask to repeat an amount if the relevant stated amount was marked "
        "uncertain and has no later reliable correction; do not treat the old amount as the revised one.",
    ),
    (
        re.compile(r"\b(?:mobility|relocat\w*)\b.*\b(?:limit|cap|eligib\w*|qualif\w*|reimburs\w*)\b", re.I),
        'For relocation eligibility, give the cap and sourced conditions. Keep "at least", "road miles", '
        '"move closer" and "written approval" when the source has them, even if the full answer needs extra words.',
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
        re.compile(r"\b(?:base range|base pay|base salary|monthly base|annual base|placement commission|collecting commission)\b", re.I),
        "For approved compensation use the listing's exact currency and pay period. Preserve the gross or base basis "
        "and commission rule when asked. Correct an annual or monthly premise that conflicts with the listing.",
    ),
    (
        re.compile(r"\breferences?\b|\b(?:contact\w*|call)\b.*\b(?:employer|permission)\b", re.I),
        "For reference requirements give the count and required former role when asked. "
        "Use the playbook's exact consent type for current-employer contact. A spoken assertion isn't evidence "
        "of receipt of required written authorization. Until verified, say you'll wait for it.",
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
        "Include the budgeted FTE when asked. Use the exact titles and counts of direct reports. "
        "Identify any separate indirect report count the candidate asks about.",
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


def latest_candidate_text(transcript: str) -> str:
    for line in reversed(transcript.splitlines()):
        match = CANDIDATE_LINE.fullmatch(line.strip())
        if match:
            return match.group(1)
    raise ValueError("Transcript must include a timestamped Candidate line with speech.")


def live_reply_text(text: str) -> str:
    """Remove a trailing model-generated action label from a spoken suggestion."""
    return re.split(r"\n[ \t]*next action[ \t]*:", text.strip(), maxsplit=1, flags=re.I)[0].rstrip()


def candidate_cue(transcript: str) -> str:
    """Classify observable cues in the newest candidate speech."""
    text = latest_candidate_text(transcript)
    if text.endswith(("...", "…")):
        return "unfinished"
    if text.endswith("?") or QUESTION_OPENING.match(text) or DURATION_FOLLOWUP.match(text):
        return "question"
    if DIRECT_REQUEST.search(text):
        return "request"
    if SIMPLE_ACKNOWLEDGMENT.fullmatch(text):
        return "acknowledgment"
    return "unspecified"


def detail_topics(text: str) -> frozenset[str]:
    return frozenset(topic for topic, pattern in DETAIL_TOPICS.items() if pattern.search(text))


def is_record_only_turn(text: str, cue: str, *, recruiter_uncertain: bool = False) -> bool:
    return (
        cue == "unfinished"
        or (recruiter_uncertain and (cue == "acknowledgment" or SHORT_NEGATIVE_ANSWER.fullmatch(text) is not None))
        or (cue == "acknowledgment" and not POSSIBLE_YES_ANSWER.match(text))
        or (cue == "unspecified" and HOLDING_FLOOR.fullmatch(text) is not None)
    )


def needs_provisional_readback(text: str, cue: str, pending: frozenset[str]) -> bool:
    return bool(cue in {"question", "request"} and pending and READBACK.search(text)
                and PERSONAL_DETAIL.search(text) and ("detail" in pending or detail_topics(text) & pending))


def is_personal_pay_readback(text: str) -> bool:
    return bool(READBACK.search(text) and PERSONAL_DETAIL.search(text) and "pay" in detail_topics(text)
                and not re.search(r"\b(?:original|originally|before|first|old|prior)\b", text, re.I))


def update_provisional_topics(
    pending: frozenset[str], text: str, cue: str, *, uncertain: bool,
) -> frozenset[str]:
    topics = detail_topics(text)
    if uncertain:
        return pending | (topics or {"detail"})
    if not pending or cue == "question":
        return pending
    confirmed = set()
    if "pay" in topics and PAY_VALUE.search(text) and RELIABLE_PAY_UPDATE.search(text):
        confirmed.add("pay")
    if "start" in topics and DATE_VALUE.search(text) and (START_DISCLOSURE.match(text) or re.search(r"\bcorrect\b", text, re.I)):
        confirmed.add("start")
    if re.search(r"\bmy current employer is\s+\S", text, re.I):
        confirmed.add("employer")
    return pending - confirmed


def build_recruiter_prompt(
    template: str, *, transcript: str, cue: str | None = None, recruiter_uncertain: bool = False,
) -> str:
    """Render the shared prompt for the newest transcript."""
    guidance = ""
    if "{policy_guidance}" in template:
        text = latest_candidate_text(transcript)
        guidance = "\n".join(rule for pattern, rule in QUESTION_GUIDANCE if pattern.search(text))
    header = template.format(
        trigger="automatic", candidate_cue=cue or candidate_cue(transcript), policy_guidance=guidance
    ).rstrip()
    if recruiter_uncertain:
        header += (
            "\n\nThe Recruiter lines in this transcript block are uncertain speech-to-text. "
            "Treat only those Recruiter lines as provisional. A self-contained Candidate answer can complete "
            "a documented step without the Recruiter lines. Reconcile disagreements between the candidate's statement "
            "and prepared evidence before advancing. For a self-contained answer that resolves the step, ask the next "
            "applicable playbook question. Do not correct a provisional premise unless the candidate asks about it."
        )
    return f"{header}\n\n<transcript>\n{transcript}\n</transcript>"
