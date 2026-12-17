from pathlib import Path

from pypdf import PdfReader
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


def test_identity_from_public_resume_pdf():
    path = Path(__file__).parents[1] / "public" / "resume-sample.pdf"
    resume = PdfReader(path).pages[0].extract_text()
    listing = "[Job Listing, page 1]\nREQUISITION HC-241\nHealthcare Recruitment Associate\n" \
              "Harbor Vale Clinician Placement | Permanent Placement team"
    assert identity(resume, listing) == {
        "candidate_name": "Mara Villanueva", "job_title": "Healthcare Recruitment Associate",
        "facility_name": "Harbor Vale Clinician Placement",
    }


@mark.parametrize(("resume", "expected"), [
    ("[Resume, page 1]\nMara Villanueva\nHealthcare Recruiter | Mandaluyong City, Philippines\n"
     "mara.villanueva@example.com", "Mara Villanueva"),
    ("1\nUniversity of Pennsylvania School of Nursing\nCurriculum Vitae\nApril 17, 2025\n"
     "DANA M. HART PHD, CRNP, PMHNP-BC", "Dana M. Hart"),
    ("Taylor W. Reed\nDNP, CRNP, PMHNP-BC, CARN-AP\nEducation", "Taylor W. Reed"),
    ("Curriculum Vitae\nAnika S. Roy, PhD, XYZ-Q", "Anika S. Roy"),
    ("Luca DeRosa (they/them), DNP, QHMP", "Luca DeRosa"),
    ("Mina Park, QHMP, MSN (she/her/hers)", "Mina Park"),
    ("Nell Reed, PhD Candidate, BA, RN, QP-C", "Nell Reed"),
    ("West Bay Clinic, RN, XYZ-Q", None),
    ("Morgan Hill, CA", None),
    ("Cara Lynn, RN, QP-X\nAmira Cole, DNP", None),
    ("University of Example\nSchool of Medicine\nCurriculum Vitae\nAugust 2024\n"
     'DANA "DEE" HALL, EdD, MS, RD', "Dana “Dee” Hall"),
    ("Riley Morgan, PhD MBA", "Riley Morgan"),
    ("Robin Jones, DNP, MA, RN March 2025", "Robin Jones"),
    ("Dr. Rene’ L. Chen, DNP, RN (Dr. R. L. Chen)", "Rene’ L. Chen"),
    ("Dr. Avery Chen, DNP (Dr. B. Jones)", None),
    ("Tara May PhD, RN, QH-A\nOffice Address", "Tara May"),
    ("Samira Reyes Senior Software Engineer | Boston, MA", "Samira Reyes"),
    ("Noel Grant Industrial Designer | Chicago, IL", "Noel Grant"),
    ("Industrial Designer | Chicago, IL", None),
    ("Mira McBrideWeb Developer | Portland, OR", "Mira McBride"),
    ("Dara Wong\nSenior Talent Acquisition Partner | Denver, CO", "Dara Wong"),
    ("Yasmin Da Costa\nMedical Billing Specialist | yasmin@example.org", "Yasmin Da Costa"),
    ("Celina Ong\nQuezon City  |  celina.ong@example.com\nPROFESSIONAL EXPERIENCE", "Celina Ong"),
    ("Salt Lake City | contact@example.com", None),
    ("Adrian Rose\nRecruiter\nadrian.rose@example.org", "Adrian Rose"),
    ("Physical Therapist | Kia Nguyen | kia.nguyen@example.org", "Kia Nguyen"),
    ("Clinical Director | East Boston | contact@example.org", None),
    ("Maya Patel completed Records Fundamentals training. The résumé lists no certificate.", "Maya Patel"),
    ("Vic Lee earned a nursing degree in 2019.", "Vic Lee"),
    ("Supervisor Sam Dale completed safety training.", None),
    ("Reference\nSasha Lin | sasha.lin@example.com", None),
    ("Kai Lewis\nClinical Research Associate\nClinical Experience", "Kai Lewis"),
    ("Mei Baker\nBusiness Development Executive | Calgary, AB", "Mei Baker"),
    ("Andre Nurse\nRegistered Nurse | Boise, ID", "Andre Nurse"),
    ("Name: Helen Dean | 212-555-0137\nRecruiter: John Howard", "Helen Dean"),
    ("Dani Park RN\nReferences:\nName: James Kelly", "Dani Park"),
    ("Renée\nO’Malley\nrenee.omalley@example.com", "Renée O’Malley"),
    ("Name: Ana María Pérez, BSN | Miami, FL", "Ana María Pérez"),
    ("CAMERON TRAN Medical Billing Specialist | Portland, OR\ncam.tran@example.org", "Cameron Tran"),
    ("Candidate Name： Asher Green ｜ Denver, CO", "Asher Green"),
    ("Clinical Research Associate | Tampa, FL\nExperience", None),
    ("Professional References\nName: Aaron West", None),
    ("Previous Supervisor:\nName: Nora Holmes", None),
    ("Jen Collins\nKara Shaw | Detroit, MI\njen.collins@example.org", None),
    ("Full Name: Margo Lane\nCandidate: Lucy Moore", None),
    ("Old City Hospital\nRegistered Nurse | Boston, MA", None),
    ("Healthcare Recruiter | Portland, OR\nfirst.last@example.org", None),
])
def test_candidate_identity_evidence(resume, expected):
    assert identity(resume, "Recruiter: Leo Pierce")["candidate_name"] == expected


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
    ("Candidate Name: ANH DO", "Anh Do"),
    ("Noor Ali\nclinical program manager\nProfessional Experience", "Noor Ali"),
    ("Noor Ali\nClinical Program Manager\nProfessional Experience", "Noor Ali"),
    ("An Lee\n(610) 555-0100\nExperience", "An Lee"),
    ("NAME: ZOË O'NEILL\nCandidate: Zoë O’Neill, RN", "Zoë O'Neill"),
    ("[Resume, page 1]\nName:\n[Resume, page 2]\nFull Name: Dana Brown", "Dana Brown"),
    ("[Resume, page 1]\nName:\n[Resume, page 2]\nDana Brown, RN", None),
    ("[Resume, page 1]\n[No readable text on this page]\n[Resume, page 2]\nDana Brown, RN", None),
    ("Jane Roe\nExperience", None),
    ("Nora Salcedo, MHA, CRCR\nPROFESSIONAL EXPERIENCE", "Nora Salcedo"),
    ("Maya Ellison, MSN, RN, NEA-BC", "Maya Ellison"),
    ("Ana María Pérez III, M.H.A., NE – BC", "Ana María Pérez III"),
    ("CV-208 / CANDIDATE RESUME\nRafael de Vera\nCredentialing associate / May 2023 to present",
     "Rafael de Vera"),
    ("Lina Mercado\nPatient access associate / March 2023 to present", "Lina Mercado"),
    ("Ava Lang\nProgram coordinator | 2021/04 – Present", "Ava Lang"),
    ("Ava Lang\nProgram coordinator / pending", None),
    ("Ava Lang\n[Resume, page 2]\nProgram coordinator / May 2023 to present", None),
    ("Oak Regional Hospital\nProgram coordinator / May 2023 to present", None),
    ("Ava Lang\nProgram coordinator / May 2023 to present\nName: Cara Hill", None),
    ("[Resume, page 1]\nDelia Shah\nProfessional Experience\nGrey Alder Infusion Network\n"
     "Prior Authorization Workflow Supervisor | 2020/09 - Present", "Delia Shah"),
    ("Ana Silva\nWork History:\nWest Valley Clinic\nCoordinator | May 2021 – Present", "Ana Silva"),
    ("Ana Silva\nProfessional Experience\nWest Valley Clinic\n[Resume, page 2]\n"
     "Coordinator | May 2021 – Present", None),
    ("North Hill Alliance\nProfessional Experience\nWest Valley Clinic\nCoordinator | May 2021 – Present", None),
    ("Ana Silva\nProfessional Experience\nAnother Person\nCoordinator | May 2021 – Present", None),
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
    ("Job Title: Director of Pharmacy", "Director of Pharmacy"),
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
    ("Rehabilitation Transport Dispatch Director | Valley Cedar Rehabilitation", "Valley Cedar Rehabilitation"),
    ("Clinical Education Logistics Manager | Seabrook Training Collaborative", "Seabrook Training Collaborative"),
    ("Medication Access Queue Manager | Southbridge Access Support", "Southbridge Access Support"),
    ("Care Lead\nBeacon Home Care | Portland, Maine", "Beacon Home Care"),
    ("Manager | RIDGEVIEW DIAGNOSTICS | Full-time", "RIDGEVIEW DIAGNOSTICS"),
    ("Scheduler | Patient Support", None),
    ("Technician | Physical Therapy", None),
    ("Director of Rehabilitation\nRemote", None),
    ("Scheduler | Valley Cedar Rehabilitation\nPosted by: Valley Cedar Rehabilitation", None),
    ("Scheduler | Pine Rehab\nFacility: River Imaging", None),
    ("Imaging Access Center Manager\nCopper Finch Diagnostic Alliance | Tucson, Arizona",
     "Copper Finch Diagnostic Alliance"),
    ("Coding Operations Quality Supervisor\nMossbank Outpatient Cooperative | Toledo, Ohio",
     "Mossbank Outpatient Cooperative"),
    ("Scheduler | Valley Alliance\nPosted by: Valley Alliance", None),
    ("Scheduler | Cooperative", None),
    ("Pharmacy Revenue Integrity Team Lead\nPale Birch Specialty Pharmacy | Omaha, Nebraska",
     "Pale Birch Specialty Pharmacy"),
    ("Technician | Pine Street Pharmacy", "Pine Street Pharmacy"),
    ("Technician | Specialty Pharmacy", None),
    ("Technician\nFacility: Pharmacy", None),
    ("Technician | Pine Street Pharmacy\nPosted by: Pine Street Pharmacy", None),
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


