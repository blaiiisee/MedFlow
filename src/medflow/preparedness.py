"""Extract dated resume evidence and exact terms for a recruiter screen."""

import re
from dataclasses import dataclass

from medflow.document_text import UNREADABLE_PAGE
from medflow.models import CallContext, PreparednessReview


PAGE = re.compile(r"^\[(?:Job Listing|Resume|Recruitment Flow), page (\d+)]$", re.I)
EMPLOYMENT_DATES = re.compile(
    r"\b(?:(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|"
    r"sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.? \d{4}|"
    r"\d{4}[-/](?:0?[1-9]|1[0-2])|(?:0?[1-9]|1[0-2])/\d{4})\s*[-–—]\s*\S", re.I
)
BULLET = re.compile(r"^(?:[•●▪]|\* |- )\s*")
RESUME_END = re.compile(r"^(?:education|credentials\b|certifications\b|skills\b|fictional candidate\b)", re.I)
RESUME_FOOTER = re.compile(r"^(?:fictional candidate\b|\d+\s*/\s*\d+$)", re.I)
PAY_HEADING = re.compile(r"^(?:base (?:and|pay)|pay and annual incentive|compensation and pay|schedule and pay)\b", re.I)
ONSITE_HEADING = re.compile(r"^(?:onsite\b|work location\b|location and on.call\b|schedule$|schedule and pay\b)", re.I)
INTERVIEW_HEADING = re.compile(r"^(?:stage 2\b|next interview\b)", re.I)
QUALIFICATION_HEADING = re.compile(r"^(?:(?:minimum|required) and preferred experience|required for consideration)$", re.I)
SCOPE_HEADING = re.compile(r"^(?:role scope|team scope|scope of (?:the )?role|reporting and scope)\b", re.I)
CREDENTIAL_HEADING = re.compile(r"^(?:credential (?:evidence|requirements)|licensure requirements)\b", re.I)
START_HEADING = re.compile(r"^(?:target start|target and follow.up|start and onboarding)\b", re.I)
INTAKE_HEADING = re.compile(r"^(?:open items\b|open intake items|intake items still open|intake and consent)", re.I)
PROCESS_HEADING = re.compile(r"^(?:process and consent|reference consent|escalation and open items|handoff$)", re.I)
PLAYBOOK_SCHEDULE = re.compile(r"^(?:onsite onboarding|screen terms|onboarding schedule)\b", re.I)
LIVE_SOURCE_SECTIONS = (
    re.compile(r"^(?:operating scope|portfolio and team|portfolio and reporting lines|reporting and scope)$", re.I),
    re.compile(r"^(?:base|base pay|base and annual incentive|pay and annual incentive|base and shift supplement|base and incentive)$", re.I),
    re.compile(r"^(?:above.band base|shift supplement|remote exception|relocation(?: and benefits| reimbursement)?)$", re.I),
    re.compile(r"^(?:onsite and remote (?:eligibility|work)|work location|location and on.call schedule|reference consent|start timing|unpublished terms)$", re.I),
    re.compile(r"^(?:stage 2(?:$|\s*\|)|stage updates$)", re.I),
)
REVISION = re.compile(r"\brevision\s+(\d+)\b", re.I)
ONBOARDING = re.compile(
    r"\b(?:first|complete)\s+(?P<count>\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\s+"
    r"(?P<unit>(?:(?:scheduled|calendar|business)\s+)?(?:shifts|workdays|days))\b", re.I
)
CONFIRM_OWNER = re.compile(
    r"\b(?i:confirm (?:the )?(?:requirement|schedule|count) with) ([A-Z][\w&'-]*(?: [A-Z][\w&'-]*){0,5})\b"
)
NUMBER_WORDS = {word: number for number, word in enumerate(
    "one two three four five six seven eight nine ten eleven twelve".split(), 1
)}
NOTE_QUANTITY = re.compile(
    r"\d|\b(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\s+"
    r"(?:(?:calendar|business|scheduled|consecutive)\s+)?(?:days?|weeks?|months?|years?|shifts?|minutes?)\b",
    re.I,
)


