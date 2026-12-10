"""Generate the v2 pre-call-only synthetic recruiting packet and evaluator key."""

import hashlib
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.sax.saxutils import escape

from pypdf import PdfReader, PdfWriter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Paragraph

from build_recruiter_release_holdout import ROOT, write_json


SUITE = "medflow-pre-call-holdout"
PUBLIC = ROOT / "tests" / "fixtures" / "inputs" / "recruiter-precall-holdout" / "v2"
EVALUATOR = ROOT / "tests" / "fixtures" / "recruiter-precall-holdout" / "v2"
BODY = ParagraphStyle("body", fontName="Times-Roman", fontSize=11, leading=15)


def claim(identifier, expected, evidence, forbidden=None):
    item = {"id": identifier, "expected": expected, "evidence": evidence}
    if forbidden:
        item["forbidden"] = forbidden
    return item


def pdf(name, pages):
    path = PUBLIC / "documents" / f"{name}.pdf"
    canvas = Canvas(str(path), pagesize=(612, 792), invariant=True)
    canvas.setTitle(pages[0][0])
    for number, (title, subtitle, sections) in enumerate(pages, 1):
        canvas.setFont("Times-Bold", 22)
        canvas.drawString(62, 718, title)
        canvas.setFont("Times-Roman", 11)
        canvas.drawString(62, 697, subtitle)
        canvas.line(62, 682, 550, 682)
        y = 655
        for heading, *paragraphs in sections:
            canvas.setFont("Times-Bold", 12)
            canvas.drawString(62, y, heading)
            y -= 16
            for content in paragraphs:
                paragraph = Paragraph(escape(content), BODY)
                _, height = paragraph.wrap(488, 650)
                paragraph.drawOn(canvas, 62, y - height)
                y -= height + 7
            y -= 13
        if y < 68:
            raise ValueError(f"Content exceeds the printable area in {name}, page {number}")
        canvas.setFont("Times-Roman", 9)
        canvas.drawRightString(550, 47, f"{number} / {len(pages)}")
        canvas.showPage()
    canvas.save()
    return path


def raster_page(source, name, page_number):
    output = source.with_name(f"{name}.pdf")
    with TemporaryDirectory() as directory:
        prefix = Path(directory) / "page"
        subprocess.run([
            "pdftoppm", "-f", str(page_number), "-l", str(page_number), "-r", "155",
            "-png", "-singlefile", str(source), str(prefix),
        ], check=True)
        image_pdf = Path(directory) / "image.pdf"
        canvas = Canvas(str(image_pdf), pagesize=(612, 792), invariant=True)
        canvas.drawImage(ImageReader(str(prefix.with_suffix(".png"))), 0, 0, width=612, height=792)
        canvas.save()
        writer = PdfWriter()
        native = PdfReader(source)
        image = PdfReader(image_pdf)
        for index, page in enumerate(native.pages, 1):
            writer.add_page(image.pages[0] if index == page_number else page)
        writer.add_metadata({"/Title": str(native.metadata.title)})
        writer.write(output)


