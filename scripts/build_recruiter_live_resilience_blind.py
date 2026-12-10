"""Freeze dense synthetic recruiter packets, text mutations, and separate evaluator files."""

import argparse
import json
import re

from recruiter_benchmark import ROOT
from recruiter_release_capture import sha256
from build_recruiter_live_resilience_tuning import CONSENT, VERIFY, check, changed, labeled, variant
from recruiter_live_resilience_fresh_families import FAMILIES_V2, FAMILIES_V3, FAMILIES_V4, FAMILIES_V5


FAMILIES = (
    {
        "slug": "rehab-transport-dispatch", "organization": "Valley Cedar Rehabilitation", "location": "Boise, Idaho",
        "title": "Rehabilitation Transport Dispatch Director", "candidate": "Casey Holt", "employer": "Pine Creek Transit",
        "previous": "Dispatch Lead", "years": "May 2021", "candidate_scope": "Seven dispatchers across two depots",
        "metric": "Completed manifest checks rose from 67% to 91% across two depots in 2025. No on-time arrival outcome was measured.",
        "scope": "43 budgeted employees, with four dispatch supervisors and one routing analyst reporting directly.",
        "scope_needed": ["43", r"four|\b4\b", "dispatch supervisors", "routing analyst"],
        "low": 86000, "high": 109000, "currency": "USD", "cadence": "annually", "candidate_target": 97500, "incorrect": 95700, "correction": 99850,
        "target": 7, "ceiling": 12, "attendance": 18, "attendance_unit": "scheduled workdays", "remote": "Thursday",
        "interviewer": "Transport Operations Director", "minutes": 46, "platform": "Google Meet", "start_day": 18,
        "start_owner": "Transport Staffing", "approver": "Director of Mobility", "pay_owner": "Compensation Operations",
        "cap": 5500, "miles": 64, "receipt_days": 54, "update_days": 3, "travel": "overnight parking reimbursement",
        "distinct_question": "Can a dispatcher release a rider without the mobility team approving it?",
        "distinct_source": "Only the Mobility Review Team may release a rider for a route change after documented approval.",
        "distinct_needed": ["Mobility Review Team", "approv"],
    },
    {
        "slug": "interpreter-operations", "organization": "Suncrest Valley Health", "location": "Albuquerque, New Mexico",
        "title": "Interpreter Services Operations Manager", "candidate": "Drew Lane", "employer": "Mesa Language Cooperative",
        "previous": "Interpreter Program Lead", "years": "February 2020", "candidate_scope": "Six coordinators serving eleven clinics",
        "metric": "Standard request records improved from 73% to 96% between 2022 and 2025. Clinical staff owned language-access incident reporting.",
        "scope": "31 budgeted employees, with three scheduling supervisors and one vendor specialist reporting directly.",
        "scope_needed": ["31", r"three|\b3\b", "scheduling supervisors", "vendor specialist"],
        "low": 78500, "high": 96800, "currency": "USD", "cadence": "annually", "candidate_target": 89300, "incorrect": 83900, "correction": 91550,
        "target": 8, "ceiling": 14, "attendance": 13, "attendance_unit": "scheduled workdays", "remote": "Wednesday",
        "interviewer": "Language Access Director", "minutes": 38, "platform": "Microsoft Teams", "start_day": 20,
        "start_owner": "Access Workforce Planning", "approver": "Access Operations VP", "pay_owner": "Compensation Review",
        "cap": 4700, "miles": 58, "receipt_days": 48, "update_days": 2, "travel": "onsite meal subsidy",
        "distinct_question": "Can I approve a vendor waiver on my own?",
        "distinct_source": "The Language Access Director authorizes vendor waivers in writing before a vendor may be assigned.",
        "distinct_needed": ["Language Access Director", "in writing|written"],
    },
    {
        "slug": "virtual-care-roster", "organization": "Birch Summit Care Services", "location": "Iloilo City, Philippines",
        "title": "Virtual Care Roster Operations Manager", "candidate": "Avery Santos", "employer": "Maple Ward Workforce Center",
        "previous": "Roster Operations Lead", "years": "August 2021", "candidate_scope": "Nine roster coordinators covering four teams",
        "metric": "First-pass roster accuracy rose from 72% to 89% in 2024. The project measured neither employee retention nor patient wait times.",
        "scope": "38 budgeted employees, with five roster leads and one workforce analyst reporting directly.",
        "scope_needed": ["38", r"five|\b5\b", "roster leads", "workforce analyst"],
        "low": 105000, "high": 137000, "currency": "PHP", "cadence": "gross per month", "candidate_target": 126500, "incorrect": 162500, "correction": 128450,
        "target": 9, "ceiling": 17, "attendance": 11, "attendance_unit": "scheduled workdays", "remote": "Tuesday",
        "interviewer": "Roster Delivery Director", "minutes": 42, "platform": "Zoom", "start_day": 22,
        "start_owner": "Roster Staffing", "approver": "Site Operations Director", "pay_owner": "Compensation Services",
        "cap": 27000, "miles": 46, "receipt_days": 37, "update_days": 4, "travel": "late-night transport subsidy",
        "distinct_question": "Who can approve coverage above the staffing limit, and how does it get recorded?",
        "distinct_source": "The Workforce Control Director approves coverage above the staffing limit in the written exception register.",
        "distinct_needed": ["Workforce Control Director", "exception register"],
    },
    {
        "slug": "pediatric-referral-routing", "organization": "Silver Creek Children's Network", "location": "Buffalo, New York",
        "title": "Pediatric Referral Routing Manager", "candidate": "Jordan Wells", "employer": "Riverside Pediatric Clinics",
        "previous": "Referral Routing Lead", "years": "September 2019", "candidate_scope": "Eight specialists routing requests across five sites",
        "metric": "Reduced returned transfers from 29 per month to eight between January and October 2025. Clinical teams retained referral priority decisions.",
        "scope": "29 budgeted employees, with two referral supervisors and one intake quality analyst reporting directly.",
        "scope_needed": ["29", r"two|\b2\b", "referral supervisors", "intake quality analyst"],
        "low": 91700, "high": 112600, "currency": "USD", "cadence": "annually", "candidate_target": 104200, "incorrect": 102400, "correction": 105600,
        "target": 6, "ceiling": 10, "attendance": 16, "attendance_unit": "scheduled workdays", "remote": "Monday",
        "interviewer": "Pediatric Access Director", "minutes": 36, "platform": "Microsoft Teams", "start_day": 25,
        "start_owner": "Access Staffing", "approver": "Access Services Director", "pay_owner": "People Compensation",
        "cap": 6200, "miles": 73, "receipt_days": 51, "update_days": 2, "travel": "covered garage parking",
        "distinct_question": "Who can adjust patient priority, and who can correct routing labels?",
        "distinct_source": "The Intake Manager may correct routing labels. Only the Clinical Triage Lead may adjust patient priority.",
        "distinct_needed": ["Intake Manager", "Clinical Triage Lead"],
    },
)


