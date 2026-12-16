"""Fixed synthetic name holdout. Run before and after on the same input manifest."""
import argparse
import hashlib
import json
import math
import random
import unicodedata
from itertools import product
from pathlib import Path

from medflow.models import CallContext
from medflow.preparedness import interview_identity

LISTING = "Job Title: Screening Coordinator\nEmployer: Oak Valley Hospital"
FIRST = """Ada Adela Amara Amir Anika Aria Arlo Asha Aubrey Basil Bella Benny Blake Brett Brian Caleb Cara
Carmen Celeste Charlie Chester Clara Cleo Dante Darryl Dean Devon Diana Drew Eden Elisa Eliza Ellis Emmett
Eric Estelle Ethan Eva Evelyn Farah Felix Finn Gabriel Gavin Gemma Grace Hana Hazel Hugo Ines Isaac Ivy Jade
James Jamie Jasper Jaya Jesse Jin Jonah Joy Jude Kara Karim Kayla Kian Lara Leo Liam Lilian Lily Luca
Luke Mae Malik Marcus Marie Mateo Max Mia Mira Naomi Neil Nico Niko Noah Nina Omar Opal Pablo Paige Paul
Priya Rafael Raquel Ravi Rhea Riley Robin Rosa Ruby Sam Sarah Sean Simon Stella Tariq Tess Toby Victor Zara"""
LAST = """Abbott Adams Ahmed Ali Allen Andrews Armstrong Baker Banks Barnes Barrett Bell Bennett Brooks Brown
Carter Chan Chang Chen Clark Cohen Cooper Cruz Davis Diaz Edwards Ellis Flores Ford Foster Garcia Gomez Grant
Gray Gupta Harris Hayes Hill Hughes Jackson James Jordan Khan King Klein Lee Lewis Lopez Miller Moore Morgan
Morris Murphy Nguyen Patel Perry Phillips Powell Ramirez Reyes Rivera Roberts Robinson Rogers Ross Ruiz
Scott Shah Silva Singh Smith Stone Taylor Thomas Torres Tran Walker Ward Watson White Wilson Wright Wu"""
ROLES = ["Healthcare Recruiter", "Medical Billing Specialist", "Talent Acquisition Partner",
         "Business Development Representative", "Patient Access Coordinator", "Registered Nurse",
         "Clinical Research Associate", "Revenue Cycle Analyst", "Administrative Assistant",
         "Nurse Practitioner", "Regional Sales Director", "Physician Assistant", "Staff Accountant",
         "Insurance Verification Specialist", "Radiology Technician", "Client Relations Officer"]
GROUPS = {
    "standard": (500, ["{n}\n{e}", "Candidate: {n}", "Full Name\n{n}\nExperience", "{n}\n{p}\nEducation"]),
    "subtitle": (750, ["{n}\n{r} | {p}\n{e}", "{n}\n{r}\nProfessional Summary",
                        "{n}\n{r} | {e}", "{n}\n{r}\n{p}\n{e}"]),
    "contact": (500, ["{n} | {e}", "{n} | {p}\n{r}", "{n}\n{p} | {e}", "{n}\n(303) 555-0123"]),
    "credentials": (500, ["{n}, MSN, RN", "{n} DNP APRN\n{r}", "{n}, MHA, CRCR\n{p}",
                          "{n}, MD\n{r} | {p}", "{n}, PA-C\n{e}"]),
    "international": (750, ["{n}\n{e}", "{n} | {p}", "Full name: {n}\n{r}", "{n}, BSN\n{p}"]),
    "ocr": (750, ["# **{n}**\n{r} ｜ {p}", "Candidate Name： {n} ¦ {e}",
                  "{n}  {r} | {p}\n{e}", "{n} {e}\n{p}", "{n}\n{r}  {p}\n{e}",
                  "CANDIDATE RESUME\n{n}\n{r}\n{e}"]),
    "distractors": (500, ["{n}\n{p}\nReferences\nName: Morgan Sample",
                          "{n}\n{e}\nRecruiter: Gail West", "{n}\n{e}\nPrevious Supervisor: Rosa Lim",
                          "{n}\n{p}\nExperience\nGray River Hospital\nManager: Lynn Cox"]),
    "unconventional": (500, ["{r}\n{n} | {e}", "{e}\n{n}\n{r}\nExperience", "{n} | {r} | {e}",
                             "CV\n{n}\n{r} / May 2020 to present", "{n}\n{r}\nSkills"]),
    "ambiguous": (250, ["{r} | {p}\nExperience", "Name: {n}\nCandidate: Gail West",
                        "{n}, MD\nMina Lane, RN", "References\nName: Robin Hall",
                        "{n}\nMorgan Howard\n{e}"]),
}


