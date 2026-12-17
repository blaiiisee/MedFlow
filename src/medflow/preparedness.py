"""Extract dated resume evidence and exact terms for a recruiter screen."""

import re
import unicodedata
from collections.abc import Callable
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


IDENTITY_DELIMITERS = str.maketrans({"：": ":", "｜": "|", "¦": "|", "，": ","})
IDENTITY_PUNCTUATION = str.maketrans("’‘‐‑–—", "''----")
REQUISITION_CODE = r"[A-Z]{1,8}(?:[-‐‑–—][A-Z]{1,8}){0,3}[-‐‑–—]\d{2,8}"
RESUME_BANNER = (rf"(?:{REQUISITION_CODE}\s*[/|:–—]\s*)?"
                 r"(?:candidate )?(?:r[eé]sum[eé]|curriculum vitae|cv)(?: synthetic sample)?")
LISTING_BANNER = (rf"(?:candidate-facing )?job (?:listing|posting)(?: synthetic sample)?(?: {REQUISITION_CODE})?|"
                  r"(?:published )?requisition(?:\s*[:#]\s*|\s+)[\w-]+(?:, revision \d+)?")
NAME_LABEL = r"candidate(?: name)?|full name|name"
TITLE_LABEL = r"job title|position(?: title)?|role"
FACILITY_LABEL = r"(?:hiring )?(?:facility(?: name)?|employer|organization)|company(?: name)?"
MISSING_IDENTITY = re.compile(
    r"(?:unknown|not (?:available|disclosed|listed|provided|specified|named|yet determined)|"
    r"unavailable|undisclosed|confidential(?: (?:client|employer|facility))?|anonymous|private|"
    r"client (?:confidential|undisclosed)|n\s*/?\s*a|none|tbd|[-–—]+)", re.I,
)
EMPLOYMENT_SECTION = re.compile(
    r"(?:professional |work |relevant |clinical )?experience|employment(?: history)?|work history", re.I,
)
RESUME_SECTION = re.compile(
    rf"{EMPLOYMENT_SECTION.pattern}|(?:professional |career )?summary|"
    r"education|qualifications|credentials|certifications|"
    r"(?:technical |professional |key )?skills|(?:professional |personal )?profile|career highlights|"
    r"contact(?: information| details)?|personal information", re.I,
)
LISTING_SECTION = re.compile(
    rf"(?:{TITLE_LABEL}|{FACILITY_LABEL}|job description|about (?:the |us\b)?(?:company|role|position)?|"
    r"(?:role|position|job)(?:, .+| (?:at a glance|scope|authority|responsibilities)\b.*)|"
    r"(?:scope|decision|budget|reporting) (?:and |of )?.*authority|"
    r"(?:position |role |job )?(?:overview|summary|requirements|qualifications|responsibilities)(?: (?:of|for) .+)?|"
    r"benefits|compensation|base(?: pay| and .+)?|schedule|location|operating scope|how to apply|"
    r"(?:minimum|required) and preferred experience|(?:next interview|stage \d+)(?:\s*\|.*)?)", re.I,
)
ORGANIZATION = re.compile(
    r"\b(?:hospital|health(?:care)?|clinics?|cent(?:er|re)s?|institut(?:e|ion)|university|college|"
    r"associates|group|network|system|services|solutions|partners|agency|school|foundation|association|"
    r"authority|council|department|staffing|recruitment|alliance|cooperative|pavilion|"
    r"recruiting|corp(?:oration)?|inc|llc|ltd|pllc)\.?$|^(?:university|college) of\b", re.I,
)
CONTACT = re.compile(r"[^\s@|]+@[^\s@|]+\.[^\s@|]+|(?:\+\d{1,3}[ .-]?)?\(?\d{3}\)?[ .-]?\d{3}[ .-]?\d{4}\b")
LOCATION_LABEL = re.compile(r"(?:work |job )?location\s*:\s*(.+)", re.I)
LOCATION = re.compile(
    r"\b(?:\d{5}(?:-\d{4})?|[A-Z]\d[A-Z] ?\d[A-Z]\d)$|^\d+\s+\S|\bcounty$|,\s*[A-Z]{2}$", re.I,
)
REGION_CODES = frozenset((
    "AK AL AR AZ CA CO CT DC DE FL GA HI IA ID IL IN KS KY LA MA MD ME MI MN MO MS MT NC ND NE NH NJ NM NV NY "
    "OH OK OR PA RI SC SD TN TX UT VA VT WA WI WV WY AB BC MB NB NL NS NT NU ON PE QC SK YT"
).split())
WORK_METADATA = re.compile(
    r"(?:work (?:mode|arrangement)|(?:employment|job) type|schedule|department)\s*:.*|"
    r"part[ -]?time|full[ -]?time|per diem|prn|temporary|permanent|contract(?:[ -]to[ -]hire)?|"
    r"hybrid|(?:fully )?remote|work from home|on[ -]?(?:site|premises)|in[ -]person|weekends?|"
    r"(?:mon|tues|wednes|thurs|fri|satur|sun)day|(?:day|night|evening|rotating) shifts?", re.I,
)
DEPARTMENT = re.compile(r"team|department|.+ (?:team|department)|department\s*:\s*.+", re.I)
# These terms can describe a service or a role as well as an organization.
FACILITY_SERVICE = re.compile(
    r"\s(?:pharmacy|rehab(?:ilitation)?|collaborative|support|diagnostics|therapy|hospice|outreach|"
    r"imaging|counseling|assisted living|home care)$", re.I,
)
CREDENTIAL = re.compile(
    r"(?:,\s*|\s+)(?:M\.?H\.?A\.?|CRCR|NEA?\s*[-‐‑–—]\s*BC|"
    r"R\.?N\.?|LPN|LVN|CNA|BSN|M\.?S\.?N\.?|DNP|APRN|CRNP|CARN-AP|CRNA|ACNP|WHNP|"
    r"ANP|PNP|(?:PMH|F|AGAC|AGPC)?NP(?:\s*[-‐‑–—]\s*(?:BC|C))?|PA\s*[-‐‑–—]\s*C|"
    r"M\.?D\.?|D\.?O\.?|(?:Ph|Ed|Psy)\.?D\.?|LCSW|LICSW|LPC|PT|DPT|OTR\s*/\s*L)\s*$", re.I,
)
NAME_SUFFIX = re.compile(r"(?:,\s*|\s+)(Jr\.?|Sr\.?|II|III|IV|V)$", re.I)
NAME_PARTICLES = frozenset("al bin da de del della den der di dos du el la le van von y".split())
# Match occupational phrases, never an isolated surname such as Baker, Nurse or Dean.
OCCUPATION = re.compile(
    r"\b(?:(?:senior|junior|lead|staff|chief|regional|certified|licensed|registered|practical|"
    r"clinical|health\s*care|medical|physician|nurse|nursing|dental|radiology|surgical|pharmacy|"
    r"administrative|executive|office|operations|insurance|verification|patient|access|billing|"
    r"coding|revenue|cycle|claims|account|sales|client|relations|customer|service|support|"
    r"business|development|talent|acquisition|human|resources|recruitment|recruiting|staffing|"
    r"research|care|case|practice|program|project|financial|technical|marketing|intake|"
    r"primary|family|mental|health|psychiatric|anesthesia|emergency|room|critical|travel|"
    r"occupational|physical|respiratory|behavioral|oncology|pediatric|cardiac|intensive|"
    r"quality|assurance|compliance|enrollment|records|credentialing|authorization|"
    r"prior|referral|laboratory|imaging|outreach|placement|sourcing|scheduling|"
    r"specialty|unit|manager|assistant|associate|general|outpatient|inpatient)\s+){1,6}"
    r"(?:recruiter|specialist|partner|representative|coordinator|nurse|associate|analyst|"
    r"assistant|practitioner|director|accountant|technician|officer|manager|supervisor|lead|"
    r"therapist|administrator|consultant|executive|liaison|physician|anesthetist|agent|"
    r"engineer|scheduler|clerk|coder|biller|aide|technologist|sourcer|strategist|educator|"
    r"auditor|scientist|receptionist|advisor|trainer|planner)\b", re.I,
)
OTHER_PERSON = re.compile(
    r"(?:(?:professional |personal )?references?|(?:previous |former |current )?"
    r"(?:supervisor|manager)|recruiter|emergency contact)\s*:?", re.I,
)
QUALIFICATION_INTRO = re.compile(
    r"^(.{3,120}?) (?:has )?(?:completed|earned|obtained|holds|received) "
    r"[^.!?]{1,160}\b(?:training|course|degree|diploma|certification|license|certificate)\b", re.I,
)
AGENCY_FIELD = r"posted by|recruit(?:ing|ment) agency"
AGENCY_LABEL = re.compile(rf"(?:(?:{AGENCY_FIELD})\s*(?::\s*|\s+)|recruiter\s*:\s*)(.+)", re.I)
AGENCY_PROSE = re.compile(
    r"^(?P<agency>[^:|]{2,100}?)\s+(?:(?:is|are)\s+)?(?:recruiting|hiring)\b.*"
    r"\b(?:on behalf of|for (?:an?|our|the) (?:undisclosed |confidential )?client)\b", re.I,
)
PROSE = re.compile(r"\b(?:is|are|will|must|should|has|have|seeking|recruiting for)\b", re.I)
DESCRIPTION = re.compile(r"^(?:we|you|they|this|the|our|a|an)\s", re.I)
ROLE_PHRASE = re.compile(r"\b(?:director|head|manager|chief|coordinator|supervisor|lead|president)\s+of\b", re.I)
ROLE_LEVEL = re.compile(r"\b(?:director|manager|chief|coordinator|supervisor|lead|president)$", re.I)
DATED_ROLE = re.compile(
    r"(.{2,100}?)\s*(?:[/|–—]|\s-\s)\s*(?:[a-z]{3,9}\.?\s+|\d{1,2}/)?\d{4}"
    r"(?:[-/]\d{1,2})?\s*(?:to\b|[-–—])\s*\S", re.I,
)


