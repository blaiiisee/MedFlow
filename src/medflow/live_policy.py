"""Prepare grounded replies for published terms and explicit résumé discrepancies."""

import re
from dataclasses import dataclass
from decimal import Decimal

from medflow.preparedness import live_material_terms


EMPLOYMENT_PERIOD = re.compile(
    r"\bat (?P<employer>[\w][\w &'’,-]{0,79}?)\s+(?:from\s+)?"
    r"(?P<first>(?:19|20)\d{2})\s*(?:[-–—]|\b(?:to|through|until)\b)\s*(?P<last>(?:19|20)\d{2})\b",
    re.I,
)
YEAR_WORDS = ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")
EMPLOYMENT_YEARS = re.compile(rf"\bfor\s+(\d{{1,2}}|{'|'.join(YEAR_WORDS)})\s+years\b", re.I)
QUALIFIED_EMPLOYMENT = re.compile(r"\b(?:not|never|if|whether|might|maybe|think|believe|said|told)\b|n['’]t\b", re.I)
AMOUNT = (
    r"(?:[1-9]\d{0,2}(?:,\d{3})+|[1-9]\d*)(?:\.\d+)?"
    r"(?:\s*[kmb]|\s+(?:thousand|million|billion))?(?!\w|[.,]\d|\s+(?:thousand|million|billion)\b)"
)
CURRENCY = r"(?:US\$|USD|PHP|\$)"
BASE_RANGE = re.compile(
    rf"\b(?:base(?: pay| salary)?)(?: range)?\s+(?:is|runs from|of|from)\s+"
    rf"(?P<first_currency>{CURRENCY})\s*(?P<low>{AMOUNT})\s*(?:to|[-–—])\s*"
    rf"(?P<second_currency>{CURRENCY})?\s*(?P<high>{AMOUNT})", re.I,
)
CADENCE = re.compile(r"\b(?:per month|monthly|per year|annually|annual|hourly|(?:an|per) hour)\b", re.I)
COMMISSION = re.compile(r"\bno (?:placement |collecting )?commission\b", re.I)
INCENTIVE = re.compile(
    r"\b(?P<target>\d+\s*%)\s+target\b.{0,28}\b(?P<maximum>\d+\s*%)\s+(?:maximum|max)\b", re.I,
)
OFFICE_DAYS = re.compile(r"\bfirst (?P<count>\d+) (?P<unit>(?:scheduled|calendar|business) (?:days|workdays|shifts))\b", re.I)
REMOTE_DAYS = re.compile(
    r"\b(?:up to )?(?:one|two|three|four|\d+) remote(?: administrative)? days? per week\b", re.I,
)
WEEKDAY = r"(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)"
REMOTE_SCHEDULE = re.compile(rf"\bnormally (?P<weekdays>{WEEKDAY}(?: (?:and|or) {WEEKDAY})?)\b", re.I)
REMOTE_APPROVER = re.compile(
    r"\b(?:the )?(?P<owner>[A-Z][A-Za-z'-]*(?: (?:of|for|and|[A-Z][A-Za-z'-]*)){0,6}) may approve\b|"
    r"\bwritten approval from (?:the )?(?P<approver>[A-Z][A-Za-z'-]*(?: (?:of|for|and|[A-Z][A-Za-z'-]*)){0,6})(?=\.|$)",
)
CAP = re.compile(rf"\b(?:cap(?:ped at| is)?|up to|maximum)\s+(?P<currency>{CURRENCY})\s*(?P<value>{AMOUNT})", re.I)
DISTANCE = re.compile(r"\bat least (?P<miles>[1-9]\d*) road miles\b", re.I)
MOVE = re.compile(r"\bmoves? closer\b", re.I)
WRITTEN = re.compile(r"\bwritten approval\b|\bin writing\b", re.I)
RECEIPTS = re.compile(
    r"\breceipts?\b.{0,85}\bwithin (?P<days>\d+) (?P<unit>calendar|business) days\b"
    r".{0,25}\b(?:employment start|(?:your )?starting employment|(?:the )?start of employment)\b", re.I,
)
PAY_REVIEW = re.compile(
    r"\b(?:Only the|The) (?P<owner>[A-Z][A-Za-z'-]*(?: (?:of|for|and|[A-Z][A-Za-z'-]*)){0,6}) "
    r"(?:can review|reviews?)\b",
)
INTERVIEW_DURATION = re.compile(r"\b(?P<minutes>\d+)(?:-| )minutes?\b", re.I)
INTERVIEW_PLATFORM = re.compile(r"\b(?:Google Meet|Microsoft Teams|Zoom)\b", re.I)
INTERVIEW_OWNER = re.compile(
    r"\b(?:The )?(?P<owner>[A-Z][A-Za-z'-]*(?: (?:of|for|and|[A-Z][A-Za-z'-]*)){0,7}) leads\b|"
    r"\bwith (?:the )?(?P<interviewer>[A-Z][A-Za-z'-]*(?: (?:of|for|and|[A-Z][A-Za-z'-]*)){0,7})\b",
)
STATUS_DEADLINE = re.compile(r"\bwithin (?P<number>\d+|one|two|three|four|five) business days of (?:the )?(?:recruiter )?screen\b", re.I)
ROLE_HEADCOUNT = re.compile(r"\b(?P<scope>\d+ budgeted (?:employees|FTEs?|full-time equivalents))\b", re.I)
DIRECT_REPORTS = re.compile(
    r"\b(?P<roles>(?:one|two|three|four|five|six|seven|eight|nine|ten|\d+) [A-Za-z -]+? and "
    r"(?:one|two|three|four|five|six|seven|eight|nine|ten|\d+) [A-Za-z -]+?) "
    r"report(?:ing)? directly\b", re.I,
)
INDIRECT_REPORTS = re.compile(r"\bleads oversee (?P<roles>\d+ [A-Za-z -]+?)(?:\.| and )", re.I)
OWN_PAY_TARGET = re.compile(
    r"\bmy (?:current |latest |new |corrected |revised |final )?(?:annual |monthly |hourly |gross )?(?:base(?: pay)? |salary |pay |rate )?target (?:is|will be)\b"
    r"|\bplease (?:record|note|use)\b.{0,70}\bas my\b.{0,40}\b(?:base|salary|pay|target)\b"
    r"|\b(?:correct|revise|change) my (?:annual |monthly |gross )?(?:base |salary |pay )?target to\b", re.I,
)
STATED_AMOUNT = re.compile(rf"(?:(?P<currency>{CURRENCY})\s*(?P<amount>{AMOUNT})|(?P<amount_spoken>{AMOUNT})\s+(?P<spoken>dollars|pesos)\b)", re.I)
PAY_DISCLOSURE_CUES = {"unfinished", "request", "unspecified"}
PAY_AMOUNT_JOINER = re.compile(r"\s*(?:,\s*)?(?:(?:and|or)\s+)?", re.I)
PAY_RANGE_LANGUAGE = re.compile(r"\b(?:between|range)\b", re.I)
SEPARATE_PAY_COMPONENT = re.compile(
    r"\s*(?:(?:as|for|in)\s+)?(?:(?:an?|the)\s+)?(?:sign[- ]on\s+)?"
    r"(?:bonus|incentives?|commission|allowances?|stipend|more|less)\b", re.I,
)
AUTHORIZE_CONTACT = re.compile(r"\b(?:separate written (?:authorization|permission|consent)|separate signed authorization)\b", re.I)
PAY_UPDATE = re.compile(
    r"\b(?:my|I(?:'m|’m| am)?)\b.{0,40}\b(?:base|salary|pay|target|targeting|correct|revis\w+)\b", re.I,
)
PROVISIONAL_PAY_LANGUAGE = re.compile(
    r"\b(?:not|never|if|unless|depending|subject to|around|roughly|about|between|range|at least|at most|maximum|minimum)\b", re.I,
)
EXPLICIT_PAY_CONFIRMATION = re.compile(r"^(?:yes[,. ]+)?(?:I confirm|I am confirming|to confirm)\b", re.I)
ALTERNATIVE_AMOUNT = re.compile(
    r"\b(?:consider|accept|take|settle for|agree to|go (?:down )?to)\s+\$?(\d{3,5})"
    r"(?=\s*(?:[.!?]?$|(?:if|provided|assuming|an hour|per hour|hourly)\b))", re.I,
)


