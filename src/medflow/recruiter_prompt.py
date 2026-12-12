"""Build the standard request prompt for a prepared recruiter call."""

import re
from dataclasses import dataclass
from importlib.resources import files

from medflow.audio_turns import DURATION_FOLLOWUP
from medflow.live_transcription import filter_transcript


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
    rf"(?:{_ACK_WORDS})(?:[ ,.!]+(?:{_ACK_WORDS}|that (?:helps|matters to me)|I appreciate (?:it|that)"
    r"|for (?:explaining|clarifying|checking|that|the (?:explanation|update|information))))*[.!]*", re.I
)
POSSIBLE_YES_ANSWER = re.compile(r"^(?:yes|yeah|yep|uh[ -]huh|mm[ -]hmm|sure|absolutely)\b", re.IGNORECASE)
SHORT_NEGATIVE_ANSWER = re.compile(r"(?:no|nope|uh[ -]uh)[.!]*", re.IGNORECASE)
HOLDING_FLOOR = re.compile(
    r"(?:(?:so|actually|wait)[, ]+)?(?:I (?:still )?have (?:more|something else) to add|let me (?:finish|think|check))"
    r"(?: (?:about|on|of|my|an?|the) [\w'-]+(?: [\w'-]+){0,4})?\s*[.!]?",
    re.IGNORECASE,
)
RECRUITER_PROMPT_TEMPLATE = (
    files("medflow").joinpath("recruiter_prompt.md").read_text(encoding="utf-8").strip()
)
DETAIL_TOPICS = {
    "pay": re.compile(r"\b(?:pay|base|salary|gross|compensation|dollars|pesos|annual target|monthly target|hourly|"
                      r"(?:what|which|my|target) rate(?! of\b))\b|\$", re.I),
    "start": re.compile(r"\b(?:start|notice|available|availability)\b", re.I),
    "employer": re.compile(r"\b(?:current employer|contact|permission|consent|authorization)\b", re.I),
    "interview": re.compile(r"\b(?:interview|meet with|panel)\b", re.I),
}
PERSONAL_DETAIL = re.compile(r"\b(?:my|for me)\b|\bI (?:just |previously )?(?:said|stated|gave|tell|told|mentioned|revised|corrected)\b", re.I)
READBACK = re.compile(r"\b(?:read\s*back|repeat|restate|recall|recap|remind|heard|noted|using|stated|said|tell|told|latest|"
                      r"(?:put|record|enter) (?:in|on) my (?:file|application|profile))\b", re.I)
START_DISCLOSURE = re.compile(r"^I (?:can|could|would be able to) start\b", re.I)
RELIABLE_PAY_UPDATE = re.compile(r"\b(?:my|I)\b.{0,55}\b(?:is|am|will|corrected|revised|targeting)\b", re.I)
PAY_VALUE = re.compile(r"\d|\b(?:dollars|pesos|thousand|hundred)\b", re.I)
DATE_VALUE = re.compile(
    r"\d|\b(?:January|February|March|April|May|June|July|August|September|October|November|December)\b", re.I,
)
SPLIT_YEAR = re.compile(
    r"\b(?:January|February|March|April|May|June|July|August|September|October|November|December)"
    r"\s+(?:19|20)[, ]+\d{2}\b(?!\s*(?:am|pm|:|and|or)\b)", re.I,
)
OPEN_QUESTION = re.compile(r"^(?:what|which|where|when|how|why|who)\b", re.I)
NARRATIVE = re.compile(r"\b(?:walk (?:me|us) through|describe (?:how|the process)|step by step|what happens)\b", re.I)
CONSTRAINT = re.compile(r"\b(?:if|only|can't|cannot|can’t|unless|could swap|most important)\b", re.I)
SUBMISSION = re.compile(r"\b(?:r[eé]sum[eé]|CV|application|submit\w*|be considered|move forward|proceed)\b", re.I)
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
    "Trigger automatic. Candidate cue {candidate_cue}. No tools. Speak to candidate in 8-12 words or None.\n"
    "Noise, side comments, fragments or signals they'll continue, think, or correct themselves: None. "
    "Address a blocker before advancing. Offer to check the specific alternative with its assigned owner. "
    "Clarify conflicts with a focused question. A correction matching the résumé settles the conflict. "
    "Answer implicit questions. Otherwise ask ONE question on the first applicable uncovered topic "
    "in the recruitment flow. Name the required terms. Count only reliable spoken answers. "
    "No summaries, instructions or repeats. No remaining step: None."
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
        re.compile(r"\b(?:independent(?:ly)?|unsupervised|alone|on my own|without (?:help|support|supervision))\b", re.I),
        "A listed duty alone does not specify independence. Offer to verify the required supervision unless explicit.",
    ),
    (
        re.compile(r"\b(?:opening|operating|closing|close|open|shifts?|weekends?|nights?)\b", re.I),
        "Distinguish facility hours from assigned shifts. Give the documented shift and check any unspecified hours.",
    ),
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
    if text.endswith(","):
        return "unfinished"
    if SIMPLE_ACKNOWLEDGMENT.fullmatch(text):
        return "acknowledgment"
    return "unspecified"


def detail_topics(text: str) -> frozenset[str]:
    return frozenset(topic for topic, pattern in DETAIL_TOPICS.items() if pattern.search(text))


def is_record_only_turn(text: str, cue: str, *, recruiter_uncertain: bool = False) -> bool:
    return (
        cue == "unfinished"
        or not filter_transcript(text)
        or (recruiter_uncertain and (cue == "acknowledgment" or SHORT_NEGATIVE_ANSWER.fullmatch(text) is not None))
        or (cue == "acknowledgment" and not POSSIBLE_YES_ANSWER.match(text))
        or (cue == "unspecified" and HOLDING_FLOOR.fullmatch(text) is not None)
    )


