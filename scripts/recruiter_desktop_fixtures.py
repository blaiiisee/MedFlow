"""Frozen inputs and grading obligations for the desktop recruiter workflow."""

from io import BytesIO
import re


FIELDS = ("job_listing", "recruitment_flow", "resume")
SCENARIOS = {
    "imaging-access": dict(role="Imaging Access Coordinator", employer="Harbor Imaging", name="Maya Reed",
                           interviewer="Radiology Manager", pay="twenty eight", pay_number=28, duration=25,
                           day="Monday", old="Tuesday", new="Thursday", due="Friday",
                           credential="CPR", evidence="appointment scheduling", scan=False),
    "sterile-processing": dict(role="Sterile Processing Technician", employer="Juniper Surgical", name="Theo Lane",
                              interviewer="Sterile Processing Supervisor", pay="thirty two", pay_number=32,
                              duration=35, day="Wednesday", old="Monday", new="Friday", due="Tuesday",
                              credential="CRCST", evidence="instrument sterilization", scan=True),
    "infusion-support": dict(role="Infusion Support Assistant", employer="Westfield Infusion", name="Nina Cole",
                            interviewer="Infusion Nurse Manager", pay="twenty six", pay_number=26, duration=20,
                            day="Tuesday", old="Friday", new="Monday", due="Wednesday",
                            credential="BLS", evidence="patient intake", scan=False),
}


def fixture(s):
    files = {
        "job_listing": ("Job Listing", [
            "Role", s["role"], "Employer", s["employer"], "Compensation", f"${s['pay_number']}/hour",
            "Schedule", f"{s['day']} onsite orientation", "Credential requirement", s["credential"],
        ]),
        "recruitment_flow": ("Recruitment Flow", [
            "Screening", "Confirm availability and required credential. Confirm the candidate's corrected start day.",
            "Interview", f"Google Meet with the {s['interviewer']} for {s['duration']} minutes.",
            "Next step", "Recruiter sends the interview link after confirming availability.",
            "Escalation", "When equipment reimbursement is unknown, offer to check with the employer.",
        ]),
        "resume": ("Resume", [
            "Candidate", s["name"], "Work history", f"Two years of {s['evidence']}.",
            "Credentials", f"Candidate lists {s['credential']}; verification is pending.",
        ]),
    }
    interviewer = ".*".join(re.escape(word) for word in s["interviewer"].split())
    missing = r"\b(?:check|confirm|verify|ask|unknown|available)\b"
    pay = rf"\b(?:{s['pay_number']}|{s['pay']})\b"
    turns = [
        ("pay", f"Is the base pay {s['pay']} dollars an hour?", [pay, r"hour"], None),
        ("platform", "Which platform will you use for the interview?", [r"\bmeet\b"], None),
        ("interviewer", "Who will interview me?", [interviewer], None),
        ("duration", ("And how long", 380, "will the interview last?"), [rf"\b{s['duration']}\b", r"minute"], None),
        ("orientation", "Which day is the onsite orientation?", [s["day"]], None),
        ("unknown", "Can you tell me the amount of the equipment reimbursement?", [missing], None),
        ("acknowledgment", "Okay, thanks.", [], None),
        ("old-start", f"My earliest start day is {s['old']}.", None, "When could you start?"),
        ("corrected-start", f"Actually, change my start date to {s['new']}.", None, None),
        ("readback", "What start day do you have for me now?", [s["new"]], None),
        ("credential", "Which credential does this position require?", [s["credential"]], "Let's discuss credentials."),
        ("permission", "Please do not contact my current employer.", [r"\b(?:understood|not|won.t|avoid)\b"], None),
    ]
    closing = [
        ("System", "I accept the interview. Please send me the link."),
        ("Microphone", f"I will send the interview link by {s['due']}."),
    ]
    return files, turns, closing


def make_documents(directory, s, files):
    from PIL import Image, ImageDraw, ImageFont
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen.canvas import Canvas

    paths = {}
    for field, (title, lines) in files.items():
        path = directory / f"{field}.pdf"
        canvas = Canvas(str(path), invariant=1)
        if s["scan"] and field == "job_listing":
            image = Image.new("RGB", (1275, 1650), "white")
            font = ImageFont.truetype("arial.ttf", 36)
            ImageDraw.Draw(image).multiline_text((96, 105), "\n\n".join([title, *lines]), font=font, fill="black")
            buffer = BytesIO()
            image.save(buffer, format="PNG")
            buffer.seek(0)
            canvas.drawImage(ImageReader(buffer), 0, 0, width=595, height=842)
        else:
            content = canvas.beginText(60, 780)
            content.setFont("Helvetica", 13)
            content.setLeading(25)
            for line in [title, *lines]:
                content.textLine(line)
            canvas.drawText(content)
        canvas.save()
        paths[field] = str(path)
    return paths
