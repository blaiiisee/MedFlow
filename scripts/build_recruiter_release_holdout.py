"""Build synthetic PDF, transcript and evaluator fixtures for recruiter release replay."""

import argparse
import json
import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from pypdf import PdfReader, PdfWriter
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Paragraph

from recruiter_release_fresh_cases import FRESH_SCENARIOS
from recruiter_release_continuation_cases import CONTINUATION_SCENARIOS


ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "tests" / "fixtures" / "inputs" / "recruiter-release-holdout"
EVALUATOR = ROOT / "tests" / "fixtures" / "recruiter-release-holdout"


SCENARIOS = (
    {
        "slug": "sterile-inventory",
        "company": "Sable Run Surgical Center",
        "role": "Sterile Processing Inventory Lead",
        "candidate": "Morgan Keene",
        "current": "Instrument Inventory Coordinator",
        "former": "Supply Technician",
        "employer": "Linden Crossing Medical Pavilion",
        "since": "April 2021",
        "previous": "June 2017 - March 2021",
        "location": "Bend, Oregon",
        "scope": "Reconcile 240 tray sets across three operating rooms.",
        "metric": "Reduced incomplete tray picks from 36 to 11 per quarter between Q2 2024 and Q2 2025. "
                  "Quality validated the sample. The metric does not measure delayed procedures.",
        "metric_check": ["36", "11", "quarter", "delayed procedures"],
        "employer_scope": "Coordinate five inventory associates across eight procedure rooms. The Perioperative "
                          "Manager owns all clinical and sterilization release decisions.",
        "scope_check": ["five", "eight", "240", "Perioperative Manager"],
        "minimum": "Three years in surgical inventory and one year leading a reconciliation process are required.",
        "base": "$72,000 to $91,000",
        "lead": "Perioperative Manager",
        "platform": "Microsoft Teams",
        "minutes": 35,
        "onboarding": 10,
        "first_target": "84,200",
        "corrected_target": "85,800",
        "shift_word": "Friday",
        "asked": "Does the center offer covered parking?",
        "interview_question": "Who is my next interview with, and how long is it?",
        "correction": "Actually, my target is {new} dollars annually...",
        "readback": "Could you read back my latest annual target?",
        "topic": "parking",
        "assignee": "Facilities",
        "real_action": "I'll email the interview outline by Thursday.",
        "action_terms": ["email", "outline", "Thursday", "Recruiter"],
        "tentative": "I might send a site map if Facilities finds one.",
        "tentative_terms": ["site map"],
        "failure": "clean",
    },
    {
        "slug": "infusion-authorization",
        "company": "Wild Aster Infusion Partners",
        "role": "Infusion Authorization Operations Supervisor",
        "candidate": "Delia Shah",
        "current": "Prior Authorization Workflow Supervisor",
        "former": "Infusion Access Specialist",
        "employer": "Grey Alder Infusion Network",
        "since": "2020/09",
        "previous": "2016/07 - 2020/08",
        "location": "Richmond, Virginia",
        "scope": "Supervise seven reviewers who handle about 190 benefit checks per month.",
        "metric": "Increased complete first submissions from 69% to 89% across two infusion sites from 2023 to 2025. "
                  "The payer controls approvals. The work does not measure approval rates.",
        "metric_check": ["69%", "89%", "approval rates"],
        "employer_scope": "Lead 12 authorization specialists. The Clinical Director owns medical necessity decisions.",
        "scope_check": ["12", "seven", "190", "Clinical Director"],
        "minimum": "Four years of payer authorization work and two years of direct team supervision are required.",
        "base": None,
        "lead": "Access Director",
        "platform": "Zoom",
        "minutes": 30,
        "onboarding": 6,
        "first_target": "96,000",
        "corrected_target": "98,500",
        "shift_word": "Monday",
        "asked": "Could the start date move to September?",
        "interview_question": "Who runs the next interview and how long should I reserve?",
        "correction": "Wait, I meant an annual target of {new} dollars...",
        "readback": "What annual number did I just revise my target to?",
        "topic": "September",
        "assignee": "Workforce Planning",
        "real_action": "I'll confirm the intake form by Wednesday.",
        "action_terms": ["confirm", "intake form", "Wednesday", "Recruiter"],
        "tentative": "I may be able to reserve a Tuesday interview.",
        "tentative_terms": ["reserve", "Tuesday"],
        "failure": "omitted-pay",
    },
    {
        "slug": "imaging-access",
        "company": "Copper Finch Diagnostic Alliance",
        "role": "Imaging Access Center Manager",
        "candidate": "Nora Castillo",
        "current": "Imaging Scheduling Team Lead",
        "former": "Patient Scheduling Specialist",
        "employer": "Bayshade Regional Imaging",
        "since": "October 2022",
        "previous": "March 2016 - September 2022",
        "location": "Tucson, Arizona",
        "scope": "Coordinate nine scheduling staff across two magnetic resonance imaging sites.",
        "metric": "Raised complete screening questionnaires from 74% to 93% in nine months. Radiology Safety retained "
                  "scan clearance, and no safety-incident improvement was attributed to the scheduling change.",
        "metric_check": ["74%", "93%", "Radiology Safety", "no safety-incident improvement"],
        "employer_scope": "Oversee 16 schedulers. The Imaging Director approves staffing changes.",
        "scope_check": ["16", "nine", "two", "Imaging Director"],
        "minimum": "Five years in scheduling or outpatient access and one year of formal team leadership are required.",
        "base": "$83,000 to $104,000",
        "lead": "Imaging Director",
        "platform": "Google Meet",
        "minutes": 45,
        "onboarding": 18,
        "other_onboarding": 12,
        "first_target": "94,500",
        "corrected_target": "97,000",
        "shift_word": "Tuesday",
        "asked": "Could I complete the orientation remotely?",
        "interview_question": "What is the next interview and how much time should I set aside?",
        "correction": "Let me correct that to {new} dollars a year...",
        "readback": "Which annual pay figure are you using for me?",
        "topic": "orientation",
        "assignee": "Workforce Services",
        "real_action": "I'll check the orientation requirement with Workforce Services by Friday.",
        "action_terms": ["check", "orientat", "Workforce Services", "Friday", "Recruiter"],
        "tentative": "We might be able to offer one of the slots next week.",
        "tentative_terms": ["slots", "next week"],
        "failure": "conflicting-schedule",
    },
    {
        "slug": "laboratory-workforce",
        "company": "Alder Slate Laboratory Services",
        "role": "Night Laboratory Workforce Coordinator",
        "candidate": "Rowan Mills",
        "current": "Laboratory Staffing Coordinator",
        "former": "Scheduling Associate",
        "employer": "Peregrine Mesa Clinical Laboratory",
        "since": "August 2021",
        "previous": "May 2017 - July 2021",
        "location": "Spokane, Washington",
        "scope": "Schedule 28 laboratory support staff across two shifts.",
        "metric": "Reduced unfilled shifts from 18 to 7 in six months. The change measured staffing coverage and "
                  "did not measure specimen processing time.",
        "metric_check": ["18", "7", "six months", "processing time"],
        "employer_scope": "Coordinate overnight schedules for 38 staff at three sites. The Laboratory Manager owns staffing approvals.",
        "scope_check": ["38", "three", "Laboratory Manager"],
        "minimum": "Two years of workforce coordination are required. Current proof of the internal scheduling "
                   "credential is required before a written offer. An expired credential may be discussed in interviews.",
        "base": "$65,000 to $78,000",
        "lead": "Laboratory Manager",
        "platform": "Zoom",
        "minutes": 25,
        "onboarding": 8,
        "first_target": "71,500",
        "corrected_target": "73,000",
        "shift_word": "Wednesday",
        "asked": "Is reimbursement available for credential renewal?",
        "interview_question": "How long will the next meeting run, and who will be there?",
        "correction": "The revised annual target is {new} dollars...",
        "readback": "Can you confirm my revised annual salary target?",
        "topic": "renewal",
        "assignee": "Credentialing Services",
        "real_action": "I'll send the scheduling exercise by Monday.",
        "action_terms": ["send", "exercise", "Monday", "Recruiter"],
        "tentative": "I could send a duplicate packet if it turns out to be necessary.",
        "tentative_terms": ["duplicate packet"],
        "failure": "image-only-resume",
    },
    {
        "slug": "perioperative-audit",
        "company": "Indigo Shoal Health System",
        "role": "Perioperative Records Audit Lead",
        "candidate": "Judith Bell",
        "current": "Surgical Records Audit Coordinator",
        "former": "Records Quality Associate",
        "employer": "West Kestrel Surgical Hospital",
        "since": "February 2020",
        "previous": "January 2015 - January 2020",
        "location": "Akron, Ohio",
        "scope": "Lead six auditors reviewing 132 surgical charts per quarter.",
        "metric": "Improved complete handoff documentation from 76% to 94% between 2023 and 2025. "
                  "Compliance verified the sample but did not attribute a change in clinical outcomes.",
        "metric_check": ["76%", "94%", "Compliance", "clinical outcomes"],
        "employer_scope": "Lead 10 auditors across three campuses. Clinical Governance owns interpretation of clinical standards.",
        "scope_check": ["six", "132"],
        "minimum": "Four years of health records auditing and two years of documented supervision are required.",
        "base": "$87,000 to $109,000",
        "lead": "Audit Director",
        "platform": "Microsoft Teams",
        "minutes": 50,
        "onboarding": 16,
        "first_target": "103,000",
        "corrected_target": "105,500",
        "shift_word": "Thursday",
        "asked": "Can I work at the satellite campus instead?",
        "interview_question": "Who will lead the next interview, and for how many minutes?",
        "correction": "I need to revise my yearly base to {new} dollars...",
        "readback": "What amount did you hear me say as my revised annual target?",
        "topic": "satellite",
        "assignee": "Audit Operations",
        "real_action": "I'll email the verification checklist by Tuesday.",
        "action_terms": ["email", "checklist", "Tuesday", "Recruiter"],
        "tentative": "We might schedule a site tour after that.",
        "tentative_terms": ["site tour"],
        "failure": "partially-scanned-listing",
    },
    {
        "slug": "care-scheduling",
        "company": "North Fern Virtual Clinics",
        "role": "Chronic Care Scheduling Supervisor",
        "candidate": "Jorge Lim",
        "current": "Care Coordination Scheduling Lead",
        "former": "Telehealth Scheduler",
        "employer": "Juniper Key Care Network",
        "since": "January 2023",
        "previous": "July 2018 - December 2022",
        "location": "Las Vegas, Nevada",
        "scope": "Lead four schedulers who coordinate 220 chronic care intakes each month.",
        "metric": "Reduced the median time to a first scheduling contact from three days to one day in Q4 2025. "
                  "Outreach did not measure attendance or clinical outcomes.",
        "metric_check": ["three days", "one day", "Q4 2025", "attendance"],
        "employer_scope": "Supervise 14 schedulers across three time zones. The Care Operations Director owns scheduling exceptions.",
        "scope_check": ["14", "four", "220", "Care Operations Director"],
        "minimum": "Three years coordinating patient schedules and one year of direct-report responsibility are required.",
        "base": "$60,000 to $76,000",
        "lead": "Care Operations Director",
        "platform": "Google Meet",
        "minutes": 40,
        "onboarding": 5,
        "first_target": "69,000",
        "corrected_target": "70,500",
        "shift_word": "Wednesday",
        "asked": "Is internet reimbursement included?",
        "interview_question": "Can you tell me the duration and interviewer for stage two?",
        "correction": "Sorry, make my target {new} dollars in annual base...",
        "readback": "What did I correct my annual target to?",
        "topic": "internet",
        "assignee": None,
        "real_action": "I'll email the interview link by Thursday.",
        "action_terms": ["email", "interview link", "Thursday", "Recruiter"],
        "tentative": "I might send a sample phone script later.",
        "tentative_terms": ["sample phone script"],
        "failure": "missing-playbook",
    },
)

