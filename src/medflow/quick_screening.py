"""Answer narrowly scoped screening questions from explicit call and document evidence."""

import re
from dataclasses import dataclass

from medflow.preparedness import live_material_terms
from medflow.recruiter_intent import NO_EMPLOYER_CONTACT, is_interview_closing


DAY = r"Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday"
START_DAY = re.compile(
    rf"^(?:(?:actually[, ]+)?(?:change|update) my start (?:date|day) to "
    rf"|my (?:earliest )?start (?:day|date) is |I can start(?: on)? )({DAY})[.!]?$",
    re.I,
)
INTERVIEWER_QUESTION = re.compile(r"who (?:will interview me|is the interviewer|(?:leads|runs) the (?:next )?interview)")
INTERVIEW_LENGTH_FOLLOWUP = re.compile(r"(?:and|also)[, ]+how long(?: (?:is it|will it last))?")
INTERVIEW_MEDIUM = r"Google Meet|Microsoft Teams|Teams|Zoom"
INTERVIEWER = r"[\w'’-]+(?: [\w'’-]+){0,5}?"
INDEPENDENCE = re.compile(r"\b(?:independent(?:ly)?|unsupervised|alone|on my own|without (?:help|support|supervision))\b", re.I)
SHIFT_DUTY = re.compile(
    r"\b(?:I|we)\b[^?]{0,55}\b(open|clos)(?:e|ing)?\b\s+(?:the |a |this )?"
    r"(?:office|clinic|store|center|facility|site|department|practice|branch|unit|building|lab|pharmacy|shop)$", re.I,
)
LISTED_INTERVIEW = re.compile(
    rf"(?:^|(?<=[.!?]) )The (?P<owner>{INTERVIEWER}) leads (?:a|an) (?P<duration>[1-9]\d*)"
    rf"[- ]minute interview on (?P<platform>{INTERVIEW_MEDIUM})(?=\.|$)", re.I,
)


def _one(pattern: str, text: str) -> tuple[str, ...] | None:
    matches = {match.groups() for match in re.finditer(pattern, text, re.I | re.M)}
    return next(iter(matches)) if len(matches) == 1 else None


