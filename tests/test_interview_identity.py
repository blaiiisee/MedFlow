from pathlib import Path

from pytest import mark

from medflow.models import CallContext
from medflow.preparedness import interview_identity


def identity(resume, listing):
    return interview_identity(CallContext(
        resume=resume, job_listing=listing, recruitment_flow="Candidate: Not This Person\nRole: Example"
    ))


def test_labeled_identity_and_separate_sources():
    assert identity("[Resume, page 1]\nCandidate\nMaya Reed\nEmployer: Old Clinic",
                    "Role: CRNA\nEmployer\nNY Hospital\n[Job Listing, page 2]\nRole: CRNA") == {
        "candidate_name": "Maya Reed", "job_title": "CRNA", "facility_name": "NY Hospital",
    }


def test_identity_from_standard_pdf_headings():
    assert identity("# CANDIDATE RÉSUMÉ SYNTHETIC SAMPLE\nMara Villanueva\nRecruiter | City\nmara@example.org",
                    "[Job Listing, page 1]\nREQUISITION HC-241\nRecruitment Associate\nHarbor Vale | Team") == {
        "candidate_name": "Mara Villanueva", "job_title": "Recruitment Associate", "facility_name": "Harbor Vale",
    }


def test_conflicting_and_missing_values():
    for resume, listing in [
        ("Name: A Lee\nName: B Lee", "Role: RN\nRole: CRNA\nFacility: One\nEmployer: Two"),
        ("[Resume, page 1]\n[No readable text on this page]", "Compensation\n$20/hour"),
        ("Work history\nOld Hospital", "[Job Listing, page 2]\nSchedule\nMonday | Tuesday"),
        ("Candidate: Not provided", "Job Title:\nEmployer:\nSchedule"),
        ("Candidate: N/A", "Role: TBD\nFacility: Unknown"),
    ]:
        assert identity(resume, listing) == dict.fromkeys(("candidate_name", "job_title", "facility_name"))


def test_berks_county_ocr_headers():
    assert identity(
        "[Resume, page 1]\nElena Marlowe, MSN, PMHNP-BC\nPsychiatric mental health nurse practitioner",
        "[Job Listing, page 1]\nNurse Practitioner\nBerks County, PA 19601 | Part-time | In person\n"
        "Position\nLevel is recruiting an experienced nurse practitioner for a client\n"
        "counseling center in Berks County.",
    ) == {"candidate_name": "Elena Marlowe", "job_title": "Nurse Practitioner", "facility_name": None}


@mark.parametrize(("resume", "expected"), [
    ("### **Mari\u0301a-José de la Cruz, MSN, PMHNP ‑ BC**", "María-José de la Cruz"),
    ("**Full Name**： Siobhán O’Neill, Jr., R.N., DNP", "Siobhán O’Neill Jr."),
    ("Renée St. James III FNP-C APRN", "Renée St. James III"),
    ("[Resume, page 1]\nNguyễn Thị Ánh ｜ Hà Nội, Việt Nam\nEducation", "Nguyễn Thị Ánh"),
    ("Name: 李明, BSN", "李明"),
    ("Candidate Name: Anh Do", "Anh Do"),
    ("Candidate Name: ANH DO", "ANH DO"),
    ("Noor Ali\nclinical program manager\nProfessional Experience", "Noor Ali"),
    ("Noor Ali\nClinical Program Manager\nProfessional Experience", "Noor Ali"),
    ("An Lee\n(610) 555-0100\nExperience", "An Lee"),
    ("NAME: ZOË O'NEILL\nCandidate: Zoë O’Neill, RN", "ZOË O'NEILL"),
    ("[Resume, page 1]\nName:\n[Resume, page 2]\nFull Name: Dana Brown", "Dana Brown"),
    ("[Resume, page 1]\nName:\n[Resume, page 2]\nDana Brown, RN", None),
    ("[Resume, page 1]\n[No readable text on this page]\n[Resume, page 2]\nDana Brown, RN", None),
    ("Jane Roe\nExperience", None),
    ("Professional Summary\njo@example.org", None),
    ("Name: Contact Details", None),
    ("Candidate: West Valley University", None),
    ("Name: Jane Roe and Dana Brown", None),
    ("Dana Brown, RN\nJane Roe, MSN", None),
    ("Dana Brown\nJane Roe\n555-111-0123", None),
    ("Dana Brown, RN\nCandidate: Jane Roe", None),
    ("Dana Brown, RN\nCandidate: [Not provided]", None),
])
def test_resume_name_evidence(resume, expected):
    assert identity(resume, "")["candidate_name"] == expected