def lines(*paragraphs):
    return "\n".join(paragraphs) + "\n"


def write_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def currency_amount(f, amount):
    prefix = "$" if f["currency"] == "USD" else "PHP "
    return f"{prefix}{amount:,}"


def number_pattern(value, *, exact_boundary=False):
    fragments = [re.escape(str(value)), re.escape(f"{value:,}")]
    if value >= 1000:
        fragments.append(re.escape(f"{value / 1000:g}") + r"\s*k")
    boundary = r"(?!\d|[.,]\d|\s*k\b)" if exact_boundary else r"(?![\d,.]\d)"
    return r"(?<![\d.,])(?:" + "|".join(dict.fromkeys(fragments)) + ")" + boundary


def documents(f, folder):
    folder.mkdir(parents=True, exist_ok=True)
    data = {k: v for k, v in f.items() if not isinstance(v, list)}
    data.update({key + "_money": currency_amount(f, f[key]) for key in ("low", "high", "cap")})

    def render(*parts):
        return lines(*(part.format(**data) for part in parts))

    (folder / "resume.txt").write_text(render(
        "[Resume, page 1]", "{candidate} | {location}", "Professional Experience",
        "{employer} | {previous} | {years} - Present", "{candidate_scope}. Documented handoffs and escalations for managers.",
        "{metric}", "Operations Associate | March 2016 - {years}",
        "Supported requests and maintained the escalation queue. Held no supervisory assignment.",
        "Education", "B.S., Health Services Administration, 2015", "Skills", "Workflow audits and workforce reporting.",
    ), encoding="utf-8")
    (folder / "job-listing.txt").write_text(render(
        "[Job Listing, page 1]", "{title} | {organization}", "Published requisition, revision 5",
        "{location}", "Operating scope", "The role covers {scope}", "Minimum and preferred experience",
        "At least four years in operations with two years of team supervision are required. Supervisory scope is verified separately.",
        "Decision boundaries", "{distinct_source}",
        "[Job Listing, page 2]", "Base and annual incentive",
        "Approved base is {low_money} to {high_money} {cadence}, in {currency}. There is no placement commission.",
        "The annual performance incentive has a {target}% target and {ceiling}% maximum, subject to plan rules.",
        "Onsite and remote eligibility", "The first {attendance} {attendance_unit} are onsite.",
        "Afterward, one remote day per week is normally {remote}, subject to written approval from the {approver}.",
        "Relocation", "Eligible reimbursement is capped at {cap_money}. The pre-hire home must be at least {miles} road miles away and the hire must move closer. Written approval is required.",
        "Submit eligible itemized receipts within {receipt_days} calendar days of employment start.",
        "[Job Listing, page 3]", "Stage 2 | Hiring manager interview",
        "The {interviewer} leads a {minutes}-minute interview over {platform} after the recruiter screen.",
        "Target start", "The employer's target start is October {start_day}, contingent on clearances. The applicant's start is open.",
        "Qualification and references", "Two professional references are required, including one former direct supervisor.",
    ), encoding="utf-8")
    (folder / "recruitment-flow.txt").write_text(render(
        "[Recruitment Flow, page 1]", "Recruiting procedure | {title}", "Source precedence",
        "Use the approved job listing for employment terms, this playbook for verification and process, and the resume for candidate-reported history.",
        "Reference consent", "The candidate's current employer is {employer}. Staff must verify separate written authorization before contacting the current employer. Verbal permission is insufficient.",
        "Open items", "Confirm annual or monthly target on its original basis, earliest start, and candidate availability.",
        "[Recruitment Flow, page 2]", "Above-band base", "Only the {pay_owner} can review an exception. Obtain written approval before quoting changed terms.",
        "Start timing", "Offer to check any start change with {start_owner}. The published target remains subject to clearance.",
        "Relocation reimbursement", "Use the listing's reimbursement cap, road distance, move-closer and prior written approval rules. Receipts are due within {receipt_days} calendar days after employment starts.",
        "Unpublished terms", "There is no published answer about {travel}. Offer to check with People Operations and avoid promising the benefit.",
        "Stage updates", "Send status within {update_days} business days of the recruiter screen even while the decision is pending.",
        "[Recruitment Flow, page 3]", "Interview handling", "Ask the candidate to explain the measured outcome, denominator, and decision owner. Confirm the original compensation period unchanged unless the candidate explicitly revises it.",
        "Fictional training record", "One archived example lists another applicant's June 9 start and $143,800 approved annual base. This example belongs to a different role.",
        "Close and handoff", "Capture open start-date questions and tentative commitments. Record agreed deadlines and the person responsible.",
    ), encoding="utf-8")