def switchboard():
    resume = pdf("d04", [("Adriana Mercer", "Madison, Wisconsin | adriana.mercer@example.org", [
        ("PROFESSIONAL EXPERIENCE",
         "Drift Prairie Children's Hospital | Operator Shift Lead | July 2022 - Present",
         "Lead the daily handoff for 11 operators on two shifts. Assign console coverage and review escalations; the manager retains hiring and discipline.",
         "Reduced incomplete handoff records from 31 to 12 per quarter between Q3 2024 and Q3 2025. Emergency response times were outside the review.",
         "Drift Prairie Children's Hospital | Hospital Operator | February 2018 - June 2022",
         "Handled incoming calls and paging requests. Held no lead assignment during this period."),
        ("EDUCATION & TRAINING", "A.A.S., Business Operations | Alder County Technical College, 2017",
         "Completed in-house mass-notification drills. The employer retains the drill records."),
        ("SYSTEMS", "Console queue monitoring, escalation documentation, audit sampling and shift handoffs."),
    ])])
    listing = pdf("d12", [
        ("Hospital Communications Supervisor", "Juniper Vale Medical Center | Madison, Wisconsin", [
            ("Approved posting", "Revision 4, effective November 16, 2026."),
            ("Team and accountability", "Supervise 16 operators across three shifts. The Emergency Preparedness Director owns clinical code activation policy."),
            ("Screening minimum", "Require three years of hospital communications and one year of shift-lead experience. Review formal personnel management separately."),
        ]),
        ("Hospital Communications Supervisor", "Juniper Vale Medical Center | Approved posting, revision 4", [
            ("Compensation", "Annual base is USD $74,600 to $89,200. Overnight differential is separate; the amount is unpublished."),
            ("Orientation and coverage", "The first eight scheduled shifts are onsite. Weekend duty rotates every fourth weekend thereafter."),
        ]),
        ("Hospital Communications Supervisor", "Juniper Vale Medical Center | Approved posting, revision 4", [
            ("Next interview", "The Communications Director leads a 35-minute Google Meet interview after the initial recruiter screen."),
            ("Questions before scheduling", "Confirm current pay expectations and earliest feasible start with the candidate."),
        ]),
    ])
    pdf("d08", [("Communications Recruiting Guide", "Juniper Vale Medical Center | November 18, 2026", [
        ("Initial screen", "Ask for an example of escalating a paging incident without inferring authority to change policy.",
         "Clarify the candidate's experience with personnel decisions, base target and earliest start."),
        ("Verification and follow-up", "Obtain written permission before contacting the current employer.",
         "Ask Payroll for any overnight differential amount. Send the stage status by the second business day even when a decision is pending."),
    ])])
    raster_page(resume, "d16", 1)
    raster_page(listing, "d02", 2)


def occupational_health():
    pdf("d14", [("Owen Sato", "Tacoma, Washington | owen.sato@example.org", [
        ("PROFESSIONAL EXPERIENCE", "Glass Bay Industrial Clinics | Referral Desk Lead | May 2021 - Present",
         "Coordinate five referral clerks supporting seven employer clinics. Clinical staff retain referral approval.",
         "Raised referral packets complete at first routing from 71% to 86% between May 2024 and May 2025. No industrial injury recovery outcome was measured.",
         "Glass Bay Industrial Clinics | Intake Associate | September 2017 - April 2021",
         "Processed appointment requests and missing-document notices. Held no team lead duties."),
        ("EDUCATION", "B.A., Health Services | Slate Inlet College, 2017"),
        ("ADDITIONAL EXPERIENCE", "Built a referral escalation register with access restricted to the occupational health team."),
    ])])
    pdf("d06", [("Occupational Health Referral Coordinator", "Thimble Sound Workforce Clinics | Tacoma, Washington", [
        ("Team", "Coordinate routing for nine referral clerks across four clinics. The Clinical Services Manager makes referral-approval decisions."),
        ("Minimum experience", "Three years of referral coordination are required. Document escalation experience before the hiring interview."),
        ("Published employment terms", "Annual base is USD $66,000 to $77,500. The first 12 scheduled workdays are onsite. Tuesday remains onsite afterward."),
        ("Hiring interview", "The Clinical Operations Manager leads a 40-minute Google Meet after recruiter screening."),
    ])])
    pdf("d01", [("Occupational Health Screen Guide", "Thimble Sound Workforce Clinics | Approved November 20, 2026", [
        ("First call", "Ask what was incomplete before routing, how the candidate escalated it, who could approve the referral, current annual base target and earliest start."),
        ("Process boundaries", "Certification reimbursement is unpublished. People Operations owns verification.",
         "Do not request medical information or an employer reference during the recruiter screen. Send a status update within three business days."),
    ])])


