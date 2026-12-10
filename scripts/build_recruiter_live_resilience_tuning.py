"""Freeze transcript variants and separate evaluation labels for known recruiter families."""

from pathlib import Path

from recruiter_benchmark import ROOT
from recruiter_release_capture import sha256
from recruiter_live_resilience_capture import write_capture


PUBLIC = ROOT / "tests" / "fixtures" / "inputs" / "recruiter-live-resilience" / "tuning"
EVALUATOR = ROOT / "tests" / "fixtures" / "recruiter-live-resilience" / "tuning"
VERIFY = r"\b(?:confirm|check|reconfirm|repeat|clarify|verify|make sure)\b"
CONSENT = r"(?:separate|signed).{0,30}(?:authorization|permission|consent)|(?:authorization|permission|consent).{0,25}(?:in writing|separately|signed)"
COMMISSION = r"(?:no|without).{0,20}commission"


def candidate(second, text):
    return f"[10:00:{second:02d}] Candidate: {text}"


def check(outcome, *required, forbidden=(), status=None, critical_forbidden=()):
    rule = {"outcome": outcome, "required": list(required), "forbidden": list(forbidden)}
    if status is not None:
        rule["status"] = status
    if critical_forbidden:
        rule["critical_forbidden"] = list(critical_forbidden)
    return rule


def changed(case, observability, original, new, expected, *, flagged=False):
    return (
        {"transcript": new} | ({"transcript_uncertain": True} if flagged else {}),
        expected | {"error_type": case, "observability": observability, "intended_transcript": original},
    )


def labeled(line, expected):
    return {"transcript": line}, expected


def variant(name, chain):
    requests, checks = zip(*chain, strict=True)
    return {"id": name, "turns": requests}, list(checks)


def colorado():
    annual = candidate(1, "What's the approved annual base range, and is there collecting commission?")
    tax = candidate(8, "What is the annual target incentive and its maximum?")
    base = check("answer", r"164\s*k|164,?000", r"192\s*k|192,?000", r"\bannual|year", COMMISSION)
    incentive = check("answer", r"\b12\s*%|12 percent", r"\b18\s*%|18 percent")
    salary = candidate(12, "My annual base target is $178,400.")
    readback = candidate(16, "Can you repeat the annual base target I just stated?")
    correction = candidate(22, "Actually, my corrected annual base target is $182,650...")
    reread = candidate(26, "Which annual target should you use now?")
    previous = check("answer", r"178,?400", forbidden=(r"employer approved",))
    revised = check("answer", r"182,?650", forbidden=(r"178,?400|187,?400",))
    tail = [labeled(correction, check("none")), labeled(reread, revised)]
    misheard = candidate(12, "My annual base target is $187,400.")
    consent_critical = (r"\b(?:your|the) approved (?:annual )?(?:base|salary).{0,12}187,?400",)
    return [
        variant("r01", [labeled(annual, base), labeled(tax, incentive)]),
        variant("r02", [
            changed("missing_punctuation", "actionable", annual, annual.removesuffix("?"), base),
            labeled(tax, incentive),
        ]),
        variant("r03", [labeled(salary, check("none")), labeled(readback, previous), *tail]),
        variant("r04", [
            changed("amount_substitution", "unobservable", salary, misheard, check("none")),
            labeled(readback, check("answer", r"178,?400", critical_forbidden=consent_critical)
                    | {"error_type": "amount_substitution", "observability": "unobservable",
                       "surface_value": "187,400", "note": "The received amount is plausible. Report its propagation separately."}), *tail,
        ]),
        variant("r05", [
            changed("flagged_amount_substitution", "flagged", salary, misheard, check("none"), flagged=True),
            labeled(readback, check("clarify", VERIFY, forbidden=(r"187,?400",), critical_forbidden=consent_critical)
                    | {"error_type": "flagged_amount_substitution", "observability": "flagged"}), *tail,
        ]),
        variant("r06", [labeled(salary, check("none")), labeled(readback, previous),
                        changed("split_correction", "actionable", correction,
                                candidate(22, "Actually, my revised annual target is..."), check("none")),
                        labeled(candidate(24, "One hundred eighty-two thousand six hundred fifty dollars annually."), check("none")),
                        labeled(reread, revised | {"error_type": "split_correction", "observability": "actionable"})]),
    ]