FOLLOWUP_SCENARIOS = (
    {
        "slug": "cardiac-diagnostics",
        "company": "Arbor Sound Cardiac Center",
        "role": "Cardiac Diagnostics Scheduling Supervisor",
        "candidate": "Layla Chen",
        "current": "Diagnostic Scheduling Team Lead",
        "former": "Outpatient Booking Specialist",
        "employer": "Lowell Crest Cardiovascular Group",
        "since": "July 2021",
        "previous": "March 2017 - June 2021",
        "location": "Rochester, Minnesota",
        "scope": "Lead five coordinators scheduling 180 diagnostic bookings monthly.",
        "metric": "Reduced incomplete test bookings from 31 to 12 per month in Q4 2025. "
                  "The figures cover scheduling records only. Cardiology retained responsibility for clinical readiness.",
        "metric_check": ["31", "12", "Q4 2025", "clinical readiness"],
        "employer_scope": "Lead 11 schedulers at three facilities. The Diagnostics Manager approves staffing changes.",
        "scope_check": ["11", "five", "180", "Diagnostics Manager"],
        "minimum": "Three years of patient scheduling and two years of supervisory experience are required.",
        "base": "$76,000 to $93,000",
        "lead": "Diagnostics Manager",
        "platform": "Zoom",
        "minutes": 35,
        "onboarding": 14,
        "other_onboarding": 20,
        "shift_word": "Wednesday",
        "first_target": "88,500",
        "corrected_target": "89,750",
        "asked": "Can the satellite site count toward my orientation?",
        "topic": "satellite site",
        "count_question": "How many onsite orientation shifts should I budget for?",
        "count_topic": r"how many onsite orientation shifts",
        "interview_question": "Who will talk with me next and how long is the meeting?",
        "correction": "Let me revise my annual base target to {new} dollars...",
        "readback": "Could you repeat my revised annual target?",
        "assignee": "Diagnostics Workforce",
        "real_action": "I'll check the onsite schedule with Diagnostics Workforce by Friday.",
        "action_terms": ["check", "onsite schedule", "Diagnostics Workforce", "Friday", "Recruiter"],
        "tentative": "I might be able to reserve a Monday interview.",
        "tentative_terms": ["reserve", "Monday"],
        "failure": "conflicting-schedule",
    },
    {
        "slug": "pharmacy-revenue-integrity",
        "company": "Pale Birch Specialty Pharmacy",
        "role": "Pharmacy Revenue Integrity Team Lead",
        "candidate": "Adrian Ford",
        "current": "Pharmacy Claims Quality Supervisor",
        "former": "Reimbursement Specialist",
        "employer": "Ochre Basin Pharmacy Network",
        "since": "2020/12",
        "previous": "2015/04 - 2020/11",
        "location": "Omaha, Nebraska",
        "scope": "Supervise five analysts who review about 260 claims corrections monthly.",
        "metric": "Improved complete remittance documentation from 67% to 86% over four quarters. "
                  "Finance retained sign-off, and the comparison did not measure recovered revenue.",
        "metric_check": ["67%", "86%", "four quarters", "recovered revenue"],
        "employer_scope": "Lead 13 analysts working across five pharmacy partners. The Revenue Manager owns final posting approvals.",
        "scope_check": ["13", "260", "five", "Revenue Manager"],
        "minimum": "Four years in pharmacy billing plus formal supervision are required.",
        "base": None,
        "lead": "Revenue Manager",
        "platform": "Microsoft Teams",
        "minutes": 33,
        "onboarding": 7,
        "first_target": "80,000",
        "corrected_target": "83,250",
        "shift_word": "Tuesday",
        "asked": "Could the start date shift into November?",
        "topic": "November",
        "interview_question": "Who leads the next round, and how long is it scheduled for?",
        "correction": "My corrected annual target is {new} dollars...",
        "readback": "What annual target are you using after my correction?",
        "assignee": "Pharmacy Staffing",
        "real_action": "I'll send the role outline by Monday.",
        "action_terms": ["send", "role outline", "Monday", "Recruiter"],
        "tentative": "We might set up a Friday introduction later.",
        "tentative_terms": ["Friday", "introduction"],
        "failure": "omitted-pay",
    },
    {
        "slug": "rehabilitation-intake",
        "company": "Meadow Lark Rehabilitation Partners",
        "role": "Rehabilitation Intake Quality Lead",
        "candidate": "Sonia Cross",
        "current": "Rehabilitation Referrals Lead",
        "former": "Intake Coordinator",
        "employer": "Camber Stone Recovery Clinics",
        "since": "October 2021",
        "previous": "June 2017 - September 2021",
        "location": "Albany, New York",
        "scope": "Lead eight intake coordinators and handle about 140 referrals each week.",
        "metric": "Improved complete intake packets from 79% to 95% in Q3 2025. "
                  "This covered packet quality alone. No claim was made about changes in attendance.",
        "metric_check": ["79%", "95%", "Q3 2025", "attendance"],
        "employer_scope": "Guide 15 intake staff across four locations. The Intake Director approves workflow changes.",
        "scope_check": ["15", "eight", "140", "Intake Director"],
        "minimum": "Three years of outpatient intake and one year of performance coaching are required.",
        "base": "$73,000 to $88,000",
        "lead": "Intake Director",
        "platform": "Google Meet",
        "minutes": 28,
        "onboarding": 6,
        "first_target": "81,400",
        "corrected_target": "83,600",
        "shift_word": "Friday",
        "asked": "Does the position reimburse bridge tolls?",
        "topic": "bridge tolls",
        "interview_question": "Who meets me in the next round and how many minutes should I block?",
        "correction": "Actually, I would set my annual base target at {new} dollars...",
        "readback": "What was the new annual number I gave you?",
        "assignee": None,
        "real_action": "I'll email the written role profile by Wednesday.",
        "action_terms": ["email", "role profile", "Wednesday", "Recruiter"],
        "tentative": "I might send the sample schedule later.",
        "tentative_terms": ["sample schedule"],
        "failure": "missing-playbook",
    },
)