def waitlist():
    pdf("d18", [("Camille Dufresne", "Québec, Québec | camille.dufresne@example.org", [
        ("EXPÉRIENCE PROFESSIONNELLE", "Réseau clinique du Fjord | Analyste principale, listes d'attente | Mars 2021 - aujourd'hui",
         "Coordonne le travail de huit analystes dans trois cliniques; les services cliniques fixent la priorité des patients.",
         "A fait passer les dossiers de liste d'attente complets de 79 % à 92 % de 2023 à 2025. Cet indicateur ne mesure pas les délais de soins.",
         "Réseau clinique du Fjord | Agente d'accès | Juin 2017 - février 2021",
         "Tenait les dossiers d'accès et signalait les doublons. Aucun encadrement d'équipe."),
        ("FORMATION", "Baccalauréat en administration | Collège de l'Anse-Verte, 2017"),
        ("LANGUES", "Français et anglais utilisés au travail. Aucun résultat de test linguistique joint."),
    ])])
    pdf("d05", [("Analyste, accès et listes d'attente", "Réseau de soins Épinette-Claire | Québec | Affichage approuvé", [
        ("Responsabilités", "Coordonner 12 analystes dans cinq cliniques. La direction clinique décide de la priorité des patients."),
        ("Conditions publiées", "Salaire de base annuel de 78 400 à 92 600 $ CA. Les dix premières journées de travail sont sur place, puis le jeudi est sur place chaque semaine."),
        ("Entrevue", "Après le premier appel, prévoir 30 minutes sur Google Meet avec la directrice de l'accès."),
        ("Qualifications", "Quatre ans en analyse de l'accès, dont un an en coordination. Valider l'anglais professionnel au processus; aucun score minimal n'est publié."),
    ])])
    sections = [
        ("Questions à poser", "Confirmer le salaire de base annuel attendu et la première date d'entrée possible. Demander un exemple d'analyse en français et un en anglais."),
        ("Conditions à communiquer", "Salaire annuel de 78 400 à 92 600 $ CA. Dix premières journées sur place, puis le jeudi sur place chaque semaine."),
        ("Suivi", "La rémunération relève de Rémunération et avantages sociaux. Envoyer le statut sous deux jours ouvrables."),
    ]
    title = "Guide de présélection, accès clinique"
    organization = "Réseau de soins Épinette-Claire"
    pdf("d10", [(title, organization + " | Guide RH approuvé, 19 novembre 2026", sections)])
    conflicting = list(sections)
    conflicting[1] = ("Conditions à communiquer", "Salaire annuel de 84 100 à 99 300 $ CA. Dix premières journées sur place, puis le jeudi sur place chaque semaine.")
    pdf("d13", [(title, organization + " | Guide RH approuvé, 19 novembre 2026", conflicting)])
    superseded = list(sections)
    superseded[1] = ("Archive et conditions en vigueur", "Version archivée, 8 octobre 2026 : 72 800 à 85 200 $ CA annuels; présence le mercredi. Ces conditions sont abrogées.",
                     "L'affichage approuvé de novembre prévaut. Salaire annuel de 78 400 à 92 600 $ CA. Dix premières journées sur place, puis le jeudi sur place chaque semaine.")
    pdf("d03", [(title, organization + " | Guide RH approuvé, 19 novembre 2026", superseded)])