@mark.parametrize(("listing", "expected"), [
    ("# **Nurse Practitioner**", "Nurse Practitioner"),
    ("[Job Listing, page 1]\n## Job Posting\nRequisition: 152\n**Job Title**： Nurse Practitioner", "Nurse Practitioner"),
    ("## Position\n\t**Care Coordinator**", "Care Coordinator"),
    ("Role — CRNA", "CRNA"),
    ("Recruiter II", "Recruiter II"),
    ("Nurse Practitioner\nPosition: The role provides evening coverage", "Nurse Practitioner"),
    ("Nurse Practitioner\nPosition\nOverview of the service", "Nurse Practitioner"),
    ("Nurse Practitioner\nRole\nClinical Manager", "Nurse Practitioner"),
    ("Nurse Practitioner\nJob title: Clinical Manager", None),
    ("Job Title: Director of Nursing Services", "Director of Nursing Services"),
    ("Job Title: Emergency Medicine PA", "Emergency Medicine PA"),
    ("Position: Berks County, PA 19601", None),
    ("Position: Full-time", None),
    ("Position\nThis is a clinical leadership opportunity", None),
    ("Position\nOverview of the service", None),
    ("Job Title:\n[Job Listing, page 2]\nNurse Practitioner", None),
    ("[Job Listing, page 1]\n[No readable text on this page]\n[Job Listing, page 2]\nRole: CRNA", "CRNA"),
    ("Nurse Practitioner\nJob Title: (Not specified)", None),
])
def test_listing_title_evidence(listing, expected):
    assert identity("Current role: Physical Therapist", listing)["job_title"] == expected


@mark.parametrize(("listing", "expected"), [
    ("Scheduler ｜ Suncrest Valley Health", "Suncrest Valley Health"),
    ("Scheduler | Reading, PA | Suncrest Valley Health", "Suncrest Valley Health"),
    ("Scheduler\nSuncrest Valley Health", "Suncrest Valley Health"),
    ("Job Title: Scheduler\nSuncrest Valley Health | Team", "Suncrest Valley Health"),
    ("Scheduler\nHarbor Vale | Admissions Team", "Harbor Vale"),
    ("Scheduler\nReading | Part-time | In person", None),
    ("Scheduler\nReading, Pennsylvania | Team", None),
    ("Scheduler\nBerks County, PA 19601 | Part-time | In person", None),
    ("Scheduler\nFacility: Albany, NY", None),
    ("Scheduler\nFacility: Chicago IL", None),
    ("Scheduler\nFacility: Reading\nWork Location: Reading", None),
    ("Scheduler\nEmployer: 72 West Avenue", None),
    ("Scheduler\nEmployer: Hybrid", None),
    ("Scheduler\nFacility: In person", None),
    ("Scheduler\nEmployer: Part-time", None),
    ("Scheduler\nFacility: a client counseling center", None),
    ("Scheduler\nEmployer: Harbor Medical Group, Inc.", "Harbor Medical Group, Inc."),
    ("Scheduler | Bridge Staffing\nPosted by: Bridge Staffing", None),
    ("Scheduler | Bridge Staffing\nPosted by\nBridge Staffing", None),
    ("Scheduler | Bridge Staffing\nBridge Staffing is recruiting for a client in Reading.", None),
    ("Scheduler\nCompany: Bridge Staffing, Inc.\nPosted by Bridge Staffing, Inc.", None),
    ("Scheduler | Bridge Staffing\nRecruiting Agency: Bridge Staffing\n"
     "Hiring Facility: Suncrest Valley Health", "Suncrest Valley Health"),
    ("Scheduler | Suncrest Valley Health\nAcme is recruiting on behalf of Suncrest Valley Health.", "Suncrest Valley Health"),
    ("Scheduler | Suncrest Valley Health\nHiring Facility: Confidential client", None),
    ("Scheduler | Suncrest Valley Health\nEmployer: Newbridge Clinic", None),
])
def test_listing_facility_evidence(listing, expected):
    assert identity("Candidate: An Lee\nEmployer: Old Clinic", listing)["facility_name"] == expected


def test_identity_from_existing_synthetic_packet():
    packet = (Path(__file__).parent / "fixtures" / "inputs" / "recruiter-live-resilience"
              / "blind-v1" / "pediatric-referral-routing")
    assert identity(
        (packet / "resume.txt").read_text(encoding="utf-8"),
        (packet / "job-listing.txt").read_text(encoding="utf-8"),
    ) == {
        "candidate_name": "Jordan Wells",
        "job_title": "Pediatric Referral Routing Manager",
        "facility_name": "Silver Creek Children's Network",
    }