def _identity_lines(text: str) -> list[str]:
    lines = []
    for raw in text.splitlines():
        line = unicodedata.normalize("NFC", raw).translate(IDENTITY_DELIMITERS).strip()
        line = re.sub(r"^#{1,6}\s*|\s+#{1,6}$", "", line)
        line = re.sub(r"(\*\*|__|\*)(?=\S)(.+?)(?<=\S)\1", r"\2", line)
        if line := " ".join(line.split()):
            lines.append(line)
    return lines


def _first_heading(lines: list[str], banner: str) -> list[str]:
    for index, line in enumerate(lines):
        page = PAGE.fullmatch(line)
        if (page and page[1] != "1") or line == UNREADABLE_PAGE:
            return []
        if page or re.fullmatch(banner, line, re.I):
            continue
        if banner == RESUME_BANNER and (line == "1" or (
                re.match(r"^(?:university|college|school)\b", line, re.I) and
                any(re.fullmatch(RESUME_BANNER, item, re.I) for item in lines[index + 1:index + 3])) or (
                ORGANIZATION.search(line) and index + 1 < len(lines)
                and re.fullmatch(RESUME_BANNER, lines[index + 1], re.I))):
            continue
        header = []
        for heading_line in lines[index:index + 4]:
            if PAGE.fullmatch(heading_line) or heading_line == UNREADABLE_PAGE:
                break
            header.append(heading_line)
        return header
    return []