@dataclass(frozen=True)
class ScreeningFacts:
    hourly: str | None = None
    interview: tuple[str, str, str] | None = None
    orientation: str | None = None
    credential: str | None = None
    link_after_availability: bool = False
    equipment_escalation: bool = False
    independence_unspecified: bool = False
    shift: str | None = None

    @classmethod
    def from_references(cls, references: dict[str, str]) -> "ScreeningFacts":
        listing = references["job_listing"]
        flow = references["recruitment_flow"]
        hourly = _one(r"^Compensation\s*\n\s*(\$\s*\d[\d,.]*)\s*/\s*hour\.?\s*$", listing)
        interviews = set(re.findall(
            rf"^({INTERVIEW_MEDIUM}) with (?:the )?({INTERVIEWER}) for ([1-9]\d*) minutes?\.?[ \t]*$",
            flow, re.I | re.M,
        ))
        for section in live_material_terms(references):
            heading, body = section.split("\n", 1)
            if heading.startswith("Job Listing") and heading.partition(" | ")[2].casefold().startswith("stage 2"):
                interviews.update(match.group("platform", "owner", "duration") for match in LISTED_INTERVIEW.finditer(body))
        orientation = _one(rf"^({DAY})\s+on[- ]?site orientation\.?[ \t]*$", listing)
        credential = _one(r"^(?:credential requirement|required credential)\s*\n\s*([A-Z][A-Z0-9 -]{1,20})\.?[ \t]*$", listing)
        shift = _one(r"^(?:schedule|shift)\s*[:\n]\s*(day|evening|night) shift\b", listing)
        return cls(
            independence_unspecified=bool(listing.strip()) and not (
                INDEPENDENCE.search(listing) or re.search(r"\b(?:autonom\w*|solo|supervised|oversight)\b", listing, re.I)
            ),
            shift=shift[0].lower() if shift and not re.search(
                r"\b(?:opening|closing|rotating|varying|variable|alternating)\b|\b(?:or|and) (?:night|evening|day)\b",
                listing, re.I,
            ) else None,
            hourly=hourly[0] if hourly else None,
            interview=next(iter(interviews)) if len(interviews) == 1 else None,
            orientation=orientation[0].title() if orientation else None,
            credential=credential[0].strip() if credential else None,
            link_after_availability=bool(re.search(
                r"^Recruiter sends the interview link after confirming availability\.?[ \t]*$", flow, re.I | re.M
            )),
            equipment_escalation=not re.search(r"equipment reimbursement", listing, re.I) and bool(re.search(
                r"^When equipment reimbursement is unknown, offer to check with the employer\.?[ \t]*$", flow, re.I | re.M
            )),
        )

    def answer(
        self, text: str, cue: str, *, start: str | None, accepted: bool, follows_interviewer: bool = False,
    ) -> str | None:
        if is_interview_closing(text, accepted):
            return "None"
        if NO_EMPLOYER_CONTACT.fullmatch(text):
            return "Understood, I won’t contact your current employer."
        if cue == "unspecified" and (new_start := START_DAY.fullmatch(text)):
            return f"I have your start date as {new_start[1].title()}."
        if cue != "question":
            return None
        q = text.strip().rstrip("?.!").casefold()
        # A general duty or facility hours alone do not establish these extra obligations.
        if text.count("?") <= 1 and not re.search(r"\b(?:and|or)\s+(?:how|who|what|which|can|when|will|do|would)\b", q):
            if (self.independence_unspecified and INDEPENDENCE.search(q)
                    and re.search(r"\b(?:i|we)\b[^.?!]*\b(?:expected|required|have to|need to|responsible for)\b"
                                  r"[^.?!]*\b(?:independently|alone|unsupervised|on my own|without (?:help|support|supervision))$", q)):
                return "I'll confirm whether you'd need to do that independently."
            if self.shift and (duty := SHIFT_DUTY.search(q)):
                task = "opening" if duty[1] == "open" else "closing"
                return f"The listing says {self.shift} shift. I'll confirm any {task} duties."
        if self.hourly and re.fullmatch(r"(?:is|what is) the base (?:pay|rate)(?: \$?\d[\d,.]* (?:an|per) hour)?", q):
            return f"The base pay is {self.hourly} per hour."
        if self.interview:
            platform, interviewer, duration = self.interview
            if re.fullmatch(r"(?:which|what) platform (?:will you use|is used) for (?:the|my) interview", q):
                return f"The interview uses {platform}."
            if INTERVIEWER_QUESTION.fullmatch(q):
                return f"You’ll meet the {interviewer}."
            question, conjunction, followup = q.partition(" and ")
            if conjunction and INTERVIEWER_QUESTION.fullmatch(question) and followup in {"how long is it", "how long will it last"}:
                return f"You’ll meet the {interviewer} for {duration} minutes."
            if re.fullmatch(r"(?:and )?how long,? (?:will|does) (?:the|my) interview (?:last|take)", q) or (
                follows_interviewer and INTERVIEW_LENGTH_FOLLOWUP.fullmatch(q)
            ):
                return f"The interview lasts {duration} minutes."
            if self.link_after_availability and re.fullmatch(
                rf"(?:will|do) i need (?:a |the )?(?:{re.escape(platform.casefold())} )?(?:interview )?link(?: for (?:that|the|my) interview)?",
                q,
            ):
                return f"I’ll send the {platform} link after confirming your availability."
        if self.orientation and re.fullmatch(r"(?:which|what) day is the on[- ]?site orientation", q):
            return f"The onsite orientation is on {self.orientation}."
        if self.credential and re.fullmatch(r"(?:which|what) credential (?:does this position require|is required)", q):
            return f"This position requires {self.credential}."
        if self.equipment_escalation and re.fullmatch(
            r"(?:can you tell me )?(?:the amount of |how much is )?(?:the )?equipment reimbursement", q
        ):
            return "I’ll check the equipment reimbursement amount with the employer."
        if start and re.fullmatch(r"(?:what|which) start (?:day|date) do you have for me(?: now)?", q):
            return f"I have your start date as {start}."
        return None
