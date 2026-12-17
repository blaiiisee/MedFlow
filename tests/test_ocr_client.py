from fastapi.testclient import TestClient
from pytest import mark

from medflow.main import app
from medflow.ocr_client import LABELS, _listing_headers, _playbook_page, _restore_resume_heading, _resume_layout
from medflow.models import CallContext
from medflow.preparedness import interview_identity, resume_header_identity


@mark.parametrize("path", ["/recruitment/documents/context", "/documents/context"])
def test_uploaded_context_has_physical_pages_and_empty_marker(monkeypatch, path):
    import httpx2

    monkeypatch.setenv("PADDLEOCR_BASE_URL", "http://127.0.0.1:8001")
    monkeypatch.setenv("PADDLEOCR_API_KEY", "synthetic-key")
    async def post(client, url, *, files):
        assert url == "http://127.0.0.1:8001/extract"
        assert client.headers["authorization"] == "Bearer synthetic-key"
        assert files["file"][1].read() == b"synthetic"
        return httpx2.Response(200, request=httpx2.Request("POST", url), json={
            "status": "ok", "page_count": 2, "pages": [
                {"page": 1, "markdown": "# Scope of role\n\nSchedule interviews."},
                {"page": 2, "markdown": ""}]})
    monkeypatch.setattr(httpx2.AsyncClient, "post", post)
    with TestClient(app) as client:
        res = client.post(path, files={key: ("sample.pdf", b"synthetic") for key in LABELS})
    assert res.status_code == 200
    for key, label in LABELS.items():
        assert res.json()[key] == (f"[{label}, page 1]\nScope of role\nSchedule interviews.\n\n"
                                   f"[{label}, page 2]\n[No readable text on this page]")


def test_context_rejects_public_destination(monkeypatch):
    monkeypatch.setenv("PADDLEOCR_BASE_URL", "https://example.org")
    with TestClient(app) as client:
        assert client.post("/recruitment/documents/context").status_code == 503


def test_context_recovers_first_listing_header_only(monkeypatch):
    import httpx2

    monkeypatch.setenv("PADDLEOCR_BASE_URL", "http://127.0.0.1:8001")
    monkeypatch.setenv("PADDLEOCR_API_KEY", "synthetic-key")
    blocks = [
        {"block_label": "header", "block_content": "CS-42 / Summit Health Network"},
        {"block_label": "header", "block_content": "Job Listing / Denver, Colorado"},
        {"block_label": "header", "block_content": "CS-42 / Summit Health Network"},
        {"block_label": "footer", "block_content": "Former Clinic"},
        {"block_label": "text", "block_content": "Other Hospital"},
    ]

    async def post(client, url, *, files):
        pages = [
            {"page": i, "markdown": "# Scheduling Lead", "result": {"parsing_res_list": blocks}}
            for i in (1, 2)
        ]
        return httpx2.Response(200, request=httpx2.Request("POST", url), json={
            "status": "ok", "page_count": 2, "pages": pages,
        })

    monkeypatch.setattr(httpx2.AsyncClient, "post", post)
    with TestClient(app) as client:
        response = client.post("/recruitment/documents/context", files={
            field: ("sample.pdf", b"synthetic") for field in LABELS
        })
    assert response.status_code == 200
    context = CallContext(**response.json())
    assert context.job_listing == (
        "[Job Listing, page 1]\nCS-42 / Summit Health Network\nScheduling Lead\n\n"
        "[Job Listing, page 2]\nScheduling Lead"
    )
    assert "Summit" not in context.resume + context.recruitment_flow
    assert interview_identity(context) == {
        "candidate_name": None, "job_title": "Scheduling Lead", "facility_name": "Summit Health Network",
    }


@mark.parametrize("result", [None, {}, {"parsing_res_list": "invalid"},
                             {"parsing_res_list": [None, {"block_label": "header", "block_content": 42}]}])
def test_optional_layout_data_can_be_unavailable(result):
    assert _listing_headers({"result": result}, ["Scheduling Lead"]) == []


def test_ocr_header_does_not_duplicate_markdown_or_replace_empty_page():
    page = {"result": {"parsing_res_list": [{"block_label": "header", "block_content": "Oak Health"}]}}
    assert _listing_headers(page, ["Oak Health", "Scheduling Lead"]) == []
    assert _listing_headers(page, []) == []