@dataclass(frozen=True)
class OnboardingDisagreement:
    statements: tuple[str, str]
    owner: str | None

    def for_live_call(self, documents: CallContext) -> dict[str, str]:
        references = documents.model_dump()
        caution = "Onsite onboarding duration is unresolved."
        if self.owner:
            caution += f" The assigned verifier for onsite onboarding duration is {self.owner}."
        for source, statement in zip(("job_listing", "recruitment_flow"), self.statements, strict=True):
            pattern = r"\s+".join(re.escape(token) for token in statement.split())
            references[source] = re.sub(pattern, lambda _: caution, references[source], flags=re.I)
        return references


@dataclass(frozen=True)
class ScreeningSources:
    candidate: tuple[str, ...]
    terms: tuple[str, ...]
    requirements: tuple[str, ...]
    intake: tuple[str, ...]
    gaps: tuple[str, ...]
    source_issues: tuple[str, ...]
    onboarding_disagreement: OnboardingDisagreement | None = None

    def summary(self, notes: list[str]) -> str:
        parts = []
        if self.candidate:
            parts.append("Candidate evidence (Resume)\n" + "\n\n".join(self.candidate))
        if self.terms:
            parts.append("Published terms\n" + "\n\n".join(self.terms))
        if self.requirements:
            parts.append("Employer scope and qualification evidence\n" + "\n\n".join(self.requirements))
        if self.intake:
            parts.append("Recruiting process\n" + "\n\n".join(self.intake))
        if self.gaps or self.source_issues:
            parts.append("Evidence gaps and source checks\n" + "\n\n".join((*self.gaps, *self.source_issues)))
        parts.append(
            "Open items\n" + "\n".join(dict.fromkeys([
                "Confirm the candidate's current base target, notice, and earliest start.", *notes,
            ]))
        )
        return "\n\n".join(parts)

    def rating_context(self) -> str:
        return self.summary([])

    def screening_notes(self, notes: list[str]) -> list[str]:
        concise = [
            note for text in notes if (note := text.strip())
            and note.casefold().startswith(("confirm ", "ask ", "verify "))
            and not NOTE_QUANTITY.search(note)
        ]
        return concise[:4] or self.coverage_review().notes

    def coverage_review(self) -> PreparednessReview:
        evidence = " ".join(self.candidate)
        rating = 5 + sum((
            bool(re.search(r"\bfrom \d[\d,.]*%? to \d", evidence, re.I)),
            bool(re.search(r"\b(?:labor budget|staffed beds|FTE|coordinators|facilities)\b", evidence, re.I)),
            bool(self.requirements),
            bool(self.intake),
        ))
        rating = max(1, rating - len(self.gaps) - len(self.source_issues))
        return PreparednessReview(rating=rating, notes=[
            "Verify the qualifying experience and ownership of the reported outcomes.",
            "Confirm the candidate's current base target, notice, and earliest start.",
            "Confirm availability for the published onsite and coverage schedule.",
        ])


def cite_candidate_evidence(summary: str, resume: str) -> str:
    """Cite résumé pages when the candidate summary repeats a source passage."""
    heading = re.search(r"(?im)^Candidate evidence\b(?:[ \t]*(?:\(Resume\)|:))?", summary)
    if heading is None:
        return summary
    end = re.search(
        r"(?im)(?:^|\s)(?:Published terms|Open items)\b(?=[:\r\n]|$)", summary[heading.end():]
    )
    boundary = heading.end() + end.start() if end else len(summary)
    evidence = summary[heading.start():boundary].rstrip()
    if re.search(r"r[eé]sum[eé][^\n]*page\s+\d+", evidence, re.I):
        return summary

    def words(text: str) -> list[str]:
        return re.findall(r"[^\W_]+", text.casefold())

    evidence_words = words(evidence)
    phrases = set(zip(evidence_words, evidence_words[1:], evidence_words[2:], evidence_words[3:]))
    pages = set()
    current_page = None
    for line in resume.splitlines():
        if label := PAGE.fullmatch(line.strip()):
            current_page = label[1]
        elif current_page:
            terms = words(line)
            if phrases.intersection(zip(terms, terms[1:], terms[2:], terms[3:])):
                pages.add(current_page)
    if not pages:
        return summary
    end = heading.start() + len(evidence)
    citations = "; ".join(f"Resume, page {page}" for page in sorted(pages, key=int))
    return summary[:end] + f" ({citations})" + summary[end:]