def _unique(values):
    distinct = set(values)
    return next(iter(distinct)) if len(distinct) == 1 else None


def _compact_amount(value: str) -> str:
    scaled = re.fullmatch(r"(\d[\d,.]*)\s*(k|thousand|m|million|b|billion)", value, re.I)
    if scaled:
        unit = scaled[2].lower()
        return scaled[1] + ("k" if unit == "thousand" else unit[0])
    digits = value.replace(",", "")
    if digits.isdigit() and int(digits) % 1000 == 0:
        return f"{int(digits) // 1000}k"
    return value


def _money(currency: str, value: str) -> str:
    compact = _compact_amount(value)
    return f"${compact}" if currency in {"$", "US$"} else f"{currency.upper()} {compact}"


def stated_base_target(candidate: str, cue: str) -> str | None:
    """Keep a literal, unambiguous disclosure available for a later readback."""
    if (cue not in PAY_DISCLOSURE_CUES or not OWN_PAY_TARGET.search(candidate)
            or PROVISIONAL_PAY_LANGUAGE.search(candidate)):
        return None
    amounts = list(STATED_AMOUNT.finditer(candidate))
    periods = {_period(match[0]) for match in CADENCE.finditer(candidate)}
    if len(amounts) != 1 or len(periods) != 1:
        return None
    amount = amounts[0]
    basis = set(re.findall(r"\b(?:gross|net)\b", candidate.casefold()))
    if len(basis) > 1:
        return None
    pay_basis = f" {next(iter(basis))}" if basis else ""
    observed = _money(amount["currency"], amount["amount"]) if amount["currency"] else f"{amount['amount_spoken']} {amount['spoken']}"
    return f"{observed}{pay_basis} {next(iter(periods))}"