def test_resume_recovers_missing_first_page_contact_pair(monkeypatch):
    import httpx2

    monkeypatch.setenv("PADDLEOCR_BASE_URL", "http://127.0.0.1:8001")
    monkeypatch.setenv("PADDLEOCR_API_KEY", "synthetic-key")
    blocks = [{"block_label": "header", "block_content": text}
              for text in ("Adriana Mercer", "Madison, Wisconsin | adriana.mercer@example.org")]

    async def post(client, url, *, files):
        pages = [{"page": i, "markdown": "# Professional Experience",
                  "result": {"parsing_res_list": blocks}} for i in (1, 2)]
        return httpx2.Response(200, request=httpx2.Request("POST", url), json={
            "status": "ok", "page_count": 2, "pages": pages,
        })

    monkeypatch.setattr(httpx2.AsyncClient, "post", post)
    with TestClient(app) as client:
        response = client.post("/recruitment/documents/context", files={
            field: ("sample.pdf", b"synthetic") for field in LABELS
        })
    context = CallContext(**response.json())
    assert context.resume.count("Adriana Mercer") == 1
    assert "Adriana" not in context.job_listing + context.recruitment_flow
    assert interview_identity(context)["candidate_name"] == "Adriana Mercer"


@mark.parametrize(("headers", "lines"), [
    (["Dana Lee", "other.person@example.com"], ["Experience"]),
    (["Dana Lee", "dana.lee@example.com"], ["Mina Lim", "Experience"]),
    (["Dana Lee", "Mina Lim", "dana.lee@example.com"], ["Work History"]),
    (["Dana Lee", "dana.lee@example.com"], []),
    (["Healthcare Recruiter", "healthcare.recruiter@example.org"], ["Experience"]),
])
def test_ignore_unsupported_resume_headers(headers, lines):
    assert resume_header_identity(headers, lines) == []


@mark.parametrize(("ocr", "native"), [
    (["Approval required for $1,000."], "Policy\nApproval required for $10,000."),
    (["Confirm the date.", "Check with HR."], "Check with HR.\nConfirm the date.\nClose"),
    (["Text from scan"], ""),
    (["Text from scan"], "Text from scan\nBroken \ufffd encoding"),
    (["Keep heading", "and paragraph"], "Keep heading and paragraph"),
])
def test_playbook_keeps_ocr_on_conflict_or_incomplete_text(ocr, native):
    assert _playbook_page(ocr, native) == ocr


def test_playbook_restores_missing_instructions_in_place():
    native = ("Start timing\nAsk Staffing before changing dates.\nRelocation reimbursement\n"
              "Apply distance and prior written approval rules.\nKeep receipts.")
    assert _playbook_page(["Ask Staffing before changing dates.", "approval rules. Keep receipts."],
                          native) == native.splitlines()
    assert _playbook_page([], native) == native.splitlines()


def test_uploaded_playbook_recovers_only_matching_pages(monkeypatch):
    from io import BytesIO

    import httpx2
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    from medflow.document_text import uploaded_pdf_pages

    writer = PdfWriter()
    page = writer.add_blank_page(width=400, height=400)
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    page["/Resources"][NameObject("/Font")] = DictionaryObject({NameObject("/F1"): font})
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 40 340 Td (Start timing) Tj 0 -20 Td (Ask Staffing.) Tj ET")
    page[NameObject("/Contents")] = stream
    writer.add_blank_page(width=400, height=400)
    buffer = BytesIO()
    writer.write(buffer)
    pdf = buffer.getvalue()
    assert uploaded_pdf_pages(pdf, 1) == []
    assert uploaded_pdf_pages(pdf, 1, first_only=True) == []
    assert uploaded_pdf_pages(pdf, 2, first_only=True) == ["Start timing\nAsk Staffing."]
    assert uploaded_pdf_pages(b"%PDF-broken", 1) == []

    monkeypatch.setenv("PADDLEOCR_BASE_URL", "http://127.0.0.1:8001")
    monkeypatch.setenv("PADDLEOCR_API_KEY", "synthetic-key")

    async def post(client, url, *, files):
        assert files["file"][1].read() == pdf
        return httpx2.Response(200, request=httpx2.Request("POST", url), json={
            "status": "ok", "page_count": 2, "pages": [
                {"page": 1, "markdown": "Ask Staffing."}, {"page": 2, "markdown": "Scanned instructions."},
            ],
        })

    monkeypatch.setattr(httpx2.AsyncClient, "post", post)
    with TestClient(app) as client:
        response = client.post("/recruitment/documents/context", files={
            field: ("sample.pdf", pdf, "application/pdf") for field in LABELS
        })
    assert response.status_code == 200
    data = response.json()
    assert data["recruitment_flow"] == ("[Recruitment Flow, page 1]\nStart timing\nAsk Staffing.\n\n"
                                        "[Recruitment Flow, page 2]\nScanned instructions.")
    assert "Start timing" not in data["resume"] + data["job_listing"]