@mark.parametrize(("listing", "title", "facility"), [
    ("CV-208 / CEDAR VALE MEDICAL STAFFING\nCredentialing Operations Specialist\nRole scope",
     "Credentialing Operations Specialist", "CEDAR VALE MEDICAL STAFFING"),
    ("NJ-NC-214 / HARBOR FEN SURGERY PAVILION\nCertified Registered Nurse Anesthetist\n"
     "Edison, New Jersey | Full-time | Ambulatory surgery",
     "Certified Registered Nurse Anesthetist", "HARBOR FEN SURGERY PAVILION"),
    ("ALDER PEAK HEALTH NETWORK RC-CO-274\nJob Listing / Aurora, Colorado\n"
     "Regional Director, Revenue Cycle\nOperations", "Regional Director, Revenue Cycle Operations",
     "ALDER PEAK HEALTH NETWORK"),
    ("CANDIDATE-FACING JOB LISTING ND-NJ-417\nNursing Director, Adult Inpatient Services\n"
     "Northglass Regional Medical Center | Morristown, New Jersey | ND-NJ-417",
     "Nursing Director, Adult Inpatient Services", "Northglass Regional Medical Center"),
    ("Senior Manager, Clinical Staffing Operations\nRole, operating scope and decisions",
     "Senior Manager, Clinical Staffing Operations", None),
    ("ALDER PEAK HEALTH NETWORK\nRegional Director, Revenue Cycle Operations\nRole, scope and authority",
     "Regional Director, Revenue Cycle Operations", "ALDER PEAK HEALTH NETWORK"),
    ("Scheduling Lead\nRiver Valley Health Authority", "Scheduling Lead", "River Valley Health Authority"),
    ("Director,\nClinical Operations\nPosition\nWe are hiring.", "Director, Clinical Operations", None),
    ("XY–321 | Elm Hospital\nScheduling Lead\nEmployer: Oak Health", "Scheduling Lead", None),
    ("XY-321 / Elm Staffing\nScheduling Lead\nPosted by: Elm Staffing", "Scheduling Lead", None),
    ("Elm Hospital\nScheduling Lead\nEmployer: Confidential", "Scheduling Lead", None),
])
def test_listing_mastheads_and_department_titles(listing, title, facility):
    assert identity("", listing) == {"candidate_name": None, "job_title": title, "facility_name": facility}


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
