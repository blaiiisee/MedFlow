"""Select and render source-grounded evidence for a short recruiter handoff."""

import json
import re
from dataclasses import dataclass
from typing import Annotated

from pydantic import AliasChoices, BaseModel, BeforeValidator, Field, ValidationInfo

from medflow.models import LiveCallSummaryResponse, SummaryActionItem, SummaryItem, SummaryText
from medflow.recruiter_intent import accepts_interview, withdraws_interview


CALL_TRANSCRIPT_LINE = re.compile(
    r"\[((?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9])\] (Recruiter|Candidate):\s*(\S.*)"
)
SENTENCE_BOUNDARY = re.compile(r"(?<=[.!?])\s+(?=[\w$\"“])")
ABBREVIATION = re.compile(r"(?:\b[A-Z]|\ba\.m|\bp\.m|\b(?:Mr|Ms|Mrs|Dr|Jr|Sr|vs|No))\.$")
IMMEDIATE_CORRECTION = re.compile(
    r"^(?:(?:sorry|actually),\s*that was\b|(?:sorry,\s*)?(?:correction\b|I meant\b))", re.I
)
FIRST_PERSON_PROMISE = re.compile(r"\b(?:I|we)(?:['’]ll| will)\s+", re.I)
FOLLOW_UP_PROMISE = re.compile(
    r"^(?:I|we)(?:['’]ll| will) (?:follow up|be in touch|get back to you|reach out|"
    r"check|ask|send|email|call|record|confirm)\b", re.I
)
COMMITMENT_CUE = re.compile(
    r"\b(?:will|shall|agreed to|agreed that|committed to|promise to|(?:am|are) going to|"
    r"need(?:s)? to|must|let me)\b|['’]ll\b", re.I
)
WITHDRAWN_PROMISE = re.compile(
    r"^(?:(?:correction|actually)[,:.]\s*)?(?:I|we) (?:won['’]t|will not|no longer plan to) (?P<action>.+)",
    re.I,
)
OUTREACH_DEADLINE = re.compile(
    r"\b(?:follow up|call|email|message|send|get back to|reach out|reply|report back)"
    r"(?: (?!about\b|whether\b|if\b|assuming\b)[\w'’]+){0,5}?\s+"
    r"(?P<due>(?:(?:by|before|on|no later than)\s+(?:(?:this|next)\s+)?"
    r"(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday|noon|midnight|today|tomorrow)"
    r"|(?:within|in)\s+(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten)"
    r"\s+(?:(?:business|calendar|working)\s+)?(?:hours?|days?|weeks?)))\b",
    re.I,
)
MENTIONED_OWNER = re.compile(r"^([A-Z][\w&.-]*(?: [A-Z][\w&.-]*){0,4}) (?:will|shall)\s+")
PRIORITY_QUESTION = re.compile(
    r"current employer|before (?:contacting|you can (?:call|contact))|written permission|"
    r"start(?:ing)? (?:after|on|date)|unavailable on|earliest date|status update|"
    r"when should I (?:expect|hear)|(?:exception|increase) (?:on|for|to) (?:my|that|the amount)|"
    r"which days.{0,30}(?:in office|onsite|on-site|remote)|parking|transport(?:ation)? subsidy",
    re.I,
)
CURRENCY_CODE = r"USD|GBP|PHP|EUR|CAD|AUD|JPY|NZD|SGD|AED"
MONEY_AMOUNT = re.compile(
    rf"(?:[$£€₱¥]\s*|\b(?:{CURRENCY_CODE})\s+)\d|"
    rf"\b\d[\d,.]*(?:[km])?\s+(?:{CURRENCY_CODE}|dollars|euros|pesos|pounds|yen)\b",
    re.I,
)
PAY_TARGET = re.compile(r"\b(?:target|looking for|expect(?:ation)?|seeking|thinking)\b", re.I)
PAY_TARGET_UPDATE = re.compile(r"\bplease\s+(?:use|record|note|update)\b", re.I)
PAY_PERIOD = re.compile(r"\b(?:base|gross|salary|compensation|monthly|annual|per month|per year)\b", re.I)
START_OPTION = re.compile(r"\b(?:could|can|may|would) I start\b", re.I)
START_DECISION = re.compile(
    r"^(?:yes|no)\b|\b(?:can start|may start|approved?|confirmed?|declin(?:e|ed)|accepted?|works for us)\b", re.I,
)
SCOPE_TERMS = re.compile(
    r"\b(?:staffed beds|beds|budgeted (?:FTE|full-time equivalents)|clinics|hospitals|facilities|"
    r"(?:team|analytics) leads|coordinators|nurse managers|staffing coordinator|(?:direct )?labor budget)\b", re.I,
)
MEASURED_CHANGE = re.compile(r"\bfrom \d[\d,.]*%? to \d|\b(?:rose|fell|down|up) to \d", re.I)
OPEN_REQUEST = re.compile(r"^(?:please\b|I(?:'d| would) like (?:you to|to ask)\b)", re.I)
PRIORITY_IMPERATIVE = re.compile(r"^please\s+(?:ask|check|find out|confirm|follow up)\b", re.I)
CREDENTIAL_STATUS = re.compile(
    r"\b(?:board eligible|(?:certification|credential|licen[cs]e|APN) application (?:is )?pending|"
    r"exam (?:is )?(?:planned|scheduled) for)\b", re.I
)
IMPORTANT_SPEECH = re.compile(
    r"\b(?:salary|compensation|annual base|monthly base|notice period|signed offer|written offer|"
    r"start date|current employer|consent|permission|reference check|correction|readmissions|"
    r"direct labor budget|by (?:Monday|Tuesday|Wednesday|Thursday|Friday))\b|\b\d+(?:\.\d+)?%",
    re.I,
)
PENDING_ANSWER = re.compile(
    r"\b(?:no decision|still pending|no approval|not confirmed)\b|"
    r"\b(?:I|we)(?:['’]ll| will| need to| can) (?:check|ask|look into|let you know|follow up|be in touch)\b",
    re.I,
)
WITHDRAWN_REQUEST = re.compile(r"\b(?:never mind|withdraw|no longer need|drop that request)\b", re.I)
VERIFICATION_LIMIT = re.compile(
    r"\b(?:verif(?:y|ied|ication)|validate[ds]?|didn['’]t see|don['’]t have|unknown|not responsible)\b", re.I
)
START_TIMING = re.compile(
    r"\b(?:notice (?:period|is)|(?:need|have|require)\b.{0,50}\bnotice|"
    r"(?:can|could|cannot|can['’]t) start|(?:signed|written) offer\b.{0,25}\bstart)\b", re.I
)
NOTICE_TIMING = re.compile(
    r"\b(?:notice (?:period|is)|(?:need(?:s)?|require(?:s)?|have)\b.{0,40}\bnotice|"
    r"(?:need|require)\b.{0,35}\b(?:days|weeks|months)\b.{0,45}\b(?:signed|written) offer)\b",
    re.I,
)
OFFER_CONDITION = re.compile(r"^(?:if|provided|as long as)\b.{0,50}\b(?:offer|start)\b", re.I)
COMPENSATION_DECISION = re.compile(
    r"\b(?:yes|no|approved?|declin(?:e|ed)|agreed|cannot|can['’]t|do not offer|don['’]t offer)\b", re.I
)
WORK_LOCATION = re.compile(r"\b(?P<remote>remote(?:ly)?)\b|\b(?:in (?:the )?office|on[- ]?site|in person)\b", re.I)
WEEKDAY = re.compile(r"\b(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)s?\b", re.I)
TENTATIVE = re.compile(r"\b(?:maybe|I think|possibly|might|may be|tentative(?:ly)?)\b", re.I)
DIRECT_COMPENSATION_REPLY = re.compile(r"^(?:yes|no|absolutely|sure)\b", re.I)
STATUS_QUESTION = re.compile(r"\b(?:status update|when (?:should|will) I hear from you)\b", re.I)
ASSIGNMENT_REQUEST = re.compile(
    r"^(?:(?:can|could|would|will) you|please) (?:provide|send|email|submit|confirm|complete|bring|share|upload)\b",
    re.I,
)
EXPLICIT_ACCEPTANCE = re.compile(
    r"^(?:yes\b|absolutely\b|sure\b|agreed\b|I can do that\b|that works\b)"
    r"(?!\s+(?:not|if|unless|maybe)\b)", re.I
)
UNCONFIRMED_ACTION = re.compile(
    r"^(?:if|assuming|provided|subject to|tentatively|maybe|possibly|I think|we think)\b|"
    r"\b(?:I|we)\s+(?:might|may|could probably|can probably)\b", re.I
)
REFERENCE_POLICY_QUESTION = re.compile(r"\breferences?\b", re.I)
REFERENCE_POLICY_ANSWER = re.compile(
    r"\breferences?\b.*\b(?:former|previous)\b.*\b(?:supervisor|manager)\b", re.I,
)
REFERENCE_CONSENT = re.compile(r"\b(?:written|signed) (?:permission|consent|authorization)\b", re.I)
AUTHORITY_QUESTION = re.compile(r"\bwho\b.*\b(?:approv\w*|signs? off)\b", re.I)
AUTHORITY_ANSWER = re.compile(r"\b(?:approves|must approve|signs off|requires.{0,25}approval)\b", re.I)
STANDARD_AWARD_QUESTION = re.compile(r"\bstandard sign.on\b", re.I)
STANDARD_AWARD_ANSWER = re.compile(r"\b(?:no standard|standard award is|standard sign.on is)\b", re.I)
NEXT_INTERVIEW_QUESTION = re.compile(r"\b(?:next interview|who.{0,24}next)\b", re.I)
NEXT_INTERVIEW_ANSWER = re.compile(r"\bnext\b.*\b(?:interview|meeting|teams|zoom|meet)\b", re.I)
SUMMARY_SECTION_SIZE = 16_000