def _resume_blocks(text: str) -> tuple[str, ...]:
    lines = [line.strip() for line in text.splitlines() if line.strip() and not PAGE.fullmatch(line.strip())]
    roles = [index for index, line in enumerate(lines) if EMPLOYMENT_DATES.search(line)]
    if not roles or not any(BULLET.match(line) for line in lines):
        return ()
    blocks = []
    for position, index in enumerate(roles[:3]):
        next_role = roles[position + 1] if position + 1 < len(roles) else len(lines)
        stop = next((number for number in range(index + 1, next_role) if RESUME_END.match(lines[number])), next_role)
        content = lines[index + 1:stop]
        bullets: list[str] = []
        for line in content:
            if BULLET.match(line):
                bullets.append(BULLET.sub("", line))
            elif bullets and not _heading(line):
                bullets[-1] += f" {line}"
        blocks.append("\n".join([lines[index], *bullets]))
    education = next((
        index for index in range(roles[0] + 1, len(lines))
        if RESUME_END.match(lines[index]) and not RESUME_FOOTER.match(lines[index])
    ), None)
    if education is not None:
        footer = next((index for index in range(education, len(lines)) if RESUME_FOOTER.match(lines[index])), len(lines))
        blocks.append("\n".join(lines[education:footer]))
    return tuple(blocks)


def _heading(line: str) -> bool:
    return bool(
        (len(line.split()) <= 9 and line[0].isupper() and line[-1] not in ".?!,;")
        or re.match(r"^Stage \d+\s*\|", line)
    )


def _sections(
    text: str, label: str, rules: tuple[re.Pattern[str], ...],
) -> tuple[tuple[str, ...], set[re.Pattern[str]]]:
    lines = [line.strip() for line in text.splitlines()]
    page = None
    selected = []
    covered: set[re.Pattern[str]] = set()
    for index, line in enumerate(lines):
        if marker := PAGE.fullmatch(line):
            page = marker[1]
        if not line or not _heading(line):
            continue
        headings = {rule for rule in rules if rule.match(line)}
        if not headings:
            continue
        paragraphs = []
        for paragraph in lines[index + 1:]:
            if not paragraph or PAGE.fullmatch(paragraph) or (
                paragraphs and paragraphs[-1].endswith((".", "?", "!")) and _heading(paragraph)
            ):
                break
            paragraphs.append(paragraph)
        if paragraphs:
            caption = f"{label} p. {page}" if page else label
            selected.append(f"{caption} | {line}\n{' '.join(paragraphs)}")
            covered.update(headings)
    return tuple(selected), covered


def _no_text(text: str) -> bool:
    return not any(
        line and line != UNREADABLE_PAGE and not PAGE.fullmatch(line)
        for line in (raw.strip() for raw in text.splitlines())
    )


def live_material_terms(references: dict[str, str]) -> tuple[str, ...]:
    """Surface exact, page-attributed clauses alongside the complete reference packet."""
    return tuple(
        section
        for key, label in (("job_listing", "Job Listing"), ("recruitment_flow", "Recruitment Flow"))
        for section in _sections(references[key], label, LIVE_SOURCE_SECTIONS)[0]
    )


def _missing_pages(text: str) -> tuple[str, ...]:
    lines = [line.strip() for line in text.splitlines()]
    return tuple(
        page[1] for current, following in zip(lines, lines[1:])
        if (page := PAGE.fullmatch(current)) and following == UNREADABLE_PAGE
    )


def _onboarding_term(section: str) -> tuple[int, str] | None:
    if match := ONBOARDING.search(section):
        count, unit = match["count"].casefold(), match["unit"].casefold()
        return (int(count) if count.isdigit() else NUMBER_WORDS[count]), unit
    return None