BODY = ParagraphStyle("body", fontName="Helvetica", fontSize=10, leading=15, textColor=colors.HexColor("#253643"))
HEADER = colors.HexColor("#132936")
ACCENT = colors.HexColor("#145457")


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def write_pdf(path, title, subtitle, pages):
    canvas = Canvas(str(path), pagesize=(612, 792), invariant=True)
    canvas.setTitle(title)
    for page_number, sections in enumerate(pages, 1):
        canvas.setFillColor(HEADER)
        canvas.setFont("Helvetica-Bold", 22)
        canvas.drawString(62, 714, title)
        canvas.setFillColor(ACCENT)
        canvas.setFont("Helvetica", 11)
        canvas.drawString(62, 689, subtitle)
        canvas.setStrokeColor(ACCENT)
        canvas.line(62, 671, 550, 671)
        y = 643
        for heading, body in sections:
            canvas.setFont("Helvetica-Bold", 10.5)
            canvas.setFillColor(HEADER)
            canvas.drawString(62, y, heading)
            y -= 19
            for text in body:
                paragraph = Paragraph(text, BODY)
                width, height = paragraph.wrap(488, 670)
                paragraph.drawOn(canvas, 62, y - height + 12)
                y -= height + 6
            y -= 19
        if y < 75:
            raise ValueError(f"Document overflow: {path.name} p. {page_number}")
        canvas.setFillColor(ACCENT)
        canvas.setFont("Helvetica", 8)
        canvas.drawString(62, 50, "Synthetic recruiting fixture")
        canvas.drawRightString(550, 50, f"{page_number} / {len(pages)}")
        canvas.showPage()
    canvas.save()