@mark.parametrize(("markdown", "expected"), [
    ("Education", "Taylor W. Reed"),
    ("Dana Wu, RN\nEducation", None),
])
def test_native_resume_header_after_ocr(monkeypatch, markdown, expected):
    import httpx2

    monkeypatch.setenv("PADDLEOCR_BASE_URL", "http://127.0.0.1:8001")
    monkeypatch.setenv("PADDLEOCR_API_KEY", "synthetic-key")
    monkeypatch.setattr("medflow.ocr_client.uploaded_pdf_pages",
                        lambda data, count, first_only: ["Taylor W. Reed\nDNP, CRNP"] if first_only else [])

    async def post(client, url, *, files):
        return httpx2.Response(200, request=httpx2.Request("POST", url), json={
            "status": "ok", "page_count": 1, "pages": [{"page": 1, "markdown": markdown}],
        })

    monkeypatch.setattr(httpx2.AsyncClient, "post", post)
    with TestClient(app) as client:
        response = client.post("/recruitment/documents/context", files={
            field: ("sample.pdf", b"synthetic") for field in LABELS
        })
    assert response.status_code == 200
    assert interview_identity(CallContext(**response.json()))["candidate_name"] == expected


@mark.parametrize(("kind", "text", "top", "expected"), [
    ("doc_title", "TAYLOR SONG\nMechanical Engineer", 50, ["Taylor Song"]),
    ("doc_title", "MAYA LEE\nPARK", 40, ["Maya Lee Park"]),
    ("header", "Devin O'Neil\nComposer | Pianist", 30, ["Devin O'Neil"]),
    ("table", r"<table><tr><td>Rae S. Lopez\nSound Designer</td></tr></table>", 10, ["Rae S. Lopez"]),
    ("doc_title", "Professional Experience", 24, []),
    ("doc_title", "Drake Hill", 770, []),
    ("doc_title", "Old City Hospital", 25, []),
    ("text", "Sasha Lane", 30, []),
    ("paragraph_title", "Work History", 50, []),
])
def test_first_page_layout_identity(kind, text, top, expected):
    block = {"block_label": kind, "block_content": text, "block_bbox": [24, top, 300, top + 40]}
    page = {"result": {"height": 1000, "parsing_res_list": [block]}}
    assert _resume_layout(page, [text]) == expected


@mark.parametrize(("text", "native", "expected"), [
    ("Talia Green\nTextile Artist", "", "Talia Green"),
    ("Ines Salas", "Inés Salas, RN", "Inés Salas"),
    ("Terry Blackwwood", "Terry Blackwood, RN\nterry.blackwood@example.org", "Terry Blackwood"),
    ("Terry Blackwwood", "Terry Blackwood, RN", None),
    ("Ali Song", "A L I S O N G\nali.song@example.org", "Ali Song"),
    ("Sage Lee", "Kai Lane, RN", None),
])
def test_layout_name_reconciliation(text, native, expected):
    block = {"block_label": "doc_title", "block_content": text, "block_bbox": [0, 10, 240, 60]}
    page = {"result": {"height": 800, "parsing_res_list": [block]}}
    lines = [text.replace("\n", " "), "Education"]
    _restore_resume_heading(page, lines, native)
    context = CallContext(resume="\n".join(lines), job_listing="Engineer", recruitment_flow="Flow")
    assert interview_identity(context)["candidate_name"] == expected