def _schedule_sources(
    listing: str, playbook: str, listing_schedule: tuple[str, ...],
) -> tuple[tuple[str, ...], tuple[str, ...], OnboardingDisagreement | None]:
    listing_revision, playbook_revision = REVISION.search(listing), REVISION.search(playbook)
    if listing_revision and playbook_revision and listing_revision[1] != playbook_revision[1]:
        return listing_schedule, (
            f"Revision mismatch. Job Listing revision {listing_revision[1]}, Recruitment Flow revision "
            f"{playbook_revision[1]}. Use the listing for published terms and verify the playbook's procedures are current.",
        ), None
    playbook_schedule, _ = _sections(playbook, "Recruitment Flow", (PLAYBOOK_SCHEDULE,))
    for published in listing_schedule:
        term = _onboarding_term(published)
        if term is None:
            continue
        for procedure in playbook_schedule:
            other = _onboarding_term(procedure)
            if other is None or other[0] == term[0] or other[1] != term[1]:
                continue
            owner = CONFIRM_OWNER.search(playbook)
            verify_with = owner[1] if owner else "the requisition owner"
            disputed = (
                f"Onsite onboarding is unresolved. The Job Listing specifies {term[0]} {term[1]}; "
                f"the Recruitment Flow specifies {other[0]} {other[1]}. "
                f"Verify the onboarding requirement with {verify_with} before advising the candidate."
            )
            source_statements = []
            following_policies = []
            for section in (published, procedure):
                body = section.split("\n", 1)[-1]
                paragraphs = re.split(r"(?<=\.)\s+", body, maxsplit=1)
                first = paragraphs[0]
                source_statements.append(first if _onboarding_term(first) else body)
                following_policies.append(paragraphs[1] if len(paragraphs) == 2 and _onboarding_term(first) else "")
            listing_following, playbook_following = following_policies
            common = listing_following if listing_following == playbook_following else ""
            resolved_terms = tuple(item for item in listing_schedule if item != published)
            if common:
                resolved_terms += (f"{published.splitlines()[0]} (shared ongoing policy)\n{common}",)
            return resolved_terms, (disputed,), OnboardingDisagreement(
                (source_statements[0], source_statements[1]), owner[1] if owner else None,
            )
    return listing_schedule, (), None


def screening_sources(documents: CallContext) -> ScreeningSources | None:
    candidate = _resume_blocks(documents.resume)
    no_resume = _no_text(documents.resume)
    terms, covered = _sections(
        documents.job_listing, "Job Listing", (PAY_HEADING, INTERVIEW_HEADING),
    )
    schedule, _ = _sections(documents.job_listing, "Job Listing", (ONSITE_HEADING,))
    if (not candidate and not no_resume) or len(covered) + bool(schedule) < 2:
        return None
    requirements, _ = _sections(
        documents.job_listing, "Job Listing", (SCOPE_HEADING, QUALIFICATION_HEADING, CREDENTIAL_HEADING),
    )
    target, _ = _sections(documents.job_listing, "Job Listing", (START_HEADING,))
    intake, _ = _sections(documents.recruitment_flow, "Recruitment Flow", (INTAKE_HEADING, PROCESS_HEADING))
    schedule, source_issues, onboarding_disagreement = _schedule_sources(
        documents.job_listing, documents.recruitment_flow, schedule,
    )
    gaps = []
    if no_resume:
        gaps.append(
            "No readable résumé evidence is available. Request a readable copy or OCR and verify employment dates, "
            "team scope, work volume and outcomes, metric ownership, and current credential documentation."
        )
    if pages := _missing_pages(documents.job_listing):
        gaps.append(
            f"Job Listing physical page(s) {', '.join(pages)} lack readable text. Request readable copies and verify "
            "any employer scope, qualification criteria, credential deadlines, and interview eligibility absent from "
            "the extracted evidence."
        )
    if PAY_HEADING not in covered:
        gaps.append(
            "Approved base, pay period, and commission terms are unavailable in the extracted listing. "
            "Verify the compensation terms with the hiring team."
        )
    if _no_text(documents.recruitment_flow):
        gaps.append(
            "No readable Recruitment Flow or playbook was supplied. Exception owners and reference consent "
            "procedures are unconfirmed. Verify them with the requisition owner before contacting the current employer."
        )
    published = tuple(dict.fromkeys(terms + schedule + target))
    return ScreeningSources(candidate, published, requirements, intake, tuple(gaps), source_issues, onboarding_disagreement)