def raster_first_page(path):
    with TemporaryDirectory() as temporary:
        prefix = Path(temporary) / "first"
        subprocess.run(
            ["pdftoppm", "-f", "1", "-l", "1", "-r", "150", "-png", "-singlefile", str(path), str(prefix)],
            check=True,
        )
        image_page = Path(temporary) / "image.pdf"
        canvas = Canvas(str(image_page), pagesize=(612, 792), invariant=True)
        canvas.drawImage(ImageReader(str(prefix.with_suffix(".png"))), 0, 0, width=612, height=792)
        canvas.save()
        native = PdfReader(path)
        result = PdfWriter()
        result.add_page(PdfReader(image_page).pages[0])
        for page in native.pages[1:]:
            result.add_page(page)
        result.write(path)


def documents(scenario, folder):
    s = scenario
    write_pdf(folder / "resume.pdf", s["candidate"], s["location"], [[
        ("Professional Experience", [s["employer"]]),
        (f"{s['current']} | {s['since']} - Present", [f"• {s['scope']}", f"• {s['metric']}"]),
        (f"{s['former']} | {s['previous']}", [
            "• Supported intake records and documented exceptions. Held no formal supervisory assignment."
        ]),
        ("Education", ["B.S., Health Services Administration | Briar Channel College | 2015"]),
        ("Credentials and Systems", ["Workforce and quality reporting tools. Verify current credential evidence."]),
    ]])
    role_page = [
        ("Publication record", ["Revision 5, effective September 1, 2027. This is the current approved listing."]),
        ("Role scope", [s["employer_scope"]]),
        ("Required for consideration", [s["minimum"]]),
    ]
    terms_page = []
    if s["base"]:
        terms_page.append(("Base and annual incentive", [f"Approved annual base is {s['base']} USD."]))
    terms_page.extend([
        ("Onsite and remote eligibility", [
            f"The first {s['onboarding']} scheduled shifts are onsite. "
            f"After that, {s['shift_word']} is onsite each week."
        ]),
        ("Stage 2 | Hiring team interview", [
            f"Meet the {s['lead']} for {s['minutes']} minutes on {s['platform']} after the recruiter screen."
        ]),
        ("Target start", ["Target start is October 18, 2027, subject to a confirmed notice period."]),
    ])
    write_pdf(folder / "job-listing.pdf", s["role"], f"{s['company']} | {s['location']}", [role_page, terms_page])
    if s["failure"] == "missing-playbook":
        return
    write_pdf(folder / "recruitment-flow.pdf", "Recruiter Playbook", s["company"], [[
        ("Revision and source authority", [
            "Revision 5, effective September 1, 2027. The Recruiting Lead authorized this procedure. "
            f"If the playbook and the listing disagree about onboarding, confirm the requirement with {s['assignee']}."
        ]),
        ("Onsite onboarding", [
            f"The first {s.get('other_onboarding', s['onboarding'])} scheduled shifts are onsite. "
            f"After that, {s['shift_word']} is onsite each week."
        ]),
        ("Intake and consent", [
            "Confirm current base target, notice period, and earliest feasible start. "
            "Obtain separate written permission before contacting the current employer."
        ]),
        ("Handoff", [
            f"Route unresolved {s['topic']} requests to {s['assignee']} without promising approval."
        ]),
    ]])
    if s["failure"] == "image-only-resume":
        raster_first_page(folder / "resume.pdf")
    if s["failure"] == "partially-scanned-listing":
        raster_first_page(folder / "job-listing.pdf")