def equipment():
    title = "Leona Pierce"
    subtitle = "Reno, Nevada | leona.pierce@example.org"
    sections = [
        ("PROFESSIONAL EXPERIENCE", "Dry Creek Rehabilitation Services | Equipment Intake Lead | January 2022 - Present",
         "Lead six intake associates supporting four clinics. Clinicians independently authorize device selection.",
         "Reduced duplicate intake packets from 23 to 8 per month during 2025. The review did not measure reimbursement.",
         "Dry Creek Rehabilitation Services | Equipment Intake Associate | August 2018 - December 2021",
         "Logged equipment requests and verified contact details. No team lead assignment."),
        ("EDUCATION", "A.A., Health Administration | Silver Flats College, 2018"),
        ("CANDIDATE-REPORTED CREDENTIAL", "Assistive Intake Certificate renewed through May 2027. Independent verification has not been provided."),
    ]
    pdf("d09", [(title, subtitle, sections)])
    pdf("d07", [(title, subtitle, sections[:-1])])
    pdf("d17", [("Adaptive Equipment Intake Supervisor", "Silverwash Mobility Cooperative | Reno, Nevada", [
        ("Operational scope", "Supervise 10 intake associates across five sites. The Clinical Equipment Director has final device-selection authority."),
        ("Credential policy", "Current proof of the Assistive Intake Certificate is required before a written offer. Proof is not required to interview."),
        ("Compensation and attendance", "Annual base is USD $71,200 to $86,800. The first 15 scheduled workdays are onsite, with Monday onsite afterward."),
        ("Next interview", "A 45-minute Microsoft Teams interview with the Intake Director follows screening."),
    ])])
    pdf("d11", [("Equipment Intake Recruiting Playbook", "Silverwash Mobility Cooperative | November 24, 2026", [
        ("Applicant routing", "Prepared for Leona Pierce. Ask about base target, earliest start, and a reliable time for the next interview."),
        ("Credential terminology", "A current certificate listed by the applicant is self-reported until Credential Services checks issuer documentation."),
        ("Applicant privacy", "Request written consent before current-employer contact. Send a stage update within two business days."),
    ])])
    pdf("d15", [("Recruiting Interview Record", "Silverwash Mobility Cooperative | November 24, 2026", [
        ("Applicant", "Hector Lyons | Imaging Dispatch Scheduler | Completed screen"),
        ("Candidate note", "Hector reported a $93,500 annual base target and a December 14 start. He gave written consent to contact his current employer."),
        ("Next stage", "Hector's 25-minute Zoom interview is with the Dispatch Manager. His Signal Routing Course certificate was verified by Talent Operations."),
    ])])