def _has_ambiguous_base_figures(candidate: str, cue: str) -> bool:
    if cue not in PAY_DISCLOSURE_CUES or not OWN_PAY_TARGET.search(candidate) or PAY_RANGE_LANGUAGE.search(candidate):
        return False
    amounts = list(STATED_AMOUNT.finditer(candidate))
    return any(
        PAY_AMOUNT_JOINER.fullmatch(candidate[first.end():second.start()])
        and not SEPARATE_PAY_COMPONENT.match(candidate, second.end())
        for first, second in zip(amounts, amounts[1:])
    )


def _pay_amount(amount: re.Match[str]) -> tuple[str, Decimal]:
    currency = (amount["currency"] or amount["spoken"]).casefold()
    observed = _compact_amount(amount["amount"] or amount["amount_spoken"]).replace(",", "")
    magnitude = {"k": 1_000, "m": 1_000_000, "b": 1_000_000_000}.get(observed[-1], 1)
    value = Decimal(observed[:-1] if magnitude != 1 else observed) * magnitude
    return currency, value


def _period(unit: str) -> str:
    if "hour" in unit.lower():
        return "per hour"
    return "monthly" if "month" in unit.lower() else "annually"


def _pay_period(text: str) -> str | None:
    unit = CADENCE.search(text)
    if unit:
        return _period(unit[0])
    return None


def _requires_pay_confirmation(anchor: str | None, approved_base: str | None, replacement: str, candidate: str) -> bool:
    if EXPLICIT_PAY_CONFIRMATION.match(candidate):
        return False
    replacement_amount = STATED_AMOUNT.search(replacement)
    assert replacement_amount is not None
    currency, value = _pay_amount(replacement_amount)
    period = _pay_period(replacement)
    for reference, required_amounts in ((anchor, 1), (approved_base, 2)):
        if not reference or _pay_period(reference) != period:
            continue
        if (" net" in replacement and " gross" in reference) or (" gross" in replacement and " net" in reference):
            continue
        amounts = [_pay_amount(match) for match in STATED_AMOUNT.finditer(reference)]
        if len(amounts) == required_amounts and all(unit == currency for unit, _ in amounts):
            values = [amount for _, amount in amounts]
            return 4 * value <= min(values) or value >= 4 * max(values)
    return False