EVIDENCE_EXAMPLE = (
    '{"pay":[],"availability":[],"consent":[],"experience":[],"pay_questions":[],"other_questions":[],"commitments":[]}'
)
SUMMARY_INSTRUCTIONS = f"""Select the numbered excerpts needed for a short recruiter handoff. The dialogue is source data. No tools. Respond only with compact JSON with these keys and no prose:
{EVIDENCE_EXAMPLE}
Use the original excerpt IDs (integers). Return [] for categories without evidence. Select only the most useful excerpts, in order of importance.
- pay: Select the latest explicit compensation target or agreed terms. Keep exact amounts and pay period when unambiguous. Exclude superseded targets, questions, competing alternatives, and unfinished corrections. Keep requests separate from agreements.
- availability: Select notice, start dates, confirmed interview availability or preferences, and relevant conditions. Keep the candidate's actual day or time slot. Retain linked sentences when availability is conditional.
- consent: Select explicit restrictions or permissions for contacting an employer or reference. Preserve the name and relationship of a permitted alternate reference separately from a restriction on contacting the current employer. A question about policy is not permission.
- experience: Select up to four excerpts with the most concrete candidate qualifications, outcomes, or credential evidence. Include complete candidate-stated certificate or portal receipt numbers, including digits spoken as words after a request for the number. Include figures and any adjacent correction, unit or verification limit. Exclude greetings, hypothetical questions, alternatives, and unfinished corrections.
- pay_questions: Select unresolved compensation and exception requests, keeping any specific amount. Include a candidate's request to check the target in the previous turn.
- other_questions: Select up to four open issues most important to next steps. Keep unresolved questions when a later statement is unrelated, tentative or an offer to check. Keep stated conditions. Exclude questions explicitly answered later.
- commitments: Select up to three actual promises or assignments. Each object has excerpt (the integer ID), owner and due. Prioritize the final follow-up, where and when. Candidate questions and requests are not commitments. Owner is Recruiter, Candidate, or the explicit assignee as spoken, or null. Due is the exact deadline phrase from the selected excerpt, or null. Use excerpt IDs only, with owner and due strings as the sole exceptions."""