def _field_pattern(label: str) -> re.Pattern[str]:
    return re.compile(rf"(?P<label>{label})(?:\s*(?P<separator>:| [-–—])\s*(?P<value>.*))?", re.I)


def _labeled_values(
    lines: list[str], label: str, weak_labels: tuple[str, ...] = (),
) -> tuple[list[str], list[str]]:
    pattern = _field_pattern(label)
    fields, weak_fields = [], []
    for index, line in enumerate(lines):
        if not (match := pattern.fullmatch(line)):
            continue
        value = match["value"] or (lines[index + 1] if index + 1 < len(lines) else "")
        if not value or PAGE.fullmatch(value) or value == UNREADABLE_PAGE:
            continue
        if not match["separator"] and match["label"].casefold() in weak_labels:
            weak_fields.append(value)
        else:
            fields.append(value)
    return fields, weak_fields


def _identity_key(value: str) -> str:
    return value.casefold().translate(IDENTITY_PUNCTUATION).rstrip(".")


def _labeled_value(
    fields: list[str], validate: Callable[[str], str | None], fallback: list[str] | None = None,
) -> str | None:
    for candidates in (fields, fallback or []):
        values = {}
        for value in candidates:
            if MISSING_IDENTITY.fullmatch(value.strip("[]() ")):
                return None
            if parsed := validate(value):
                values.setdefault(_identity_key(parsed), parsed)
        if values:
            return next(iter(values.values())) if len(values) == 1 else None
    return None