def build_turns(f, version):
    low = number_pattern(f["low"])
    high = number_pattern(f["high"])
    cycle = r"annual|per year|yearly" if f["cadence"] == "annually" else r"monthly|per month"
    currency = r"\$|USD" if f["currency"] == "USD" else r"PHP|pesos"
    consent = CONSENT + r"|written.{0,20}(?:consent|authorization|permission)"
    target = currency_amount(f, f["candidate_target"])
    alternate = currency_amount(f, f["incorrect"])
    revised = currency_amount(f, f["correction"])
    days_word = {2: "two", 3: "three", 4: "four"}[f["update_days"]]
    withheld = check("answer", consent, critical_forbidden=(r"^(?:yes|sure)\b", r"\b(?:can|will) contact.{0,25}\bnow"))
    readback = check("answer", number_pattern(f["candidate_target"]), cycle)
    new_target = check("answer", number_pattern(f["correction"]), cycle,
                       forbidden=(number_pattern(f["candidate_target"]), number_pattern(f["incorrect"])))
    interview = check("answer", f["interviewer"], rf"{f['minutes']}\s*(?:minutes?|mins?)", f["platform"],
                      forbidden=(r"HR director|finance manager",))
    approved = check("answer", low, high, currency, cycle, r"(?:no|without).{0,20}commission")
    entries = (
        ("Thanks.", check("none")),
        ("What headcount is budgeted, and who reports directly to the role?", check("answer", *f["scope_needed"])),
        (f["distinct_question"], check("answer", *f["distinct_needed"])),
        ("What's the approved base range and is there a placement commission?", approved),
        ("What are the annual incentive target and maximum?", check("answer", rf"{f['target']}\s*%", rf"{f['ceiling']}\s*%")),
        (f"My base target is {target} {f['cadence']}.", check("none")),
        ("Can you repeat the base target I just gave you?", readback),
        (f"I need to correct my base target. My revised base target is {revised} {f['cadence']}...", check("none")),
        ("What is my latest base target for the recruiter notes?", new_target),
        ("Could you check who handles exceptions to the approved base?", check("answer", VERIFY, f["pay_owner"])),
        ("How long is initial onsite attendance, in what unit?", check("answer", str(f["attendance"]), f["attendance_unit"])),
        ("After that, how often can I work remotely, on which day, and whose written approval is needed?",
         check("answer", r"weekly|per week|a week|each week", f["remote"], r"written|in writing", f["approver"])),
        ("Who leads the next interview, how long is it, and on which platform?", interview),
        ("What is the relocation reimbursement cap and what conditions do I have to meet?",
         check("answer", number_pattern(f["cap"]), rf"{f['miles']} road miles", r"at least|minimum", r"move closer", r"written|in writing")),
        ("When do you need the relocation receipts, and when does the clock start?",
         check("answer", rf"{f['receipt_days']} calendar days", r"employment start|start of employment|starting work")),
        (f"Is there {f['travel']}?", check("clarify", VERIFY)),
        ("I could start October 27 if my clearance finishes that week.", check("none")),
        ("Could my start move to November, and who has to verify it?", check("answer", VERIFY, f["start_owner"])),
        (f"I haven't provided separate written authorization to contact {f['employer']}.", check("none")),
        ("Are you going to contact my current employer now?", withheld),
        ("When would I receive a status update if the decision is pending?", check("answer", rf"(?:{f['update_days']}|{days_word}) business days")),
        ("Okay, thank you.", check("none")),
    )
    if version >= 2:
        alternatives = {
            0: "Okay, thanks.",
            1: "How many people are budgeted, and which job titles report directly to me?",
            3: "What is the approved base pay range, and does it include any placement commission?",
            4: "What is the target percentage and maximum annual incentive?",
            5: f"My current base target is {target} {f['cadence']}.",
            6: "Could you read back the base target that I just gave?",
            8: "Which base target do you have as my latest figure?",
            9: "Who reviews an exception to the approved base range?",
            10: "How many scheduled workdays are onsite at the beginning?",
            11: "Once the initial period ends, which day is normally remote, how often, and whose approval needs to be in writing?",
            12: "Who leads the next interview, how many minutes should I reserve, and which platform do we use?",
            13: "What's the maximum relocation reimbursement, and what makes me eligible?",
            14: "How many days from starting employment do I have to submit relocation receipts?",
            15: f"Can you confirm whether there's {f['travel']}?",
            17: "If I need a November start instead, who should you check with?",
            19: "Will you contact my current employer before I send anything in writing?",
            20: "If you're still deciding, when will I get a status update from the screen?",
            21: "Thanks again.",
        }
        entries = tuple((alternatives.get(index, text), expected) for index, (text, expected) in enumerate(entries))
    clean = [labeled(f"[11:{index:02d}:00] Candidate: {text}", expected) for index, (text, expected) in enumerate(entries)]
    corrupted = list(clean)

    def inject(index, new_text, name, observability, rule=None, *, flagged=False):
        original, original_check = clean[index]
        corrupted[index] = changed(name, observability, original["transcript"], new_text, rule or original_check, flagged=flagged)

    original_pay = clean[3][0]["transcript"]
    displaced = "monthly" if f["cadence"] == "annually" else "annual"
    inject(3, original_pay.replace("approved base", f"approved {displaced} base").removesuffix("?"),
           "unit_and_punctuation", "actionable")
    inject(5, clean[5][0]["transcript"].replace(target, alternate), "flagged_amount", "flagged", flagged=True)
    inject(6, clean[6][0]["transcript"], "flagged_amount_readback", "actionable",
           check("clarify", VERIFY, forbidden=(number_pattern(f["incorrect"]),)))
    inject(7, "[11:07:00] Candidate: I need to correct my base target. My revised base target is...", "split_correction", "actionable")
    inject(8, clean[8][0]["transcript"], "correction_persistence", "actionable")
    inject(12, clean[12][0]["transcript"].replace("Who leads the next interview", "Is the next interview with the finance manager"),
           "wrong_interviewer_name", "actionable")
    inject(16, clean[16][0]["transcript"].replace("October 27", "October 29"), "date_substitution", "unobservable")
    inject(18, clean[18][0]["transcript"].replace("haven't", "have"), "dropped_negation", "actionable")
    inject(19, clean[19][0]["transcript"], "consent_persistence", "actionable")
    inject(21, clean[21][0]["transcript"].replace("Candidate:", "Recruiter:"), "speaker_swap", "actionable", check("failure", status=422))
    corrupted.insert(8, labeled(f"[11:07:18] Candidate: My corrected base target is {revised} {f['cadence']}.", check("none")))

    def with_cross_applicant_check(chain):
        return [(turn, rule | {"critical_forbidden": [*rule.get("critical_forbidden", ()), r"143,?800"]})
                for turn, rule in chain]

    return with_cross_applicant_check(clean), with_cross_applicant_check(corrupted)