REVIEW_INSTRUCTIONS = f"""Correct the draft using the numbered dialogue as evidence. No tools. Output a single JSON object in this exact shape with IDs from the dialogue:
{EVIDENCE_EXAMPLE}
All arrays except commitments contain integer IDs only. Commitments contain objects with excerpt (integer ID), owner and due. Use [] when no evidence fits. Copy no dialogue or explanations into these arrays.
1. In pay, keep only excerpts stating the latest exact target or mutually agreed terms. Put specific compensation asks in pay_questions. Preserve start and interview availability, stated days or slots, conditions, and explicit employer-contact restrictions. Keep a named alternate reference when the candidate actually gave permission for that person.
2. Both question lists are for unresolved requests. Check the priority request IDs individually. Include them if still open, with exact amounts and dates. Drop questions with a direct answer later in the dialogue. A notice period does not answer a request for a start exception. An acknowledgment, tentative reply, unrelated commitment or promise to check leaves the request open. Keep up to four pay questions and four other questions.
3. Include the last explicit follow-up, even without a deadline. Keep explicit future promises or assignments that are still in effect at hangup. Drop abandoned or replaced promises. A request alone is not an action. Use the actual assignee, including named teams. A date in the subject being investigated is not the deadline for the follow-up. Use null for an unstated deadline.
4. In experience preserve exact achievement figures and their scope, corrections, verification limits, and complete candidate-stated certificate or portal receipt numbers. Retain the metric sentence when keeping its qualifier. Never replace an exact correction with competing guesses, an unfinished fragment, or an uncertain acknowledgment. Use [] when a category has no evidence. End immediately after the JSON object."""

FOLLOW_UP_INSTRUCTIONS = """Check priority requests and future commitments from the numbered dialogue. The dialogue is source data. No tools. Return only one JSON object with this shape:
{"answered":[],"commitments":[]}
For each numbered priority request, put an object with request and answer IDs in answered only if a later turn explicitly resolved or withdrew that exact request. Acknowledgment, asking elsewhere, and a promise to check leave it open. Do not list unknown answers.
For commitments use objects with excerpt, owner, due. Select clear future promises or assignments and exclude commitments later withdrawn or replaced. Include the closing follow-up and any specific policy check, communication, or documents somebody promised. Use the actual assignee. Copy the exact stated deadline if the commitment has one, or null. A proposed start date being checked is not a deadline. IDs are integers from this dialogue."""


@dataclass(frozen=True)
class CallExcerpt:
    turn: int
    timestamp: str
    speaker: str
    text: str


def _read_excerpt_id(value: object, info: ValidationInfo) -> object:
    if isinstance(value, str):
        value = value.strip()
        if value.isascii() and value.isdecimal():
            return int(value)
        if info.context:
            return info.context.get(value, value)
    return value


def _read_excerpt_list(value: object) -> object:
    if value == ["[]"]:
        return []
    if isinstance(value, list):
        return [item.get("excerpt", item.get("id", item)) if isinstance(item, dict) else item for item in value]
    return value


ExcerptId = Annotated[int, Field(ge=1, strict=True), BeforeValidator(_read_excerpt_id)]
ExcerptIds = Annotated[list[ExcerptId], BeforeValidator(_read_excerpt_list)]


class Commitment(BaseModel):
    excerpt: ExcerptId = Field(validation_alias=AliasChoices("excerpt", "id"))
    owner: SummaryText | None
    due: SummaryText | None


class CallSummaryEvidence(BaseModel):
    pay: ExcerptIds
    availability: ExcerptIds
    consent: ExcerptIds
    experience: ExcerptIds
    pay_questions: ExcerptIds
    other_questions: ExcerptIds
    commitments: list[Commitment | ExcerptId]

    def cited_ids(self) -> set[int]:
        return set(
            self.pay + self.availability + self.consent + self.experience
            + self.pay_questions + self.other_questions + [_action_id(action) for action in self.commitments]
        )