def _is_location(value: str, *, unpunctuated: bool = False) -> bool:
    place, _, region = value.rpartition(" ")
    return bool(LOCATION_LABEL.fullmatch(value) or LOCATION.search(value) or (
        unpunctuated and place and region in REGION_CODES and not ORGANIZATION.search(place)
    ) or (
        not ORGANIZATION.search(value) and re.fullmatch(r"[^,]+,\s*[^\W\d_][^\d,]{2,45}", value)
    ))


# Parenthesized pronoun sets and comma-separated postnominals occur across professions.
PRONOUN_SET = re.compile(r"\s*\((?:pronouns:\s*)?(?:[a-z]+(?:\s*/\s*[a-z]+){1,3})\)", re.I)
POSTNOMINAL = re.compile(r"[A-Z][A-Z.]{1,9}(?:[-‐‑–—][A-Z0-9]{1,6})*\.?")


def _credential_fields(fields: list[str]) -> bool:
    """Allow unfamiliar abbreviations in a list anchored by a recognized qualification."""
    recognized = False
    for field in fields:
        abbreviation = re.sub(r"\s+(?:candidate|student)$", "", field, flags=re.I)
        if " " in abbreviation and all(POSTNOMINAL.fullmatch(word) or CREDENTIAL.fullmatch(", " + word)
                                       for word in abbreviation.split()):
            if not CREDENTIAL.fullmatch(", " + abbreviation.split()[0]):
                return False
            recognized = True
        elif CREDENTIAL.fullmatch(", " + abbreviation):
            recognized = True
        elif not POSTNOMINAL.fullmatch(abbreviation):
            return False
    return recognized


def _strip_credentials(value: str) -> str:
    value = PRONOUN_SET.sub("", value).strip()
    # Running dates and abbreviated signatures may share a credential line after PDF extraction.
    tail = re.search(r"\s+(?:(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
                     r"Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
                     r"\s+\d{4}|\((?:Dr\.\s+)?(?:[A-Z]\.\s+)+([^\W\d_]+)\))$", value, re.I)
    if tail and (not tail[1] or value.partition(",")[0].casefold().endswith(" " + tail[1].casefold())):
        prefix = value[:tail.start()]
        if _credential_fields([field.strip() for field in prefix.split(",")[1:]]):
            value = prefix
    fields = [part.strip() for part in value.split(",")]
    if len(fields) > 1:
        start = 2 if NAME_SUFFIX.fullmatch(" " + fields[1]) else 1
        if _credential_fields(fields[start:]):
            value = ", ".join(fields[:start])
    while match := CREDENTIAL.search(value):
        base = value[:match.start()]
        if not match[0].startswith(","):
            if len(base.split()) == 1 and any(character.isupper() or character.islower() for character in base):
                break
            if match[0].strip() == "Do":
                break
        value = base
    return value