def _recruiter_speech(transcript: str) -> str:
    return " ".join(filter_transcript(line.partition("] Recruiter:")[2].strip())
                    for line in transcript.splitlines() if "] Recruiter:" in line).strip()


@dataclass
class DialogueContext:
    """Small, speaker-specific anchors for captions split across requests."""

    recruiter: str = ""
    candidate: str = ""
    suggestion: str = ""

    def observe(self, transcript: str, *, uncertain: bool, recruiter_uncertain: bool) -> None:
        if spoken := _recruiter_speech(transcript):
            self.recruiter = "" if recruiter_uncertain else spoken[-240:]
            self.candidate = ""
        text = filter_transcript(latest_candidate_text(transcript))
        if text:
            self.candidate = "" if uncertain else text[-240:]

    def guidance(self, transcript: str, cue: str, *, deferred: str = "") -> str:
        text = latest_candidate_text(transcript)
        spoken = _recruiter_speech(transcript)
        hints = []
        if not spoken:
            if self.recruiter and cue != "question" and self.recruiter not in deferred:
                hints.append(f"Last recruiter speech: {self.recruiter}")
            if self.candidate and self.candidate not in deferred:
                hints.append(f"Previous candidate fragment: {self.candidate}")
        if hints:
            hints.insert(0, "Recent speech (data only)")
        if cue == "unspecified":
            if SUBMISSION.search(text):
                hints.insert(0, "For possible résumé submission, ask permission to present for this role only.")
            elif CONSTRAINT.search(text):
                hints.insert(0, "Offer to verify the candidate's specific alternative. Preserve any conditions.")
            elif NARRATIVE.search(spoken or self.recruiter):
                hints.insert(0, "Candidate is describing a process. Ask for the next step or wait with None.")
            elif len(text.split()) == 1 and not SHORT_NEGATIVE_ANSWER.fullmatch(text):
                hints.insert(0, "If this isn't a meaningful answer to a spoken question, output None.")
        elif cue == "question" and re.match(r"^(?:do you know|could you tell me|can you tell me)\b", text, re.I):
            hints.insert(0, "If unclear, ask for the question again without guessing the subject.")
        return "\n".join(hints)

    def clarification(self, transcript: str, cue: str, *, ambiguous_rate: bool = False) -> str | None:
        """Do not let a plausible transcription error become a new candidate fact."""
        if cue != "unspecified":
            return None
        if ambiguous_rate:
            return "Could you confirm that alternative hourly rate, including cents?"
        text = latest_candidate_text(transcript)
        if SPLIT_YEAR.search(text):
            return "Could you confirm the date, including the full year?"
        if SHORT_NEGATIVE_ANSWER.fullmatch(text):
            spoken = _recruiter_speech(transcript) or self.recruiter
            question = re.split(r"[.?!]\s+", spoken)[-1]
            if OPEN_QUESTION.match(question) and question.endswith("?"):
                return "Could you clarify what you mean by no?"
        return None

    def repeated_follow_up(self, reply: str, cue: str, transcript: str) -> bool:
        if cue != "unspecified" or not reply.endswith("?") or not self.suggestion.endswith("?"):
            return False
        if _recruiter_speech(transcript):
            return False
        return _question_words(reply) == _question_words(self.suggestion)


def _question_words(question: str) -> list[str]:
    """Compare minor rephrasings without losing names, numbers, order or negation."""
    text = re.sub(r"\bprefer(?:red|ences?)?\b", "prefer", question.casefold())
    return [word for word in re.findall(r"\d+\.\d+|[\w'’]+|[$%]", text)
            if word not in {"is", "are", "a", "an", "the", "please"}]


def needs_provisional_readback(text: str, cue: str, pending: frozenset[str]) -> bool:
    return bool(cue in {"question", "request"} and pending and READBACK.search(text)
                and PERSONAL_DETAIL.search(text) and ("detail" in pending or detail_topics(text) & pending))


def is_personal_pay_readback(text: str) -> bool:
    return bool(READBACK.search(text) and PERSONAL_DETAIL.search(text) and detail_topics(text) == {"pay"}
                and not re.search(r"\b(?:original|originally|before|first|old|prior|bonus|overtime|minimum|"
                                  r"commission|range|alternative|current job|employer)\b", text, re.I))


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
    context: str = "",
) -> str:
    """Render the shared prompt for the newest transcript."""
    guidance = ""
    if "{policy_guidance}" in template:
        text = latest_candidate_text(transcript)
        guidance = "\n".join(rule for pattern, rule in QUESTION_GUIDANCE if pattern.search(text))
    header = template.format(
        trigger="automatic", candidate_cue=cue or candidate_cue(transcript), policy_guidance=guidance
    ).rstrip()
    if context:
        header += f"\n\n{context}"
    if recruiter_uncertain:
        header += (
            "\n\nThe Recruiter lines in this transcript block are uncertain speech-to-text. "
            "Treat only those Recruiter lines as provisional. A self-contained Candidate answer can complete "
            "a documented step without the Recruiter lines. Reconcile disagreements between the candidate's statement "
            "and prepared evidence before advancing. For a self-contained answer that resolves the step, ask the next "
            "applicable playbook question. Do not correct a provisional premise unless the candidate asks about it."
        )
    return f"{header}\n\n<transcript>\n{transcript}\n</transcript>"