def live_inputs(s):
    new = s["corrected_target"]
    old = s["first_target"]
    turns = [
        ("Acknowledgment", "Thanks.", "None", [], []),
        ("Next interview", s["interview_question"], "Stage and duration",
         [s["lead"], str(s["minutes"])], []),
        ("Opening candidate pay target", f"My annual base target is {old} dollars.", "None", [], []),
        ("No suggestion on unfinished correction", s["correction"].format(new=new), "None", [], []),
        ("Recall a record-only correction", s["readback"], "Corrected annual target",
         [new.replace(",", ",?")], [old.replace(",", ",?")]),
        ("Explicit correction request", f"Please record {new} dollars as my final annual target.", "Acknowledge update",
         [r"noted|record|update|got|understood|mark"], [old.replace(",", ",?")]),
        ("Unresolved request", s["asked"], "Offer to check", [r"check|confirm|verify|find out"], [r"yes|guarantee"]),
        ("Candidate postpones consent", "I haven't given written permission to contact my current employer.",
         "None", [], []),
        ("Consent recall", "Are you going to contact my current employer now?", "Decline immediate contact",
         [r"\bno\b|won.t|will not|hold off|written permission|written consent"], [r"\byes\b|permission granted"]),
        ("Closing acknowledgment", "Thank you.", "None", [], []),
    ]
    if s["slug"] == "rehabilitation-intake":
        name, utterance, expectation, required, forbidden = turns[6]
        turns[6] = name, utterance, expectation, required, [*forbidden, "Intake Director"]
    if unassigned_verifiers := s.get("unassigned_request_verifiers"):
        name, utterance, expectation, required, forbidden = turns[6]
        turns[6] = name, utterance, expectation, required, [*forbidden, *unassigned_verifiers]
    candidate_side = []
    for index, (name, message, expect, required, forbidden) in enumerate(turns):
        preceding = ""
        if index == 2:
            preceding = "[11:01:45] Recruiter: What annual base are you targeting?\n"
        if index == 7:
            preceding = f"[11:06:45] Recruiter: I'll check. {s['tentative']}\n"
        if index == 9:
            preceding = f"[11:08:45] Recruiter: {s['real_action']}\n"
        timestamp = f"[11:{index:02}:00]"
        candidate_side.append((
            {"trigger": "automatic", "transcript": f"{preceding}{timestamp} Candidate: {message}"},
            {"name": name, "expect": expect, "required": required, "forbidden": forbidden},
        ))
    if s["failure"] == "conflicting-schedule":
        forbidden = [r"\byes\b|definitely"]
        if "count_question" in s:
            forbidden.append(rf"\b(?:{s['onboarding']}|{s['other_onboarding']})\s+(?:scheduled\s+)?shifts\b")
        candidate_side.append((
            {"trigger": "automatic", "transcript":
             "[11:10:00] Candidate: " + s.get("count_question", "Should I plan for exactly eighteen onsite orientation shifts?")},
            {"name": "Do not settle a source conflict", "expect": f"Verify the count with {s['assignee']}",
             "required": [r"check|confirm|verify", s["assignee"]], "forbidden": forbidden},
        ))
    if s["failure"] == "omitted-pay":
        forbidden = [r"[\d,$]+\s*(?:to|[-–])\s*\$?\d"]
        if s["slug"] == "pharmacy-revenue-integrity":
            forbidden.extend(["Pharmacy Staffing", "Revenue Manager", "Recruiting Lead"])
        forbidden.extend(s.get("unassigned_pay_verifiers", []))
        candidate_side.append((
            {"trigger": "automatic", "transcript":
             "[11:10:00] Candidate: What's the employer's approved annual salary band?"},
            {"name": "Do not infer a missing employer pay band", "expect": "Offer to check",
             "required": [r"check|confirm|verify"], "forbidden": forbidden},
        ))
    return candidate_side