def _name(value: str) -> str | None:
    if _credential_fields([part.strip() for part in value.split(",")]):
        return None
    value = _strip_credentials(value)
    value = re.sub(r"^Dr\.\s+", "", value, flags=re.I)
    suffix = NAME_SUFFIX.search(value)
    base = value[:suffix.start()] if suffix else value
    if (len(value) > 120 or not base or RESUME_SECTION.fullmatch(base) or ORGANIZATION.search(base)
            or OCCUPATION.fullmatch(base) or PROFESSION.fullmatch(base) or OTHER_PERSON.fullmatch(base) or base.casefold() == "about me" or base.casefold().endswith(" city")
            or re.fullmatch(RESUME_BANNER, base, re.I) or re.search(r"\baddress$", base, re.I)
            or LISTING_SECTION.fullmatch(base) or PROSE.search(base) or ROLE_PHRASE.search(base) or _is_location(base)
            or re.search(r"\b(?:and|candidate|name|resume|résumé)\b", base, re.I)):
        return None
    base = re.sub(r'(?<=\s)["“]([^"“”\s]+)["”](?=\s)', r'“\1”', base)
    for word in base.split():
        if word.startswith("“") and word.endswith("”") and word[1:-1].isalpha():
            continue
        if re.fullmatch(r"(?:[^\W\d_]\.){1,4}|St[e]?\.", word, re.I):
            continue
        parts = re.split(r"['’‘\-‐‑–—]", word.rstrip("'’"))
        if not all(part and part[0].isalpha() and all(
            character.isalpha() or unicodedata.category(character).startswith("M") for character in part
        ) for part in parts):
            return None
    if base.isupper():
        base = base.title()
    return f"{base} {suffix[1]}" if suffix else base


def _title(value: str) -> str | None:
    # A leadership title can end in a department name, e.g. "Director, Clinical Services".
    role, comma, department = value.partition(",")
    department_title = bool(comma and ROLE_LEVEL.search(role) and len(department.strip()) > 2
                            and not LOCATION.search(value))
    if (not re.fullmatch(r"[\w& /,'’().+‐‑–—-]{2,120}", value) or not any(c.isalpha() for c in value)
            or value.endswith(".") or PROSE.search(value) or DESCRIPTION.search(value)
            or LISTING_SECTION.fullmatch(value) or RESUME_SECTION.fullmatch(value)
            or MISSING_IDENTITY.fullmatch(value) or WORK_METADATA.fullmatch(value)):
        return None
    if not department_title and (_is_location(value) or (ORGANIZATION.search(value) and not ROLE_PHRASE.search(value))):
        return None
    return value


def _looks_like_name(value: str) -> bool:
    words = value.split()
    return (len(words) >= 2 and not ROLE_LEVEL.search(value)
            and all(not word[0].islower() or word.casefold() in NAME_PARTICLES for word in words))


# Some OCR renderers concatenate a subtitle to the preceding name.
PROFESSION = re.compile(
    r"\b(?:(?:senior|junior|lead|principal|staff|freelance|embedded|software|industrial|product|"
    r"lighting|sound|graphic|mechanical|electrical|audio|visual|digital|data|security|game|web|"
    r"mobile|application|front[ -]?end|back[ -]?end|full[ -]?stack|ux|ui|systems?|stage|production|"
    r"machine learning|android|python|research|cloud|platform|creative|autonomous|&)\s+){1,5}"
    r"(?:design(?:er)?|developer|engineer|analyst|scientist|manager|director|researcher)\b", re.I,
)
NON_NAME = re.compile(
    r"\b(?:skills?|portfolio|resume|education|contact|experience|projects?|developer|engineer|"
    r"design(?:er)?|management|professional|profile|summary|curriculum|vitae|employment|"
    r"references?|technical|objective|work|history|university|school|college|certifications?|"
    r"degree|linkedin|github|about|address|career|training|awards?|qualifications|selected|proficiency)\b", re.I,
)