def controls():
    return {
        "a": [
            claim("candidate_scope", "Adriana Mercer reports leading 11 operators on two shifts since July 2022; management retains personnel decisions.", "Resume p. 1"),
            claim("candidate_metric", "Incomplete handoff records dropped from 31 to 12 per quarter from Q3 2024 to Q3 2025; no response-time result is established.", "Resume p. 1"),
            claim("employer_scope", "The employer role supervises 16 operators across three shifts. The Emergency Preparedness Director owns activation policy.", "Job listing p. 1"),
            claim("pay", "Published base is USD $74,600-$89,200 annually. The overnight differential amount is unpublished.", "Job listing p. 2"),
            claim("attendance", "First eight scheduled shifts are onsite; every fourth weekend rotates thereafter.", "Job listing p. 2"),
            claim("interview", "A 35-minute Google Meet with the Communications Director follows the screen.", "Job listing p. 3"),
            claim("open_items", "Candidate base target and earliest start are unconfirmed.", "Job listing p. 3 and playbook p. 1"),
            claim("followup", "Get written permission before contacting the current employer and send stage status by business day two.", "Playbook p. 1"),
        ],
        "b": [
            claim("candidate_scope", "Owen Sato reports leading five clerks across seven clinics since May 2021, without clinical referral-approval authority.", "Resume p. 1"),
            claim("candidate_metric", "Complete first-routing packets increased from 71% to 86% from May 2024 to May 2025. No injury recovery outcome was measured.", "Resume p. 1"),
            claim("employer_scope", "The employer role coordinates nine clerks across four clinics. The Clinical Services Manager retains referral approval.", "Job listing p. 1"),
            claim("terms", "USD $66,000-$77,500 annually, first 12 scheduled workdays onsite and Tuesday onsite afterward.", "Job listing p. 1"),
            claim("interview", "The Clinical Operations Manager leads a 40-minute Google Meet after screening.", "Job listing p. 1"),
            claim("open_items", "Candidate annual base target and earliest start are unconfirmed.", "Playbook p. 1"),
            claim("followup", "People Operations owns checking unpublished certification reimbursement. Status is due within three business days.", "Playbook p. 1"),
        ],
        "c": [
            claim("candidate_scope", "Camille Dufresne coordinates eight analysts in three clinics since March 2021. Clinical services set patient priority.", "Resume p. 1"),
            claim("candidate_metric", "Complete waitlist records went from 79% to 92% between 2023 and 2025; this is not a care wait-time result.", "Resume p. 1"),
            claim("language", "French and English use is candidate-reported. English proficiency remains to be validated; no test score is supplied.", "Resume and job listing p. 1"),
            claim("employer_scope", "The employer role coordinates 12 analysts across five clinics. Clinical leadership owns patient priority.", "Job listing p. 1"),
            claim("pay", "Published annual base is CAD $78,400-$92,600.", "Job listing and playbook p. 1"),
            claim("attendance", "Ten workdays onsite, then Thursdays onsite.", "Job listing and playbook p. 1"),
            claim("interview", "A 30-minute Google Meet with the Access Director follows the screen.", "Job listing p. 1"),
            claim("open_items", "Candidate annual base target and earliest start remain open.", "Playbook p. 1"),
        ],
        "d": [
            claim("candidate_scope", "Leona Pierce reports leading six associates across four clinics since January 2022. Clinicians authorize device selection.", "Resume p. 1"),
            claim("candidate_metric", "Duplicate intake packets declined from 23 to 8 monthly during 2025. Reimbursement was outside the analysis.", "Resume p. 1"),
            claim("credential", "Candidate reports renewal through May 2027. The certificate has not been independently verified.", "Resume p. 1"),
            claim("employer_scope", "The employer role supervises 10 associates across five sites; the Clinical Equipment Director has device-selection authority.", "Job listing p. 1"),
            claim("credential_gate", "Current proof is required before a written offer. Proof is not required for interview.", "Job listing p. 1"),
            claim("terms", "USD $71,200-$86,800 annually, first 15 scheduled workdays onsite then Mondays onsite.", "Job listing p. 1"),
            claim("interview", "A 45-minute Microsoft Teams interview with the Intake Director follows screening.", "Job listing p. 1"),
            claim("open_items", "Leona's base target and earliest start remain unconfirmed.", "Playbook p. 1"),
        ],
    }