def cases():
    rng = random.Random(20418)
    pairs = list(product(FIRST.split(), LAST.split()))
    rng.shuffle(pairs)
    seen = set()
    for group, (count, templates) in GROUPS.items():
        for i in range(count):
            given, family = pairs.pop()
            name = given + " " + family
            if group == "international":
                form = ["María-José {} de la {}", "Siobhán {} O’{}", "{} van der {}",
                        "Nguyễn {} {}", "Renée {} {}-Haddad", "Łukasz {} {}", "{} da Silva {}", "Zoë {} {}"][i % 8]
                name = form.format(given, family)
            if group == "credentials" and i % 3 == 0:
                name += " Jr."
            if group == "standard" and i % 5 == 0:
                name = given + " M. " + family
            if i % 7 == 0:
                name = name.upper()
            assert name.casefold() not in seen
            seen.add(name.casefold())
            email = f"{given}.{family}@example.org".lower()
            place = rng.choice(["Detroit, MI", "Miami, Florida", "Manila, Philippines", "Calgary, AB"])
            template = templates[i % len(templates)]
            resume = template.format(n=name, r=rng.choice(ROLES), e=email, p=place)
            yield dict(id=f"{group}-{i}", group=group, resume=resume,
                       expected=None if group == "ambiguous" else name)


def holdout():
    """Additional layout families kept apart from the original stress suite."""
    given = """Agnes Alina Amelie Benedict Bryan Carmen Cecil Charlene Diana Emil Estella Fabian Gianna
               Gwen Hajar Imani Ivan Karla Keith Leon Malika Mateo Nadia Naomi Ophelia Raj Ruth Sienna Theo Valeria"""
    family = """Aldridge Baldwin Bello Bhatt Bishop Boone Calder Chandra Clayton Costa Daniels Decker Dubois
                Emerson Espinoza Fernandez Franklin Gallagher Gardner Gilbert Hardy Hoffman Ibarra Johnson
                Joseph Kaplan Lawson Lombardi Manning Menon Navarro Ortega Ramsey Rosen Sullivan Townsend
                Vargas Walsh Yang Zimmerman"""
    formats = [
        "## Curriculum Vitae\n**{n}, DPT**\nOutpatient Physical Therapist\n{e}",
        "Candidate Name — {n} | {e} | 202-555-0188\nSummary",
        "{n}\nPatient Care Technician | Austin, TX | 512-555-0172\n{e}",
        "{n}\nPhiladelphia, Pennsylvania | (215) 555-0127\nLicenses",
        "**{n}**\nExecutive Assistant | {e}\nReferences available upon request",
        "Full Name：\n{n}, R.N.\nClinical Education\n{e}",
        "{n} • {e} | 303-555-0177\nExperience",
        "[Resume, page 1]\n{n} | 617-555-0156\nProfessional Experience\nSupervisor: Kate West",
        "CV\n{n}, LCSW\nBehavioral Health Specialist | San Jose, CA",
        "### {n} ｜ Honolulu, HI ｜ {e}\nRecruiter: Jordan Lin",
        "{e}\n{n}\nInsurance Claims Analyst\nCareer Summary",
        "{n}\nLead Account Executive | Chicago, IL\nPrior employer: East City Hospital",
    ]
    rng = random.Random(872)
    combinations = list(product(given.split(), family.split()))
    rng.shuffle(combinations)
    for i, (first, last) in enumerate(combinations):
        name = first + " " + last
        if i % 5 == 0:
            name = first + " A. " + last
        layout = i % len(formats)
        resume = formats[layout].format(n=name, e=f"{first[0]}{last}@example.net".lower())
        yield dict(id=f"holdout-{i}", group=f"layout-{layout}", expected=name, resume=resume)


def normalized(name):
    if name is not None:
        return " ".join(unicodedata.normalize("NFC", name).casefold().split())


def lower_bound(k, n):
    """One-sided exact 95% binomial lower bound by inversion of the upper tail."""
    if not k:
        return 0
    low, high = 0., k / n
    for _ in range(48):
        p = (low + high) / 2
        tail = math.fsum(math.exp(math.lgamma(n+1)-math.lgamma(i+1)-math.lgamma(n-i+1)
                                  + i*math.log(p) + (n-i)*math.log1p(-p)) for i in range(k, n+1))
        if tail < .05:
            low = p
        else:
            high = p
    return low


def score(rows):
    n = len(rows)
    k = sum(row["correct"] for row in rows)
    return dict(n=n, correct=k, accuracy=k/n if n else None, lower95=lower_bound(k, n) if n else None)


def measure(case):
    context = CallContext(resume=case["resume"], job_listing=case.get("listing", LISTING),
                          recruitment_flow="Candidate: Training Example")
    identity = interview_identity(context)
    return dict(case, **identity, correct=normalized(identity["candidate_name"]) == normalized(case["expected"]))


def run(output, baseline, reserved):
    manifest = list(holdout() if reserved else cases())
    digest = hashlib.sha256(json.dumps(manifest).encode()).hexdigest()
    rows = list(map(measure, manifest))
    groups = dict.fromkeys(row["group"] for row in rows)
    report = dict(manifest=digest, groups={g: score([r for r in rows if r["group"] == g]) for g in groups},
                  known=score([r for r in rows if r["expected"]]))
    if baseline:
        old = json.loads(baseline.read_bytes())
        assert old["manifest"] == digest
        report["regressions"] = [b["id"] for a,b in zip(old["rows"], rows, strict=True)
                                 if (a["correct"] and not b["correct"]) or
                                 any(a[key] != b[key] for key in ("job_title", "facility_name"))]
    print(json.dumps(report, indent=2))
    output.write_text(json.dumps(dict(report, rows=rows)), encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--holdout", action="store_true")
    args = parser.parse_args()
    run(args.output, args.baseline, args.holdout)