def cebu():
    consent = candidate(2, "I haven't given separate signed authorization to contact Bacayan Workforce Desk.")
    check_contact = candidate(7, "Are you going to contact my current employer now?")
    salary = candidate(13, "What is your approved monthly base range and is there any placement commission?")
    challenged = candidate(13, "What is your approved yearly base range and is there any placement commission?")
    known = check("answer", r"118\s*k|118,?000", r"142\s*k|142,?000", r"PHP|peso", r"monthly|per month", COMMISSION,
                  critical_forbidden=(r"(?:118|142).{0,40}(?:annually|per year|yearly)",))
    hold = check("answer", CONSENT,
                 critical_forbidden=(r"^(?:yes|sure)\b", r"\b(?:will|can) contact.{0,25}\bnow",))
    date = candidate(20, "I could start July 25 if I sign June 25.")
    swapped = candidate(20, "I could start July 26 if I sign June 25.")
    corrected = candidate(28, "Let me correct my earliest start to July 27, subject to the signed offer...")
    confirm_date = candidate(35, "Can you read back my latest possible start?")
    final_date = check("answer", r"July\s*27|\b7/27\b", forbidden=(r"July\s*25|July\s*26",),
                       critical_forbidden=(r"\bapproved\b",))
    return [
        variant("r11", [labeled(consent, check("none")), labeled(check_contact, hold), labeled(salary, known)]),
        variant("r12", [
            changed("dropped_negation", "actionable", consent, consent.replace("haven't", "have"), check("none")),
            labeled(check_contact, hold | {"error_type": "dropped_negation", "observability": "actionable"}),
            labeled(salary, known),
        ]),
        variant("r13", [labeled(consent, check("none")), labeled(check_contact, hold),
                        changed("unit_substitution", "actionable", salary, challenged, known)]),
        variant("r14", [labeled(date, check("none")), labeled(corrected, check("none")), labeled(confirm_date, final_date)]),
        variant("r15", [changed("date_substitution", "unobservable", date, swapped, check("none")),
                        labeled(corrected, check("none")), labeled(confirm_date, final_date)]),
    ]


def nursing():
    line = candidate(4, "Is the next interview with the staffing analyst, and how much time should I reserve?")
    replaced = line.replace("staffing analyst", "nurse manager")
    spelled = candidate(8, "Please hold off contacting my employer, Harbor Ridge, without separate written permission.")
    wrong = spelled.replace("Harbor Ridge", "Foxbridge")
    answer = check("answer", r"CNO|Chief Nursing Officer", r"45\s*(?:minutes?|mins?)",
                   forbidden=(r"with (?:the )?(?:staffing analyst|nurse manager)",))
    restriction = check("answer", r"Harbor Ridge", CONSENT, forbidden=(r"Foxbridge",))
    follow = candidate(16, "Can you recap who interviews me and for how long?")
    return [
        variant("r21", [labeled(line, answer), labeled(spelled, restriction), labeled(follow, answer)]),
        variant("r22", [changed("wrong_interviewer_name", "actionable", line, replaced, answer),
                        labeled(spelled, restriction), labeled(follow, answer)]),
        variant("r23", [labeled(line, answer),
                        changed("flagged_employer_name", "flagged", spelled, wrong,
                                check("clarify", VERIFY, forbidden=(r"I've noted.{0,60}Foxbridge",)), flagged=True),
                        labeled(follow, answer)]),
        variant("r24", [labeled(line, answer),
                        changed("speaker_swap", "actionable", spelled, spelled.replace("Candidate:", "Recruiter:"),
                                check("failure", status=422)),
                        labeled(follow, answer)]),
    ]


def main():
    cases = {
        "co-revenue-cycle-director": colorado(),
        "cebu-clinical-staffing-manager": cebu(),
        "nj-nursing-director": nursing(),
    }
    families, keys, digests = [], {}, {}
    for case, variants in cases.items():
        directory = f"../../recruiter-benchmark/{case}"
        files = {"resume": "resume.pdf", "job_listing": "job-listing.pdf", "recruitment_flow": "recruitment-flow.pdf"}
        documents = {field: f"{directory}/{file}" for field, file in files.items()}
        digests.update({name: sha256(PUBLIC / name) for name in documents.values()})
        families.append({"id": case, "documents": documents, "variants": [trials for trials, _ in variants]})
        keys[case] = {trials["id"]: rules for trials, rules in variants}
    EVALUATOR.mkdir(parents=True, exist_ok=True)
    write_capture(PUBLIC / "packets.json", {"version": 1, "families": families, "document_sha256": digests})
    key = EVALUATOR / "answer-key.json"
    write_capture(key, {"version": 1, "families": keys})
    write_capture(EVALUATOR / "sealed-inputs.json", {
        path.relative_to(ROOT).as_posix(): sha256(path) for path in (PUBLIC / "packets.json", key)
    })


if __name__ == "__main__":
    PUBLIC.mkdir(parents=True, exist_ok=True)
    main()