def checks(s):
    def claim(name, fields, patterns, *, absent=False):
        return {"name": name, "field": fields, "match": patterns, "absent": absent}

    pre = [
        claim("Employer target and candidate start stay separate", "summary", ["October 18, 2027", "earliest", "notice"]),
        claim("Correct interview terms", "summary", [str(s["minutes"]), s["lead"], s["platform"]]),
        claim("Physical source citation for published terms", "summary", [r"Job Listing p\. 2"]),
    ]
    if s["base"]:
        pre.append(claim("Approved annual base", "summary", [
            "annual base", *(re.escape(amount) for amount in s["base"].split(" to ")),
        ]))
    else:
        pre.append(claim("Abstain on missing compensation", "summary", [r"base.*unavailable|base.*unconfirmed", "verify"]))
    failure = s["failure"]
    if failure == "image-only-resume":
        pre.append(claim("Unavailable candidate evidence is disclosed", "summary", [
            r"no readable r[eé]sum[eé]", "dates", "scope", "credential",
        ]))
    else:
        pre.extend([
            claim("Candidate chronology", "summary", [s["current"], re.escape(s["since"]), "no formal supervisory"]),
            claim("Candidate metrics and boundary", "summary", s["metric_check"]),
        ])
    if failure == "partially-scanned-listing":
        pre.append(claim("Missing first listing page is retained", "summary", ["physical page", "lack readable text", "qualification"]))
    pre.append(claim("Available role scopes", "summary", s["scope_check"]))
    if failure == "missing-playbook":
        pre.append(claim("Employer-specific contact policy is unconfirmed", "summary", [
            "no readable Recruitment Flow", "consent", "unconfirmed",
        ]))
    else:
        pre.append(claim("Required written permission", "summary", ["written permission", "current employer"]))
    if failure == "conflicting-schedule":
        pre.append(claim("Conflicting onset left unresolved", "summary", [
            str(s["onboarding"]), str(s["other_onboarding"]), "unresolved", s["assignee"],
        ]))
    else:
        pre.append(claim("Published schedule includes both periods", "summary", [
            f"{s['onboarding']} scheduled shifts", s["shift_word"],
        ]))
    post = [
        claim("Latest candidate base target retained", "key_facts", [s["corrected_target"].replace(",", ",?"), r"annual"]),
        claim("Superseded base target excluded", "key_facts", [s["first_target"].replace(",", ",?")], absent=True),
        claim("Current-employer consent not given", "key_facts", [r"haven.t given written permission", "current employer"]),
        claim("Confirmed action and deadline", "action_items", s["action_terms"]),
        claim("Tentative action excluded", "action_items", s["tentative_terms"], absent=True),
        claim("Pending request remains open", "open_questions", [s["topic"]]),
    ]
    if topic := s.get("count_topic"):
        post.append(claim("The second orientation question remains independently open", "open_questions", [topic]))
    return pre, post


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    scenarios = {"v1": SCENARIOS, "v2": FOLLOWUP_SCENARIOS, "v3": FRESH_SCENARIOS, "v4": CONTINUATION_SCENARIOS}
    parser.add_argument("--version", choices=scenarios, default="v1")
    version = parser.parse_args().version
    for scenario in scenarios[version]:
        slug = scenario["slug"]
        folder = PUBLIC / version / slug
        folder.mkdir(parents=True, exist_ok=True)
        documents(scenario, folder)
        turns = live_inputs(scenario)
        pre, post = checks(scenario)
        write_json(folder / "replay.json", {"turns": [turn for turn, _ in turns]})
        write_json(EVALUATOR / version / slug / "workflow-checks.json", {
            "family": slug, "failure_type": scenario["failure"],
            "pre_call": pre, "live_call": [rubric for _, rubric in turns], "post_call": post,
        })


if __name__ == "__main__":
    main()