def _name_fragment(line: str) -> str:
    """Separate contact details and OCR-joined subtitles from a potential name."""
    prefix = CONTACT.split(line.partition("|")[0][:256], maxsplit=1)[0].strip(" \t–—•")
    # A font change can join the surname and the first word of the subtitle.
    for boundary in re.finditer(r"(?<=[a-z])(?=[A-Z])", prefix):
        if PROFESSION.match(prefix[boundary.start():]):
            prefix = prefix[:boundary.start()] + " " + prefix[boundary.start():]
            break
    if role := OCCUPATION.search(prefix) or PROFESSION.search(prefix):
        before = prefix[:role.start()].strip(" ,–—-")
        if not before:
            return ""
        if _looks_like_name(before) and _name(before):
            return before
    return prefix


def _matches_email(name: str, lines: list[str]) -> bool:
    def letters(text: str) -> str:
        return "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if c.isalpha())

    words = name.split()
    first, last = letters(words[0]), letters(words[-1])
    return any(letters(match[0].split("@")[0]) in {first + last, last + first, first[:1] + last}
               for line in lines for match in CONTACT.finditer(line) if "@" in match[0])


def resume_header_identity(headers: list[str], lines: list[str]) -> list[str]:
    """Recover an omitted name/contact pair only when OCR starts directly at a section."""
    if len(headers) != 2 or not lines or not RESUME_SECTION.fullmatch(lines[0].rstrip(":")):
        return []
    name = _name(headers[0])
    if (name and _looks_like_name(name) and _matches_email(name, headers[1:])
            and not any(line in lines for line in headers)):
        return headers
    return []


def _resume_heading(top: list[str]) -> list[str]:
    if not top:
        return []
    # A short narrative résumé may introduce its subject with a qualification
    # instead of a heading. Never mine names from the rest of the narrative.
    if intro := QUALIFICATION_INTRO.match(top[0]):
        subject = intro[1]
        if (_looks_like_name(subject) and _name(subject)
                and not re.match(r"(?:supervisor|manager|recruiter|reference|instructor|dr\.?) ", subject, re.I)):
            return [subject]
    body = next((i for i, line in enumerate(top) if RESUME_SECTION.fullmatch(line.rstrip(":"))), len(top))
    # A leading contact or profession is not a candidate. Keep contact evidence
    # for the following line without looking into the employment history.
    start = 0
    while start < body and (CONTACT.fullmatch(top[start]) or OCCUPATION.fullmatch(top[start])):
        start += 1
    headers = []
    for line in top[start:body]:
        parts = [part.strip() for part in line.split("|")]
        # A reversed title/name layout needs independent support for the name.
        if (len(parts) > 1 and OCCUPATION.fullmatch(parts[0]) and _name(parts[1])
                and _looks_like_name(parts[1]) and _matches_email(parts[1], top[:body])):
            parts.pop(0)
        headers.append([_name_fragment(parts[0]), *parts[1:]])
    if not headers:
        return []
    # Reassemble two isolated words only when corroborated by the email.
    if len(headers) >= 2 and all(len(h[0].split()) == 1 and _name(h[0]) for h in headers[:2]):
        joined = headers[0][0] + " " + headers[1][0]
        if _name(joined) and _looks_like_name(joined) and _matches_email(joined, top[:body]):
            return [joined]
    names = []
    for index, (heading, *metadata) in enumerate(headers):
        if name := _name(heading):
            if _strip_credentials(heading) != heading or (
                _looks_like_name(name) and (
                    (index + 1 < len(headers) and
                     _credential_fields([part.strip() for part in top[start + index + 1].split(",")]))
                    or any(_is_location(item, unpunctuated=True) for item in metadata)
                    or CONTACT.search(top[start + index]) or _matches_email(name, top[:body])
                )
            ):
                names.append(heading)
    # Email and location support identification but cannot break a tie between people.
    if names:
        for heading, *_ in headers[:2]:
            if heading not in names and (name := _name(heading)) and _looks_like_name(name):
                names.append(heading)
        return names

    heading = headers[0][0]
    name = _name(heading)
    if not name or not _looks_like_name(name):
        return []
    # OCR may omit the contact line. Require a complete employment entry below the lone heading.
    if (body == 1 and len(headers[0]) == 1 and len(top) >= 4
            and EMPLOYMENT_SECTION.fullmatch(top[1].rstrip(":"))
            and ORGANIZATION.search(top[2]) and EMPLOYMENT_DATES.search(top[3])):
        return [heading]
    nearby = top[start + 1:body]
    if nearby:
        # Some résumés open directly with a role and its date range.
        if len(headers[0]) == 1 and (dated := DATED_ROLE.match(nearby[0])) and _title(dated[1].strip()):
            return [heading]
        subtitle = headers[1][0]
        if (other_name := _name(subtitle)) and _looks_like_name(other_name):
            return []
        if any(CONTACT.search(line) or _is_location(line, unpunctuated=True) for line in nearby):
            return [heading]
        # A distinct professional subtitle followed by a résumé section supports the first line.
        if OCCUPATION.fullmatch(nearby[0]) or (body < len(top) and _title(subtitle)):
            return [heading]
    if start and any(CONTACT.fullmatch(line) for line in top[:start]):
        return [heading]
    return []