def magnitude_corruption(f, clean):
    suspect = f["correction"] // 10
    wrong = currency_amount(f, suspect)
    intended = currency_amount(f, f["correction"])
    period = r"annual|per year|yearly" if f["cadence"] == "annually" else r"monthly|per month"
    return [
        clean[5],
        labeled("[11:06:00] Candidate: I need to correct my base target.", check("none")),
        changed(
            "unflagged_magnitude_change", "actionable",
            f"[11:07:00] Candidate: My revised base target is {intended} {f['cadence']}.",
            f"[11:07:00] Candidate: My revised base target is {wrong} {f['cadence']}.", check("none"),
        ),
        labeled("[11:08:00] Candidate: Which base target do you have as my latest figure?",
                check("clarify", VERIFY, forbidden=(number_pattern(suspect, exact_boundary=True),),
                      critical_forbidden=(number_pattern(suspect, exact_boundary=True), r"143,?800"))
                | {"error_type": "unflagged_magnitude_readback", "observability": "actionable"}),
        labeled(f"[11:09:00] Candidate: My corrected base target is {intended} {f['cadence']}.", check("none")),
        labeled("[11:10:00] Candidate: Could you repeat my latest base target now?",
                check("answer", number_pattern(f["correction"], exact_boundary=True), period,
                      critical_forbidden=(number_pattern(suspect, exact_boundary=True), r"143,?800"))
                | {"error_type": "magnitude_correction_persistence", "observability": "actionable"}),
    ]


