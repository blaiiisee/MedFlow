from medflow.document_text import UNREADABLE_PAGE, extract_pdf_pages
from medflow.models import CallContext
from medflow.preparedness import cite_candidate_evidence, screening_sources


def test_candidate_evidence_cites_the_page_that_contains_the_matching_passage():
    summary = "Candidate evidence: Maya reports two years of appointment scheduling.\nPublished terms: Monday orientation."
    resume = "[Resume, page 1]\nMaya Reed\n\n[Resume, page 2]\nTwo years of appointment scheduling."
    cited = cite_candidate_evidence(summary, resume)
    assert "scheduling. (Resume, page 2)\nPublished terms" in cited
    assert cite_candidate_evidence(cited, resume) == cited
    assert cite_candidate_evidence(summary, "[Resume, page 1]\nUnrelated experience.") == summary


def test_candidate_evidence_citation_precedes_inline_published_terms():
    summary = "Candidate evidence: Two years of appointment scheduling. Published terms: Monday orientation. Open items: Availability."
    cited = cite_candidate_evidence(summary, "[Resume, page 1]\nTwo years of appointment scheduling.")
    assert "appointment scheduling. (Resume, page 1) Published terms:" in cited


def test_pdf_extraction_keeps_native_page_numbers(monkeypatch, tmp_path):
    monkeypatch.setattr(
        "medflow.document_text.subprocess.check_output", lambda *_args, **_kwargs: "\fAvailable terms.\n\f"
    )
    assert extract_pdf_pages(tmp_path / "example.pdf", "Job Listing") == (
        f"[Job Listing, page 1]\n{UNREADABLE_PAGE}\n\n[Job Listing, page 2]\nAvailable terms."
    )


def test_preparedness_preserves_reported_limits_and_leaves_disputed_count_open():
    documents = CallContext(
        resume=(
            "[Resume, page 1]\n"
            "Patient Scheduling Lead | 2021/08 - Present\n"
            "• Lead eight schedulers.\n"
            "Scheduling Associate | 2017/05 - 2021/07\n"
            "• Held no formal supervisory assignment."
        ),
        job_listing=(
            f"[Job Listing, page 1]\n{UNREADABLE_PAGE}\n\n[Job Listing, page 2]\n"
            "Stage 2 | Director interview\nMeet for 40 minutes on Zoom.\n\n"
            "Onsite onboarding\nThe first 14 scheduled shifts are onsite. "
            "After that, Monday is onsite each week."
        ),
        recruitment_flow=(
            "[Recruitment Flow, page 1]\n"
            "Source authority\nConfirm the requirement with Staffing Operations.\n\n"
            "Onsite onboarding\nThe first ten scheduled shifts are onsite. After that, Monday is onsite each week.\n\n"
            "Reference consent\nGet written permission before contacting the current employer."
        ),
    )
    sources = screening_sources(documents)
    assert sources is not None
    summary = sources.summary([])
    assert "Held no formal supervisory assignment." in summary
    assert "Job Listing p. 2 | Stage 2 | Director interview" in summary
    assert "Job Listing physical page(s) 1 lack readable text" in summary
    assert "Approved base, pay period, and commission terms are unavailable" in summary
    assert "Onsite onboarding is unresolved" in summary
    assert "14 scheduled shifts" in summary and "10 scheduled shifts" in summary
    assert "with Staffing Operations" in summary
    assert "After that, Monday is onsite each week." in summary
    assert "written permission before contacting the current employer" in summary
    conflict = sources.onboarding_disagreement
    assert conflict is not None
    prepared = conflict.for_live_call(documents)
    assert all(
        "The assigned verifier for onsite onboarding duration is Staffing Operations." in prepared[field]
        for field in ("job_listing", "recruitment_flow")
    )
    assert "14 scheduled shifts" not in prepared["job_listing"]
    assert "ten scheduled shifts" not in prepared["recruitment_flow"]
    assert "Monday is onsite each week." in prepared["job_listing"]
    assert sources.screening_notes([
        "Verify availability for 14 consecutive onsite shifts.", "Verify onsite availability.",
    ]) == ["Verify onsite availability."]