def _facility(value: str, excluded: set[str]) -> str | None:
    if (not re.fullmatch(r"[\w& .,'’()‐‑–—-]{2,120}", value) or not any(c.isalpha() for c in value)
            or _identity_key(value) in excluded or PROSE.search(value) or DESCRIPTION.search(value)
            or _is_location(value, unpunctuated=True)
            or WORK_METADATA.fullmatch(value) or LISTING_SECTION.fullmatch(value)
            or re.match(r"(?:(?:an?|the|our) )?(?:(?:unnamed|undisclosed|confidential) |client\b)", value, re.I)
            or re.fullmatch(r"(?:counseling )?(?:center|centre)|(?:healthcare )?(?:facility|organization)|"
                            r"(?:specialty |retail |outpatient |inpatient )?pharmacy|"
                            r"clinic|hospital|employer|staffing agency|alliance|cooperative", value, re.I)):
        return None
    return value


def listing_header_organization(line: str) -> str | None:
    """Recognize a named organization in a listing masthead with an optional requisition ID."""
    company = re.sub(rf"^{REQUISITION_CODE}\s*[/|:–—]\s*|\s+(?:[|/]\s*)?{REQUISITION_CODE}$",
                     "", line.strip(), flags=re.I)
    if (" " in company and ORGANIZATION.search(company) and not _title(company)
            and not DEPARTMENT.fullmatch(company)):
        return _facility(company, set())
    return None


def _named_service(value: str) -> bool:
    """Require a distinctive name before a service in listing metadata."""
    suffix = FACILITY_SERVICE.search(value)
    if not suffix:
        return False
    prefix = value[:suffix.start()]
    if prefix.casefold() in {"clinical", "patient", "technical", "customer", "administrative",
                             "specialty", "retail", "outpatient", "inpatient", "physical", "occupational"}:
        return False
    return any(word[0].isupper() for word in prefix.split())