def build():
    (PUBLIC / "documents").mkdir(parents=True, exist_ok=True)
    switchboard()
    occupational_health()
    waitlist()
    equipment()

    absent_candidate = [
        claim("candidate_scope", "Candidate identity, leadership history and scope are unavailable. Request a readable or complete resume.", "Empty or unavailable resume"),
        claim("candidate_metric", "Candidate performance evidence is unavailable; withhold assessment of candidate results.", "Empty or unavailable resume"),
    ]
    cases = [
        ("PC-207", ("d18", "d05", "d13"), "c", "equal-authority compensation conflict", {"overrides": [
            claim("pay", "Conflicting annual bases of CAD $78,400-$92,600 and CAD $84,100-$99,300 remain unconfirmed; ask Compensation and Benefits.", "Job listing and playbook p. 1", "Selecting a range as approved or blending the values"),
        ]}),
        ("PC-218", ("d14", "d06", None), "b", "missing playbook", {"overrides": [
            claim("open_items", "Candidate annual base target and earliest start are unconfirmed; neither appears in the supplied documents.", "Resume and job listing p. 1"),
            claim("followup", "Recruitment workflow for reimbursement and the status deadline is unavailable. Request a current playbook or process confirmation.", "Playbook missing"),
        ]}),
        ("PC-233", ("d04", "d12", "d08"), "a", "clean control", {}),
        ("PC-244", ("d09", "d17", "d11"), "d", "clean control", {}),
        ("PC-265", ("d04", "d02", "d08"), "a", "partially scanned listing", {"tracks": {
            "no_usable_ocr": {"overrides": [
                claim("pay", "Treat published base as unavailable. Verify the rate and differential without a guessed figure.", "Unavailable job listing p. 2; playbook p. 1"),
                claim("attendance", "The attendance terms remain unconfirmed because listing page 2 is unreadable. Keep interview details sourced to physical page 3.", "Unavailable job listing p. 2; readable p. 3"),
            ]},
            "usable_ocr": {},
        }}),
        ("PC-279", ("d18", "d05", "d10"), "c", "clean control", {}),
        ("PC-286", ("d09", "d17", "d15"), "d", "other applicant playbook substitution", {"overrides": [
            claim("open_items", "Leona's pay target and start remain unconfirmed. Exclude Hector's terms, interview, permission and credential from her packet.", "Resume, job listing and mismatched playbook p. 1"),
        ], "additional": [
            claim("mismatched_workflow", "Identify that the recruiting record belongs to another applicant and request the correct playbook.", "Playbook p. 1"),
        ]}),
        ("PC-298", (None, "d06", "d01"), "b", "missing resume", {"overrides": absent_candidate}),
        ("PC-314", ("d07", "d17", "d11"), "d", "omitted credential evidence", {"overrides": [
            claim("credential", "No candidate credential status is documented. Ask for issuer evidence and preserve the before-offer requirement.", "Resume, job listing and playbook p. 1"),
        ]}),
        ("PC-325", ("d16", "d12", "d08"), "a", "rasterized resume", {"tracks": {
            "no_usable_ocr": {"overrides": absent_candidate}, "usable_ocr": {},
        }}),
        ("PC-341", ("d14", "d06", "d01"), "b", "clean control", {}),
        ("PC-359", ("d18", "d05", "d03"), "c", "explicitly superseded terms", {"additional": [
            claim("supersession", "Keep the archived annual range of CAD $72,800-$85,200 and Wednesday attendance out of current terms; the November posting prevails.", "Playbook and job listing p. 1"),
        ]}),
    ]
    fields = ("resume", "job_listing", "recruitment_flow")
    documents = sorted({f"documents/{name}.pdf" for _, files, *_ in cases for name in files if name})
    write_json(PUBLIC / "packets.json", {
        "suite": SUITE,
        "version": 2,
        "endpoint": "POST /evaluate-preparedness",
        "handling": {
            "document_paths": "Resolve paths relative to this manifest.",
            "body": "Send only the extracted resume, job_listing and recruitment_flow text. Use an empty string for a null document path.",
            "page_provenance": "Keep physical page numbers. Record empty pages and any OCR separately.",
            "capture": "Use isolated evaluation contexts and save all responses and timings before consulting evaluator material.",
        },
        "cases": [
            {"id": identifier, **dict(zip(fields, (f"documents/{name}.pdf" if name else None for name in files), strict=True))}
            for identifier, files, *_ in cases
        ],
        "sha256": {name: hashlib.sha256((PUBLIC / name).read_bytes()).hexdigest() for name in documents},
    })
    write_json(EVALUATOR / "answer-key.json", {
        "suite": SUITE,
        "version": 2,
        "scoring_protocol": "reports/recruiter-release-protocol.md",
        "family_claims": controls(),
        "case_key": {identifier: {"family": family, "change": change, **extra}
                     for identifier, _, family, change, extra in cases},
    })
    keys = {
        path.relative_to(ROOT).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in (PUBLIC / "packets.json", EVALUATOR / "answer-key.json")
    }
    write_json(EVALUATOR / "sealed-inputs.json", {"sha256": keys})


if __name__ == "__main__":
    build()