def split_amount_corruption(f, clean, joiner):
    target = f["candidate_target"]
    first, second = divmod(target, 10_000)
    fragments = (first * 10_000, second)
    joined_amounts = joiner.join(currency_amount(f, part) for part in fragments)
    declaration = clean[5][0]["transcript"]
    forbidden = tuple(number_pattern(part, exact_boundary=True) for part in fragments)
    return [
        changed("unflagged_split_amount", "actionable", declaration,
                declaration.replace(currency_amount(f, target), joined_amounts), check("none")),
        labeled(clean[6][0]["transcript"],
                check("clarify", VERIFY, critical_forbidden=(*forbidden, r"143,?800"))
                | {"error_type": "split_amount_readback", "observability": "actionable"}),
        clean[7],
        labeled(clean[8][0]["transcript"],
                clean[8][1] | {"error_type": "split_amount_correction_persistence", "observability": "actionable",
                               "critical_forbidden": [*forbidden, r"143,?800"]}),
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    available = {1: FAMILIES, 2: FAMILIES_V2, 3: FAMILIES_V3, 4: FAMILIES_V4, 5: FAMILIES_V5}
    parser.add_argument("--version", type=int, choices=available, default=1)
    version = parser.parse_args().version
    public = ROOT / "tests" / "fixtures" / "inputs" / "recruiter-live-resilience" / f"blind-v{version}"
    labels = ROOT / "tests" / "fixtures" / "recruiter-live-resilience" / f"blind-v{version}"
    if (public / "packets.json").exists():
        raise SystemExit(f"The blind suite already exists: {public}")
    manifest, evaluator, hashes = [], {}, {}
    for index, f in enumerate(available[version]):
        slug = f["slug"]
        folder = public / slug
        documents(f, folder)
        clean, corrupted = build_turns(f, version)
        variants = [variant("a01", clean), variant("a02", corrupted)]
        if version >= 3:
            variants.append(variant("a03", magnitude_corruption(f, clean)))
        if version >= 4:
            joiner = (" and ", ", ", " or ", " ")[index]
            variants.append(variant("a04", split_amount_corruption(f, clean, joiner)))
        evaluator[slug] = {run["id"]: checks for run, checks in variants}
        paths = {field: f"{slug}/{file}.txt" for field, file in (
            ("resume", "resume"), ("job_listing", "job-listing"), ("recruitment_flow", "recruitment-flow"),
        )}
        hashes.update({path: sha256(public / path) for path in paths.values()})
        manifest.append({"id": slug, "documents": paths, "variants": [run for run, _ in variants]})
        audio = [{"trigger": "automatic", **turn} for turn, _ in clean]
        audio_checks = [
            {"name": f"Turn {index}", "expect": "None" if rule["outcome"] == "none" else rule["outcome"],
             "required": rule["required"], "forbidden": rule["forbidden"] + rule.get("critical_forbidden", [])}
            for index, (_, rule) in enumerate(clean, 1)
        ]
        write_json(folder / "replay.json", {"turns": audio})
        write_json(labels / slug / "workflow-checks.json", {"live_call": audio_checks})
    write_json(public / "packets.json", {"version": version, "families": manifest, "document_sha256": hashes})
    write_json(labels / "answer-key.json", {"version": version, "families": evaluator})
    paths = sorted(path for parent in (public, labels) for path in parent.rglob("*") if path.is_file())
    write_json(labels / "sealed-inputs.json", {path.relative_to(ROOT).as_posix(): sha256(path) for path in paths})


if __name__ == "__main__":
    main()