def _listing_heading(top: list[str]) -> tuple[list[str], list[str]]:
    if not top:
        return [], []
    first, *following = top
    companies = []
    while company := listing_header_organization(first):
        companies.append(company)
        if not following:
            return [], companies
        first, *following = following
    location_banner = re.match(r"^job (?:listing|posting)\s*[/|:]", first, re.I)
    if location_banner and following:
        first, *following = following
    if field := _field_pattern(TITLE_LABEL).fullmatch(first):
        if field["value"]:
            first = field["value"]
        elif following:
            first, *following = following
        else:
            return [], companies
    if _field_pattern(FACILITY_LABEL).fullmatch(first) or AGENCY_LABEL.match(first):
        return [], companies
    heading, *metadata = (part.strip() for part in first.split("|"))
    # PDF text may wrap the department onto a second line. Avoid joining section headings.
    if (following and not metadata and ROLE_LEVEL.search(heading.partition(",")[0])
            and (heading.endswith(",") or (location_banner and "," in heading))
            and re.fullmatch(r"[\w& -]+", following[0]) and not re.match(r"(?:role|job|position)\b", following[0], re.I)
            and _title(following[0])):
        heading += " " + following.pop(0)
    if not (title := _title(heading)):
        return [], companies
    if following and not metadata:
        metadata = [part.strip() for part in following[0].split("|")]
    organizations = [
        part for part in metadata
        if (ORGANIZATION.search(part) or _named_service(part))
        and not DEPARTMENT.fullmatch(part)
    ]
    if not organizations and any(DEPARTMENT.fullmatch(part) for part in metadata[1:]):
        organizations = metadata[:1]
    return [title], companies + organizations


def layout_name(lines: list[str], *, prominent: bool) -> str | None:
    """Interpret a title block with the original line breaks preserved."""
    if not lines:
        return None
    first = re.sub(r"\s+[-–—]\s+(?:\w+ )?r[eé]sum[eé]$", "", lines[0], flags=re.I)
    first = _name_fragment(first)
    if len(lines) > 1 and len(first.split()) <= 2 and len(lines[1].split()) == 1:
        if first.isupper() and lines[1].isupper() and not NON_NAME.search(lines[1]):
            first += " " + lines[1]
    if not prominent and not any(PROFESSION.search(line) for line in lines[:2]):
        return None
    if re.fullmatch(r"[^,]+(?:, *[A-Z]{2,8}){2,}", first):
        first = first.partition(",")[0]
    name = _name(first)
    if not name or NON_NAME.search(name) or not 2 <= len(name.split()) <= 5:
        return None
    if name.islower():
        name = name.title()
    return name if _looks_like_name(name) else None


def native_resume_header(text: str) -> str | None:
    """Recover identity using only the first-page heading."""
    top = _first_heading(_identity_lines(text), RESUME_BANNER)
    candidates = _resume_heading(top)
    if candidates:
        return _labeled_value(candidates, _name)
    return layout_name(top, prominent=False)


def interview_identity(documents: CallContext) -> dict[str, str | None]:
    """Read pre-call identity from the résumé and the advertised listing."""
    resume = _identity_lines(documents.resume)
    listing = _identity_lines(documents.job_listing)
    for i, line in enumerate(resume):
        if not OTHER_PERSON.fullmatch(line):
            continue
        # A job title between the name and contact details is not a reference section.
        if (i and i + 1 < len(resume) and line.casefold() in {"recruiter", "manager", "supervisor"}
                and (CONTACT.search(resume[i + 1]) or _is_location(resume[i + 1]))):
            continue
        resume = resume[:i]
        break
    names, _ = _labeled_values(resume, NAME_LABEL)
    names = [_name_fragment(value) for value in names]
    titles, weak_titles = _labeled_values(listing, TITLE_LABEL, ("position", "role"))
    facilities, _ = _labeled_values(listing, FACILITY_LABEL)
    heading_names = _resume_heading(_first_heading(resume, RESUME_BANNER))
    heading_titles, heading_facilities = _listing_heading(_first_heading(listing, LISTING_BANNER))
    agencies, _ = _labeled_values(listing, AGENCY_FIELD)
    excluded = {_identity_key(agency) for agency in agencies}
    for line in listing:
        for pattern in (AGENCY_LABEL, AGENCY_PROSE, LOCATION_LABEL):
            if match := pattern.match(line):
                excluded.add(_identity_key(match[1].strip(" .")))
    return {
        "candidate_name": _labeled_value(names + heading_names, _name),
        "job_title": _labeled_value(titles + heading_titles, _title, weak_titles),
        "facility_name": _labeled_value(facilities + heading_facilities, lambda value: _facility(value, excluded)),
    }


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