@dataclass(frozen=True)
class PayHistory:
    target: str | None = None
    last_reliable: str | None = None

    def ambiguous_alternative(self, text: str, cue: str) -> bool:
        """A missing decimal in a fallback offer must never silently change the target."""
        if cue != "unspecified" or not self.target or _pay_period(self.target) != "per hour":
            return False
        amount = STATED_AMOUNT.search(self.target)
        offer = ALTERNATIVE_AMOUNT.search(text)
        if not amount or not offer or SEPARATE_PAY_COMPONENT.search(text):
            return False
        _, rate = _pay_amount(amount)
        return 50 * rate <= int(offer[1]) <= 150 * rate

    def observe(
        self, transcript: str, candidate: str, cue: str, *, uncertain: bool, approved_base: str | None = None,
    ) -> tuple["PayHistory", bool]:
        """Keep a comparison anchor even when an unfinished revision clears the displayable value."""
        if uncertain or _has_ambiguous_base_figures(candidate, cue):
            return self, True
        if transcript.count("] Candidate:") > 1:
            return PayHistory(last_reliable=self.last_reliable), False
        if replacement := stated_base_target(candidate, cue):
            if _requires_pay_confirmation(self.last_reliable, approved_base, replacement, candidate):
                return self, True
            return PayHistory(replacement, replacement), False
        if cue in PAY_DISCLOSURE_CUES and PAY_UPDATE.search(candidate):
            return PayHistory(last_reliable=self.last_reliable), False
        return self, False