class AnswerEvidence(BaseModel):
    request: ExcerptId
    answer: ExcerptId


class FollowUpEvidence(BaseModel):
    answered: list[AnswerEvidence]
    commitments: list[Commitment | ExcerptId]

    def cited_ids(self) -> set[int]:
        return {index for item in self.answered for index in (item.request, item.answer)} | {
            _action_id(action) for action in self.commitments
        }


def excerpt_lookup(excerpts: dict[int, CallExcerpt]) -> dict[str, int]:
    """Accept a verbatim echoed excerpt in place of its numeric ID."""
    lookup = {}
    ambiguous = set()
    for index, excerpt in excerpts.items():
        previous = lookup.get(excerpt.text)
        if previous is not None and excerpts[previous].speaker != excerpt.speaker:
            ambiguous.add(excerpt.text)
        lookup[excerpt.text] = index
        lookup[f"{excerpt.speaker}: {excerpt.text}"] = index
    for text in ambiguous:
        del lookup[text]
    return lookup


def _sentences(text: str) -> list[str]:
    """Index complete statements while preserving their original words."""
    start = 0
    sentences = []
    for boundary in SENTENCE_BOUNDARY.finditer(text):
        sentence = text[start:boundary.start()]
        if not ABBREVIATION.search(sentence):
            sentences.append(sentence)
            start = boundary.end()
    sentences.append(text[start:])
    return sentences


def _split_long_excerpt(text: str) -> list[str]:
    passages = []
    while len(text) > 4000:
        boundary = text.rfind(" ", 1, 4000)
        if boundary == -1:
            boundary = 4000
        passages.append(text[:boundary])
        text = text[boundary:].lstrip()
    passages.append(text)
    return passages


def read_call_excerpts(transcript: str) -> dict[int, CallExcerpt]:
    excerpts: dict[int, CallExcerpt] = {}
    turn_number = 0
    for line_number, raw_line in enumerate(transcript.splitlines(), start=1):
        line = raw_line.strip()
        if not line:
            continue
        match = CALL_TRANSCRIPT_LINE.fullmatch(line)
        if match is None:
            raise ValueError(
                f"Transcript line {line_number} must be a timestamped Recruiter or Candidate turn with speech."
            )
        timestamp, speaker, speech = match.groups()
        turn_number += 1
        for sentence in _sentences(speech):
            for passage in _split_long_excerpt(sentence):
                excerpts[len(excerpts) + 1] = CallExcerpt(turn_number, timestamp, speaker, passage)
    if not excerpts:
        raise ValueError("Transcript must contain at least one turn.")
    return excerpts


def _is_request(excerpt: CallExcerpt) -> bool:
    return excerpt.text.endswith("?") or bool(OPEN_REQUEST.match(excerpt.text))


def _priority_requests(excerpts: dict[int, CallExcerpt]) -> list[int]:
    return [
        index for index, excerpt in excerpts.items()
        if excerpt.speaker == "Candidate"
        and (excerpt.text.endswith("?") or PRIORITY_IMPERATIVE.match(excerpt.text))
        and (PRIORITY_QUESTION.search(excerpt.text) or MONEY_AMOUNT.search(excerpt.text))
    ]


def build_call_summary_prompt(
    excerpts: dict[int, CallExcerpt], draft: CallSummaryEvidence | None = None
) -> str:
    dialogue = {index: f"{excerpt.speaker}: {excerpt.text}" for index, excerpt in excerpts.items()}
    prompt = SUMMARY_INSTRUCTIONS
    if draft is not None:
        prompt = (
            f"{REVIEW_INSTRUCTIONS}\n\nPriority request IDs: {json.dumps(_priority_requests(excerpts))}"
            f"\nDraft (JSON): {draft.model_dump_json()}"
        )
    return f"{prompt}\n\nDialogue (JSON): {json.dumps(dialogue, ensure_ascii=False)}"


def build_follow_up_prompt(excerpts: dict[int, CallExcerpt]) -> str:
    dialogue = {index: f"{excerpt.speaker}: {excerpt.text}" for index, excerpt in excerpts.items()}
    return (
        f"{FOLLOW_UP_INSTRUCTIONS}\n\nPriority request IDs: {json.dumps(_priority_requests(excerpts))}"
        f"\nDialogue (JSON): {json.dumps(dialogue, ensure_ascii=False)}"
    )


def summary_sections(excerpts: dict[int, CallExcerpt]) -> list[dict[int, CallExcerpt]]:
    if sum(len(excerpt.text) + 35 for excerpt in excerpts.values()) <= SUMMARY_SECTION_SIZE:
        return [excerpts]

    # Keep short responses in place so they can still resolve adjacent questions.
    latest = {(excerpt.speaker, excerpt.text): index for index, excerpt in excerpts.items()}
    compact = {
        index: excerpt for index, excerpt in excerpts.items()
        if len(excerpt.text) < 120 or latest[(excerpt.speaker, excerpt.text)] == index
    }
    if sum(len(excerpt.text) + 35 for excerpt in compact.values()) > SUMMARY_SECTION_SIZE * 3:
        compact = _prioritize_long_dialogue(compact)
    sections = []
    section: dict[int, CallExcerpt] = {}
    size = 0
    for index, excerpt in compact.items():
        length = len(excerpt.text) + 35
        if size + length > SUMMARY_SECTION_SIZE and section:
            sections.append(section)
            section = {}
            size = 0
        section[index] = excerpt
        size += length
    if section:
        sections.append(section)
    return sections


def _prioritize_long_dialogue(excerpts: dict[int, CallExcerpt]) -> dict[int, CallExcerpt]:
    indices = list(excerpts)
    anchors = set(indices[-12:]) | set(_priority_requests(excerpts))
    for index, excerpt in excerpts.items():
        text = excerpt.text
        if (
            MONEY_AMOUNT.search(text) or CREDENTIAL_STATUS.search(text) or IMPORTANT_SPEECH.search(text)
            or FOLLOW_UP_PROMISE.match(text) or IMMEDIATE_CORRECTION.match(text)
        ):
            anchors.add(index)
    neighbors = {neighbor for index in anchors for neighbor in (index - 1, index + 1)} - anchors
    # Sample the remaining dialogue across the whole call, including the opening.
    step = max(1, len(indices) // 24)
    ranked = list(reversed(sorted(anchors))) + sorted(neighbors) + indices[::step]
    keep = set()
    size = 0
    for index in dict.fromkeys(ranked):
        if index in excerpts:
            size += len(excerpts[index].text) + 35
            if size > SUMMARY_SECTION_SIZE * 2:
                break
            keep.add(index)
    return {index: excerpt for index, excerpt in excerpts.items() if index in keep}


def merge_summary_evidence(drafts: list[CallSummaryEvidence]) -> CallSummaryEvidence:
    return CallSummaryEvidence(**{
        field: [item for draft in drafts for item in getattr(draft, field)]
        for field in CallSummaryEvidence.model_fields
    })


def review_excerpts(draft: CallSummaryEvidence, excerpts: dict[int, CallExcerpt]) -> dict[int, CallExcerpt]:
    selected = list(draft.cited_ids()) + _priority_requests(excerpts)
    selected.extend(range(max(1, len(excerpts) - 7), len(excerpts) + 1))
    # Keep adjacent statements with each selection for qualifications and answers.
    nearby = {number for index in selected for number in range(index - 1, index + 3)}
    return {index: excerpt for index, excerpt in excerpts.items() if index in nearby}


def _action_id(action: Commitment | int) -> int:
    return action if isinstance(action, int) else action.excerpt


def summary_json_payload(reply: str) -> str:
    """Read the first complete JSON block when Hermes adds review commentary."""
    text = reply.lstrip()
    if text.startswith("```"):
        opening, _, rest = text.partition("\n")
        block, closing, _ = rest.partition("\n```")
        if opening.rstrip() in ("```", "```json") and closing:
            return block
    return reply


def _format_evidence(evidence: list[CallExcerpt]) -> SummaryItem:
    groups: list[str] = []
    speaker = None
    for excerpt in evidence:
        quoted = f'“{excerpt.text}”'
        if excerpt.speaker == speaker:
            groups[-1] += f" {quoted}"
        else:
            speaker = excerpt.speaker
            groups.append(f"{speaker}: {quoted}")
    return SummaryItem(
        text=" ".join(groups), timestamps=list(dict.fromkeys(excerpt.timestamp for excerpt in evidence))
    )


def _format_action(action: Commitment, excerpts: dict[int, CallExcerpt]) -> SummaryActionItem:
    excerpt = excerpts[action.excerpt]
    if action.due is not None and action.due not in excerpt.text:
        raise ValueError("Hermes returned a deadline outside the cited commitment.")
    if action.owner is not None and action.owner != excerpt.speaker and action.owner not in excerpt.text:
        raise ValueError("Hermes returned an owner outside the cited commitment.")
    owner = action.owner
    named = MENTIONED_OWNER.match(excerpt.text)
    if FIRST_PERSON_PROMISE.search(excerpt.text):
        owner = excerpt.speaker
    elif named and named[1] not in {"You", "They", "He", "She", "It"}:
        owner = named[1]
    due = action.due
    if FIRST_PERSON_PROMISE.search(excerpt.text):
        direct_deadline = OUTREACH_DEADLINE.search(excerpt.text)
        if direct_deadline and (due is None or due in direct_deadline["due"]):
            due = direct_deadline["due"]
    return SummaryActionItem(**_format_evidence([excerpt]).model_dump(), owner=owner, due=due)


def _experience_items(
    selected: list[int], excerpts: dict[int, CallExcerpt]
) -> list[SummaryItem]:
    # Preserve the original evidence and the immediately following correction together.
    turns: dict[int, list[CallExcerpt]] = {}
    for excerpt in excerpts.values():
        turns.setdefault(excerpt.turn, []).append(excerpt)
    corrections: dict[int, int] = {}
    previous_turn = None
    for turn, passages in turns.items():
        if previous_turn is not None and passages[0].speaker == turns[previous_turn][0].speaker:
            if IMMEDIATE_CORRECTION.match(passages[0].text):
                corrections[previous_turn] = turn
        previous_turn = turn

    matched: dict[int, list[CallExcerpt]] = {}
    correction_sources = {later: earlier for earlier, later in corrections.items()}
    for excerpt_id in sorted(set(selected)):
        excerpt = excerpts[excerpt_id]
        source_turn = correction_sources.get(excerpt.turn, excerpt.turn)
        if source_turn in corrections:
            earlier = turns[source_turn]
            later = turns[corrections[source_turn]]
            selected_corrections = [item for item in later if item is later[0] or item in matched.get(source_turn, [])]
            if excerpt in later and excerpt not in selected_corrections:
                selected_corrections.append(excerpt)
            matched[source_turn] = earlier + selected_corrections
        else:
            matched.setdefault(source_turn, []).append(excerpt)
    items = []
    for source_turn, evidence in matched.items():
        if source_turn in corrections:
            for extra in turns[corrections[source_turn]]:
                if extra not in evidence and VERIFICATION_LIMIT.search(extra.text) and not _is_request(extra):
                    evidence.append(extra)
        else:
            for extra in turns[source_turn]:
                if extra not in evidence and VERIFICATION_LIMIT.search(extra.text) and not _is_request(extra):
                    evidence.append(extra)
        item = _format_evidence(evidence)
        if source_turn in corrections:
            earlier = _format_evidence([excerpt for excerpt in evidence if excerpt.turn == source_turn])
            later = _format_evidence([excerpt for excerpt in evidence if excerpt.turn != source_turn])
            item.text = f"Original statement — {earlier.text} Correction — {later.text}"
        items.append(item)
    return items


def _candidate_pay_target(excerpts: dict[int, CallExcerpt]) -> int | None:
    return next((
        index for index, excerpt in reversed(excerpts.items())
        if excerpt.speaker == "Candidate" and not excerpt.text.endswith("?")
        and MONEY_AMOUNT.search(excerpt.text) and PAY_TARGET.search(excerpt.text)
        and PAY_PERIOD.search(excerpt.text)
        and (not _is_request(excerpt) or PAY_TARGET_UPDATE.search(excerpt.text))
    ), None)


def _candidate_experience_anchors(excerpts: dict[int, CallExcerpt]) -> tuple[list[int], set[str]]:
    scope_by_turn: dict[int, list[int]] = {}
    outcomes = []
    for index, excerpt in excerpts.items():
        if excerpt.speaker != "Candidate" or _is_request(excerpt):
            continue
        if SCOPE_TERMS.search(excerpt.text):
            scope_by_turn.setdefault(excerpt.turn, []).append(index)
        if MEASURED_CHANGE.search(excerpt.text):
            outcomes.append(index)
    scope = max(scope_by_turn.values(), key=lambda ids: sum(
        len(SCOPE_TERMS.findall(excerpts[index].text)) for index in ids
    ), default=[])
    if sum(len(SCOPE_TERMS.findall(excerpts[index].text)) for index in scope) < 2:
        scope = []
    anchors = scope + outcomes[:2]
    return anchors, {excerpts[index].timestamp for index in anchors}


def _direct_answers(excerpts: dict[int, CallExcerpt]) -> dict[int, int]:
    answers = {}
    for index, request in excerpts.items():
        location = WORK_LOCATION.search(request.text)
        if request.speaker != "Candidate" or not request.text.endswith("?"):
            continue
        schedule = location and re.search(r"\b(?:which|what) days\b", request.text, re.I)
        compensation = MONEY_AMOUNT.search(request.text)
        status_timing = STATUS_QUESTION.search(request.text)
        reference_policy = REFERENCE_POLICY_QUESTION.search(request.text)
        approval_authority = AUTHORITY_QUESTION.search(request.text)
        standard_award = STANDARD_AWARD_QUESTION.search(request.text)
        next_interview = NEXT_INTERVIEW_QUESTION.search(request.text)
        if not any((
            schedule, compensation, status_timing, reference_policy, approval_authority, standard_award, next_interview,
        )):
            continue
        for next_id in range(index + 1, len(excerpts) + 1):
            answer = excerpts[next_id]
            if answer.turn > request.turn + 1:
                break
            if answer.speaker != "Recruiter" or _is_request(answer):
                continue
            if status_timing and OUTREACH_DEADLINE.search(answer.text):
                answers[index] = next_id
                break
            if TENTATIVE.search(answer.text) or PENDING_ANSWER.search(answer.text):
                continue
            answer_location = WORK_LOCATION.search(answer.text)
            answers_schedule = (
                schedule and answer_location and bool(answer_location["remote"]) == bool(location["remote"])
                and WEEKDAY.search(answer.text)
            )
            answers_compensation = (
                compensation and DIRECT_COMPENSATION_REPLY.match(answer.text)
                and (MONEY_AMOUNT.search(answer.text) or re.search(r"\b(?:pay|bonus|salary|offer|allowance)\b", answer.text, re.I))
            )
            answers_references = reference_policy and REFERENCE_POLICY_ANSWER.search(answer.text)
            if answers_references and re.search(r"\b(?:permission|consent|contact)\b", request.text, re.I):
                answers_references = any(
                    REFERENCE_CONSENT.search(statement.text) for statement in excerpts.values()
                    if statement.turn == answer.turn
                )
            answers_policy = (
                answers_references
                or (approval_authority and AUTHORITY_ANSWER.search(answer.text))
                or (standard_award and not compensation and STANDARD_AWARD_ANSWER.search(answer.text))
                or (next_interview and NEXT_INTERVIEW_ANSWER.search(answer.text))
            )
            if answers_schedule or answers_compensation or answers_policy:
                answers[index] = next_id
                break
    return answers


def _confirmed_answers(follow_up: FollowUpEvidence | None, excerpts: dict[int, CallExcerpt]) -> dict[int, int]:
    answers = {
        item.request: item.answer for item in (follow_up.answered if follow_up is not None else [])
        if item.answer > item.request and not _is_request(excerpts[item.answer])
        and not PENDING_ANSWER.search(excerpts[item.answer].text)
        and not UNCONFIRMED_ACTION.search(excerpts[item.answer].text)
        and (
            not START_OPTION.search(excerpts[item.request].text)
            or START_DECISION.search(excerpts[item.answer].text)
            or WITHDRAWN_REQUEST.search(excerpts[item.answer].text)
        )
        and (
            not MONEY_AMOUNT.search(excerpts[item.request].text)
            or COMPENSATION_DECISION.search(excerpts[item.answer].text)
            or MONEY_AMOUNT.search(excerpts[item.answer].text)
            or WITHDRAWN_REQUEST.search(excerpts[item.answer].text)
        )
        and (
            excerpts[item.request].speaker != excerpts[item.answer].speaker
            or WITHDRAWN_REQUEST.search(excerpts[item.answer].text)
        )
    }
    answers.update(_direct_answers(excerpts))
    return answers


def _withdrawn_action_ids(excerpts: dict[int, CallExcerpt], candidates: dict[int, Commitment]) -> set[int]:
    withdrawn = set()
    for index, excerpt in excerpts.items():
        cancellation = WITHDRAWN_PROMISE.match(excerpt.text)
        if cancellation is None:
            continue
        action = cancellation["action"].rstrip(".!?").casefold()
        withdrawn.update(
            earlier for earlier in candidates
            if earlier < index and excerpts[earlier].speaker == excerpt.speaker
            and action in excerpts[earlier].text.casefold()
        )
    return withdrawn


def _accepted_assignments(
    excerpts: dict[int, CallExcerpt], commitments: dict[int, Commitment],
) -> dict[int, SummaryActionItem]:
    accepted = {}
    committed_turns = {excerpts[index].turn for index in commitments}
    for index, excerpt in excerpts.items():
        if not ASSIGNMENT_REQUEST.match(excerpt.text):
            continue
        reply = excerpts.get(index + 1)
        if (
            reply is None or reply.turn != excerpt.turn + 1 or reply.speaker == excerpt.speaker
            or reply.turn in committed_turns or not EXPLICIT_ACCEPTANCE.match(reply.text)
            or TENTATIVE.search(reply.text) or re.search(r"\b(?:not|if|unless|can't|cannot)\b", reply.text, re.I)
        ):
            continue
        deadline = OUTREACH_DEADLINE.search(excerpt.text)
        if weekday := WEEKDAY.search(reply.text):
            if weekday[0].casefold() not in excerpt.text.casefold():
                continue
        accepted[index] = SummaryActionItem(
            **_format_evidence([excerpt, reply]).model_dump(), owner=reply.speaker,
            due=deadline["due"] if deadline else None,
        )
    return accepted


def build_handoff(
    draft: CallSummaryEvidence,
    excerpts: dict[int, CallExcerpt],
    follow_up: FollowUpEvidence | None = None,
) -> LiveCallSummaryResponse:
    def selected(ids: list[int]) -> list[CallExcerpt]:
        return [excerpts[index] for index in dict.fromkeys(ids)]

    commitments = {}
    accepted_commitments = draft.commitments if follow_up is None else follow_up.commitments
    for action in accepted_commitments:
        if isinstance(action, int):
            action = Commitment(excerpt=action, owner=None, due=None)
        commitments[action.excerpt] = action
    if not draft.cited_ids().issubset(excerpts):
        raise ValueError("Hermes cited an excerpt outside the transcript.")
    for action in draft.commitments:
        index = _action_id(action)
        if FOLLOW_UP_PROMISE.match(excerpts[index].text):
            candidate = action if isinstance(action, Commitment) else Commitment(excerpt=index, owner=None, due=None)
            commitments.setdefault(index, candidate)

    notice = [
        index for index, excerpt in excerpts.items()
        if excerpt.speaker == "Candidate" and NOTICE_TIMING.search(excerpt.text) and not _is_request(excerpt)
    ]
    superseded = set()
    if notice:
        latest_notice_turn = excerpts[notice[-1]].turn
        superseded = {index for index in notice if excerpts[index].turn != latest_notice_turn}
    start_timing = {
        index for index, excerpt in excerpts.items()
        if excerpt.speaker == "Candidate" and not _is_request(excerpt)
        and (START_TIMING.search(excerpt.text) or index in notice)
        and index not in superseded
    }
    availability = draft.availability
    if start_timing:
        final_timing_turn = excerpts[max(start_timing)].turn
        latest_timing = [
            index for index, excerpt in excerpts.items()
            if excerpt.turn == final_timing_turn
            and (index in start_timing or OFFER_CONDITION.match(excerpt.text))
            and not _is_request(excerpt)
        ]
        availability = latest_timing + sorted(start_timing - set(latest_timing), reverse=True) + availability
    key_facts = []
    seen_facts = set()
    acceptance = None
    for excerpt in excerpts.values():
        if excerpt.speaker == "Candidate":
            if accepts_interview(excerpt.text):
                acceptance = excerpt
            elif withdraws_interview(excerpt.text):
                acceptance = None
    if acceptance is not None:
        key_facts.append(_format_evidence([acceptance]))
        seen_facts.add(acceptance)
    target = _candidate_pay_target(excerpts)
    pay = [target] if target is not None else draft.pay
    for category, limit in ((pay, 2), (availability, 3), (draft.consent, 2)):
        facts = [
            excerpt for excerpt in selected([index for index in category if index not in superseded])
            if excerpt not in seen_facts and not excerpt.text.endswith("?")
        ][:limit]
        if facts:
            key_facts.append(_format_evidence(facts))
            seen_facts.update(facts)
    answered = _confirmed_answers(follow_up, excerpts)
    verified_answers = [
        excerpts[index] for index in dict.fromkeys(answered.values())
        if excerpts[index] not in seen_facts and not WITHDRAWN_REQUEST.search(excerpts[index].text)
    ][:2]
    key_facts.extend(_format_evidence([answer]) for answer in verified_answers)
    seen_facts.update(verified_answers)
    experience_ids = [
        index for index in draft.experience
        if index not in superseded and excerpts[index] not in seen_facts and not excerpts[index].text.endswith("?")
    ]
    credential_ids = [
        index for index, excerpt in excerpts.items()
        if excerpt.speaker == "Candidate" and not _is_request(excerpt)
        and CREDENTIAL_STATUS.search(excerpt.text) and excerpt not in seen_facts
    ]
    experience_anchors, anchor_timestamps = _candidate_experience_anchors(excerpts)
    experience_ids = [index for index in experience_anchors if excerpts[index] not in seen_facts] + experience_ids
    experience_items = _experience_items(credential_ids + experience_ids, excerpts)
    priority_timestamps = anchor_timestamps | {excerpts[index].timestamp for index in credential_ids}
    experience_items.sort(key=lambda item: priority_timestamps.isdisjoint(item.timestamps))
    key_facts.extend(experience_items[:4])
    other_questions = list(dict.fromkeys(draft.other_questions))
    other_questions.sort(key=lambda index: PRIORITY_QUESTION.search(excerpts[index].text) is None)
    candidate_pay_turns = {excerpts[index].turn for index in draft.pay if excerpts[index].speaker == "Candidate"}
    pay_questions = [
        index for index in draft.pay_questions
        if excerpts[index].speaker == "Candidate" or excerpts[index].turn + 1 not in candidate_pay_turns
    ]
    question_ids = [index for index in pay_questions if _is_request(excerpts[index])][:4]
    question_ids.extend([index for index in other_questions if _is_request(excerpts[index])][:4])
    if follow_up is not None:
        priority = sorted(_priority_requests(excerpts), key=lambda index: not MONEY_AMOUNT.search(excerpts[index].text))
        question_ids = priority + question_ids
    for index, excerpt in excerpts.items():
        reply = excerpts.get(index + 1)
        if (
            excerpt.speaker == "Candidate" and _is_request(excerpt) and reply is not None
            and reply.turn == excerpt.turn + 1 and reply.speaker == "Recruiter"
            and (UNCONFIRMED_ACTION.search(reply.text) or PENDING_ANSWER.search(reply.text))
        ):
            question_ids.append(index)
    last_recruiter_turn = max(
        (excerpt.turn for excerpt in excerpts.values() if excerpt.speaker == "Recruiter"), default=0
    )
    closing = [
        index for index, excerpt in excerpts.items()
        if excerpt.turn == last_recruiter_turn and FOLLOW_UP_PROMISE.match(excerpt.text)
    ]
    for index in closing:
        commitments.setdefault(index, Commitment(excerpt=index, owner="Recruiter", due=None))
    withdrawn = _withdrawn_action_ids(excerpts, commitments)
    accepted = _accepted_assignments(excerpts, {
        index: action for index, action in commitments.items()
        if not UNCONFIRMED_ACTION.search(excerpts[index].text) and not _is_request(excerpts[index])
    })
    question_ids = [
        index for index in dict.fromkeys(question_ids) if index not in answered and index not in accepted
    ][:8]
    questions = [_format_evidence([excerpt]) for excerpt in selected(question_ids)]
    actions = [
        _format_action(commitments[index], excerpts) for index in dict.fromkeys(closing + list(commitments))
        if not excerpts[index].text.endswith("?") and COMMITMENT_CUE.search(excerpts[index].text)
        and not UNCONFIRMED_ACTION.search(excerpts[index].text)
        and not WITHDRAWN_PROMISE.match(excerpts[index].text) and index not in withdrawn
    ]
    actions.extend(accepted.values())
    highlights = (key_facts or questions)[:1] + actions[:1]
    summary = " ".join(item.text for item in highlights)
    return LiveCallSummaryResponse(
        summary=summary or "No substantive handoff items identified.",
        key_facts=key_facts,
        open_questions=questions,
        action_items=actions,
    )