@dataclass(frozen=True)
class PreparedPolicies:
    """Condensed published facts and decisions supported by one unambiguous source."""

    base: str | None = None
    commission: str | None = None
    incentive: str | None = None
    relocation: str | None = None
    receipts: str | None = None
    initial_onsite: str | None = None
    remote: str | None = None
    interview: str | None = None
    pay_review: str | None = None
    update: str | None = None
    headcount: str | None = None
    direct_reports: str | None = None
    indirect_reports: str | None = None
    contact_condition: str | None = None
    recruitment_flow_missing: bool = False
    flow_reminder: str = ""
    resume_periods: tuple[tuple[str, int, int], ...] = ()

    def employment_date_followup(self, candidate: str) -> str | None:
        """Ask about an explicit period or duration mismatch for one unambiguous employer."""
        if not candidate.casefold().startswith(("i ", "my ")) or QUALIFIED_EMPLOYMENT.search(candidate):
            return None
        claims = list(EMPLOYMENT_PERIOD.finditer(candidate))
        durations = list(EMPLOYMENT_YEARS.finditer(candidate))
        if len(claims) > 1 or (not claims and len(durations) != 1):
            return None
        if claims:
            employer = claims[0]["employer"].casefold()
            match = _unique(period for period in self.resume_periods
                            if period[0].casefold() == employer or period[0].casefold().startswith(employer + " "))
        else:
            match = _unique(period for period in self.resume_periods
                            if re.search(rf"\b{re.escape(period[0])}\b", candidate, re.I))
        if not match:
            return None
        name, first, last = match
        if claims:
            stated_first, stated_last = int(claims[0]["first"]), int(claims[0]["last"])
            if stated_first > stated_last or first <= stated_first <= stated_last <= last:
                return None
            return f"Could you confirm your dates at {name}?"
        spoken = durations[0][1].casefold()
        years = int(spoken) if spoken.isdecimal() else YEAR_WORDS.index(spoken) + 1
        if years > last - first + 1:
            return f"Could you confirm how long you worked at {name}?"
        return None

    def answer(self, question: str) -> str | None:
        """Only shortcut recognized questions whose requested conditions are all covered."""
        q = question.casefold().replace("’", "'")
        pay = re.search(r"\b(?:base (?:range|pay|salary)|approved (?:gross |annual |monthly )*base)\b", q)
        incentive = "incentive" in q and any(word in q for word in ("target", "maximum", "max"))
        relocation = re.search(r"\brelocat\w*\b", q)
        remote = "remote" in q
        interview = "next interview" in q or "stage two" in q or "stage 2" in q
        if sum(map(bool, (pay or incentive, relocation, remote, interview))) > 1:
            return None
        if "exception" in q and re.search(r"\b(?:base|salary|pay|band)\b", q):
            return self.pay_review if re.search(r"\b(?:who|check|ask|review)\b", q) else None
        if pay and self.base and not re.search(r"\b(?:my|exception)\b", q):
            if ("commission" in q and not self.commission) or (incentive and not self.incentive):
                return None
            details = [self.base]
            if incentive and self.incentive:
                details.append(self.incentive)
            if "commission" in q and self.commission:
                details.append(self.commission)
            return ", ".join(details) + "."
        if incentive and not re.search(r"\b(?:qualif\w*|when|eligib\w*)\b", q):
            return self.incentive + "." if self.incentive else None
        if relocation and re.search(r"\b(?:receipts|receipt|submit)\b", q):
            return self.receipts if not re.search(r"\b(?:mail|where|upload|format)\b", q) else None
        if relocation and re.search(r"\b(?:how far|cap|maximum|conditions|qualif\w*|eligible)\b", q):
            return self.relocation if not re.search(r"\b(?:exceptions?|reconsider|waive)\b", q) else None
        if remote and any(term in q for term in ("normally", "which day", "usual", "written approval")):
            return self.remote if not re.search(r"\b(?:(?:could|can) I|exception)\b", q) else None
        if "onsite" in q and not remote and re.search(r"\b(?:initial|fully|first|orientation|beginning)\b", q):
            return self.initial_onsite if "how long" in q or "how many" in q else None
        if interview and re.search(r"\b(?:who|how long|which platform|what platform)\b", q):
            return self.interview if "and" in q and "platform" in q else None
        if "status update" in q and "when" in q:
            return self.update
        if "current employer" in q and "contact" in q and not re.search(r"\b(?:references?|who)\b", q):
            if self.contact_condition:
                return f"I’ll wait for {self.contact_condition} before contacting your current employer."
        if re.search(r"\b(?:direct reports|reports directly|report directly|budgeted headcount)\b", q):
            scope = [term for pattern, term in ((r"\b(?:headcount|FTE|budgeted)\b", self.headcount),
                     (r"\bdirect", self.direct_reports), (r"\b(?:oversee|indirect)\b", self.indirect_reports))
                     if re.search(pattern, q, re.I)]
            if scope and all(scope):
                joined = " and ".join(term for term in scope if term)
                return joined[0].upper() + joined[1:] + "."
        return None


def _flow_reminder(references: dict[str, str]) -> str:
    """Keep short checklists near the new turn without truncating a policy mid-condition."""
    flow = references.get("recruitment_flow", "").strip()
    if not flow or len(flow) > 360:
        return ""
    listing = references.get("job_listing", "").strip()
    reminder = f"Playbook (reference): {flow}"
    if listing and len(flow) + len(listing) <= 480:
        reminder += f"\nTerms (reference): {listing}"
    return reminder


def prepare_policies(references: dict[str, str]) -> PreparedPolicies:
    blocks = [(header, body) for section in live_material_terms(references) for header, body in [section.split("\n", 1)]]
    listing = [(header.split(" | ", 1)[-1].casefold(), body) for header, body in blocks if header.startswith("Job Listing")]
    base, commissions, incentives, offices, remote, interviews = [], [], [], [], [], []
    for heading, body in listing:
        if heading.startswith(("base", "pay and")):
            for bands in BASE_RANGE.finditer(body):
                start = body.rfind(". ", 0, bands.start()) + 1
                end = body.find(". ", bands.end())
                clause = body[start:end] if end >= 0 else body[start:]
                unit = CADENCE.search(clause)
                if unit and (not bands["second_currency"] or bands["second_currency"] == bands["first_currency"]):
                    period = _period(unit[0])
                    if period == "annually":
                        period = "annual"
                    gross = " gross" if re.search(r"\bgross\b", clause, re.I) else ""
                    unit_prefix = "USD " if "USD" in clause and bands["first_currency"] == "$" else ""
                    base.append(f"{unit_prefix}{_money(bands['first_currency'], bands['low'])} to "
                                f"{_money(bands['first_currency'], bands['high'])}{gross} {period} base")
            if match := COMMISSION.search(body):
                commissions.append(match[0].lower())
            if match := INCENTIVE.search(body):
                incentives.append(f"{match['target']} annual incentive target and {match['maximum']} maximum")
        if heading.startswith(("onsite", "work location", "location and on-call")):
            if match := OFFICE_DAYS.search(body):
                offices.append(f"The first {match['count']} {match['unit']} are onsite.")
            if (days := REMOTE_DAYS.search(body)) and (schedule := REMOTE_SCHEDULE.search(body)) and WRITTEN.search(body):
                if owner := REMOTE_APPROVER.search(body):
                    remote.append(f"{days[0].capitalize()}, normally {schedule['weekdays']}, with written {owner['owner'] or owner['approver']} approval.")
        if heading.startswith("stage 2") and (duration := INTERVIEW_DURATION.search(body)) and (platform := INTERVIEW_PLATFORM.search(body)):
            if owner := INTERVIEW_OWNER.search(body):
                interviews.append(f"You’ll meet the {owner['owner'] or owner['interviewer']} for {duration['minutes']} minutes on {platform[0]}.")

    caps, distances, receipts, pay_review, updates, relocate, contact = [], [], [], [], [], [], []
    for header, body in blocks:
        if "relocation" in header.casefold():
            if cap := CAP.search(body):
                caps.append(_money(cap['currency'], cap['value']))
                if (distance := DISTANCE.search(body)) and MOVE.search(body) and WRITTEN.search(body):
                    distances.append(distance['miles'])
                    relocate.append(
                        f"Up to {_money(cap['currency'], cap['value'])} with written approval, a move closer, and a home at least {distance['miles']} road miles away."
                    )
            if match := RECEIPTS.search(body):
                receipts.append(f"Submit receipts within {match['days']} {match['unit']} days of employment start.")
        if "above-band" in header.casefold() and (match := PAY_REVIEW.search(body)):
            pay_review.append(f"I’ll check with {match['owner']} about the base exception.")
        if "stage updates" in header.casefold() and (match := STATUS_DEADLINE.search(body)):
            updates.append(f"I’ll send an update within {match['number']} business days of the screen.")
        if "reference consent" in header.casefold() and (match := AUTHORIZE_CONTACT.search(body)):
            if re.search(r"\bcurrent employer\b", body, re.I):
                contact.append(match[0].lower())

    scope, directs, indirect = [], [], []
    for heading, body in listing:
        if heading.startswith(("operating scope", "portfolio and", "reporting and scope")):
            if match := ROLE_HEADCOUNT.search(body):
                scope.append(match['scope'])
            if match := DIRECT_REPORTS.search(body):
                directs.append(f"{match['roles'].lower()} report directly")
            if match := INDIRECT_REPORTS.search(body):
                indirect.append(f"leads oversee {match['roles']}")
    return PreparedPolicies(
        base=_unique(base), commission=_unique(commissions), incentive=_unique(incentives),
        relocation=_unique(relocate) if _unique(caps) and _unique(distances) else None,
        receipts=_unique(receipts), initial_onsite=_unique(offices), remote=_unique(remote),
        interview=_unique(interviews), pay_review=_unique(pay_review), update=_unique(updates),
        headcount=_unique(scope), direct_reports=_unique(directs), indirect_reports=_unique(indirect),
        contact_condition=_unique(contact),
        recruitment_flow_missing=not references.get("recruitment_flow", "").strip(),
        flow_reminder=_flow_reminder(references),
        resume_periods=tuple(
            (match["employer"], int(match["first"]), int(match["last"]))
            for match in EMPLOYMENT_PERIOD.finditer(references.get("resume", ""))
            if int(match["first"]) <= int(match["last"])
        ),
    )
