import json
from collections.abc import Callable
from uuid import UUID

import httpx2
from fastapi.testclient import TestClient
from pytest import MonkeyPatch, mark, raises

from medflow.call_summary import brief_dialogue, parse_brief, read_call_excerpts, render_brief
from medflow.main import app


BRIEF_PATH = "/recruitment/live-call/summary"
SUMMARY_PATH = BRIEF_PATH + "?format=evidence"
TRANSCRIPT = (
    "[10:14:06] Candidate: My target is PHP 71,000 gross per month.\r\n"
    "[10:14:18] Candidate: Can the company make a pay exception?\r\n"
    "[10:14:24] Recruiter: I'll check with HR and follow up on Friday."
)
EMPTY_DRAFT = {
    "pay": [], "availability": [], "consent": [], "experience": [],
    "pay_questions": [], "other_questions": [], "commitments": [],
}
DRAFT = EMPTY_DRAFT | {
    "pay": [1], "pay_questions": [2],
    "commitments": [{"excerpt": 3, "owner": "Recruiter", "due": "on Friday"}],
}
PAY_TARGET = 'Candidate: “My target is PHP 71,000 gross per month.”'
PAY_QUESTION = 'Candidate: “Can the company make a pay exception?”'
FOLLOW_UP = "Recruiter: “I'll check with HR and follow up on Friday.”"


def test_brief_keeps_only_explicit_replacement_of_standalone_start_day():
    transcript = (
        "[09:00:01] Candidate: My earliest start day is Tuesday.\n"
        "[09:00:03] Candidate: Actually, change my start date to Thursday.\n"
        "[09:00:06] Candidate: What start day do you have for me now?"
    )
    excerpts = read_call_excerpts(transcript)
    evidence = brief_dialogue(excerpts)
    draft = "S|The candidate requested an interview.\nF|1|Earliest start day is Tuesday."
    facts = render_brief(parse_brief(draft), evidence).key_facts
    assert [(f.text, f.timestamps) for f in facts] == [("Requested start day: Thursday.", ["09:00:03"])]
    assert "Tuesday" in next(iter(excerpts.values())).text
    for alternative in ("Recruiter: Change my start date to Thursday.", "Candidate: I can start on Thursday."):
        other = transcript.replace("Candidate: Actually, change my start date to Thursday.", alternative)
        facts = render_brief(parse_brief(draft), brief_dialogue(read_call_excerpts(other))).key_facts
        assert facts[0].text == "Earliest start day is Tuesday."


@mark.parametrize(("closing", "expected"), [
    ("I accept the interview. Please send me the link.", True),
    ("I accept the interview if it can be moved.", False),
    ("I accept the interview. I need to cancel the interview.", False),
])
def test_brief_cites_explicit_interview_acceptance(closing, expected):
    dialogue = brief_dialogue(read_call_excerpts(
        f"[09:00:01] Candidate: {closing}\n[09:00:04] Recruiter: I will follow up."
    ))
    draft = parse_brief("S|The recruiter will follow up.")
    facts = render_brief(draft, dialogue).key_facts
    assert any(f.timestamps == ["09:00:01"] and "accepted" in f.text for f in facts) == expected


def mock_hermes(
    monkeypatch: MonkeyPatch, respond: Callable[[httpx2.Request], httpx2.Response]
) -> None:
    monkeypatch.setenv("HERMES_API_URL", "https://hermes.example")
    monkeypatch.setenv("HERMES_API_KEY", "test-key")
    async_client = httpx2.AsyncClient
    monkeypatch.setattr(
        httpx2,
        "AsyncClient",
        lambda **settings: async_client(transport=httpx2.MockTransport(respond), **settings),
    )


def hermes_reply(text: str, *, finish_reason: str = "stop") -> httpx2.Response:
    return httpx2.Response(
        200,
        json={"choices": [{"message": {"content": text}, "finish_reason": finish_reason}]},
    )


def evidence_reply(request: httpx2.Request, draft: dict) -> httpx2.Response:
    prompt = json.loads(request.content)["messages"][0]["content"]
    if prompt.startswith("Check priority requests"):
        draft = {"answered": [], "commitments": draft["commitments"]}
    return hermes_reply(json.dumps(draft))


@mark.parametrize(("closing", "expected"), [
    ("I accept the interview.", True),
    ("I accept the interview if it can be moved.", False),
    ("I accept the interview. I need to cancel the interview.", False),
])
def test_handoff_keeps_only_explicit_current_acceptance(monkeypatch, closing, expected):
    mock_hermes(monkeypatch, lambda request: evidence_reply(request, EMPTY_DRAFT))
    transcript = (
        f"[10:10:05] Candidate: {closing}\n"
        "[10:10:08] Recruiter: I will send the interview link by Friday."
    )
    with TestClient(app) as client:
        response = client.post(SUMMARY_PATH, json={"transcript": transcript})
    assert response.status_code == 200
    handoff = response.json()
    assert any("I accept the interview." in item["text"] and item["timestamps"] == ["10:10:05"]
               for item in handoff["key_facts"]) is expected
    assert handoff["action_items"][0]["due"] == "by Friday"


def test_summary_sends_the_entire_call_in_a_fresh_session(monkeypatch: MonkeyPatch) -> None:
    session_ids: list[str] = []

    def respond(request: httpx2.Request) -> httpx2.Response:
        session_ids.append(request.headers["X-Hermes-Session-Id"])
        body = json.loads(request.content)
        assert request.extensions["timeout"]["read"] == 29.0
        assert len(body["messages"]) == 1
        prompt = body["messages"][0]["content"]
        assert json.loads(prompt.split("Dialogue (JSON): ", 1)[1]) == {
            str(index): line[11:] for index, line in enumerate(TRANSCRIPT.splitlines(), 1)
        }
        if prompt.startswith("Check priority requests"):
            return hermes_reply(json.dumps({
                "answered": [],
                "commitments": [{
                    "excerpt": "Recruiter: I'll check with HR and follow up on Friday.",
                    "owner": "Recruiter", "due": "on Friday",
                }],
            }))
        if "Draft (JSON): " not in prompt:
            assert body["model_options"] == {"reasoning_effort": "none"}
            return hermes_reply(json.dumps(DRAFT | {"commitments": []}))
        assert body["model_options"] == {"reasoning_effort": "none"}
        assert "Draft (JSON): " in prompt
        return hermes_reply(f"```json\n{json.dumps(DRAFT)}\n```\n\nChanges: added the closing follow-up.")

    mock_hermes(monkeypatch, respond)
    with TestClient(app) as client:
        for _ in range(2):
            response = client.post(SUMMARY_PATH, json={"transcript": TRANSCRIPT})
            assert response.status_code == 200
            assert response.json() == {
                "summary": f"{PAY_TARGET} {FOLLOW_UP}",
                "key_facts": [{"text": PAY_TARGET, "timestamps": ["10:14:06"]}],
                "open_questions": [{"text": PAY_QUESTION, "timestamps": ["10:14:18"]}],
                "action_items": [
                    {"text": FOLLOW_UP, "owner": "Recruiter", "due": "on Friday", "timestamps": ["10:14:24"]}
                ],
            }

    assert len(set(session_ids)) == 6
    assert all(UUID(session_id).version == 4 for session_id in session_ids)


def test_summary_keeps_corrections_questions_and_actions_distinct(monkeypatch: MonkeyPatch) -> None:
    transcript = (
        "[09:10:01] Candidate: I cut agency hours from 4,240 to 2,710. The baseline was Q1 2024.\n"
        "[09:10:17] Candidate: Sorry, that was Q1 2025. I did not verify dollar savings.\n"
        "[09:24:21] Candidate: The call rotation works for me. Could I start after June 8?\n"
        "[09:29:42] Recruiter: I'll follow up through the scheduling email."
    )
    draft = EMPTY_DRAFT | {
        "experience": [1, 3, 6],
        "availability": [6],
        "other_questions": [6],
        "commitments": [5],
    }
    mock_hermes(monkeypatch, lambda request: evidence_reply(request, draft))
    with TestClient(app) as client:
        response = client.post(SUMMARY_PATH, json={"transcript": transcript})

    assert response.status_code == 200
    body = response.json()
    fact, = body["key_facts"]
    assert "4,240 to 2,710" in fact["text"]
    assert 'Correction — Candidate: “Sorry, that was Q1 2025.”' in fact["text"]
    assert "I did not verify dollar savings." in fact["text"]
    assert fact["timestamps"] == ["09:10:01", "09:10:17"]
    assert [item["timestamps"] for item in body["open_questions"]] == [["09:24:21"]]
    assert body["action_items"] == [{
        "text": 'Recruiter: “I\'ll follow up through the scheduling email.”',
        "timestamps": ["09:29:42"], "owner": "Recruiter", "due": None,
    }]


def test_summary_recovers_a_deadline_only_when_attached_to_a_commitment(
    monkeypatch: MonkeyPatch,
) -> None:
    transcript = (
        "[09:00:00] Recruiter: I'll check whether a start on Monday is possible.\n"
        "[09:00:10] Recruiter: I'll check with compensation and email you within two business days."
    )
    mock_hermes(
        monkeypatch, lambda request: evidence_reply(request, EMPTY_DRAFT | {"commitments": [1, 2]})
    )
    with TestClient(app) as client:
        response = client.post(SUMMARY_PATH, json={"transcript": transcript})

    assert response.status_code == 200
    actions = response.json()["action_items"]
    assert [(action["owner"], action["due"]) for action in sorted(actions, key=lambda item: item["timestamps"])] == [
        ("Recruiter", None), ("Recruiter", "within two business days")
    ]


def test_handoff_recovers_latest_candidate_target_and_definite_status_answer(monkeypatch: MonkeyPatch) -> None:
    transcript = (
        "[10:00:00] Candidate: I'm targeting PHP 139,000 gross per month.\n"
        "[10:05:00] Candidate: Please record PHP 138,500 gross per month as my revised base target.\n"
        "[10:05:05] Recruiter: Your revised target is PHP 138,500.\n"
        "[10:15:07] Candidate: Is there a parking subsidy?\n"
        "[10:15:15] Recruiter: I'll check with People Operations.\n"
        "[10:18:00] Candidate: When should I expect a status update?\n"
        "[10:18:10] Recruiter: I'll email you within one business day."
    )
    draft = EMPTY_DRAFT | {"pay": [3]}
    mock_hermes(monkeypatch, lambda request: evidence_reply(request, draft))
    with TestClient(app) as client:
        response = client.post(SUMMARY_PATH, json={"transcript": transcript})

    assert response.status_code == 200
    result = response.json()
    assert result["key_facts"][0]["timestamps"] == ["10:05:00"]
    assert [question["timestamps"] for question in result["open_questions"]] == [["10:15:07"]]
    assert result["action_items"][0]["due"] == "within one business day"


def test_summary_retains_late_turns_when_transcript_needs_sections(monkeypatch: MonkeyPatch) -> None:
    transcript = "\n".join([
        "[09:00:00] Candidate: My early target is $95,000 annual base.",
        *(
            f"[09:01:00] Candidate: On item {number}, I documented the handoff "
            "and coordinated with a colleague from another office. "
            "The intent was to make sure their team received all of the material."
            for number in range(160)
        ),
        "[09:15:00] Candidate: My revised target is $97,750 annual base.",
        "[09:15:20] Recruiter: I'll follow up by Wednesday.",
    ])
    selection_calls: list[dict] = []

    def respond(request: httpx2.Request) -> httpx2.Response:
        prompt = json.loads(request.content)["messages"][0]["content"]
        dialogue = json.loads(prompt.split("Dialogue (JSON): ", 1)[1])
        pay = [int(index) for index, line in dialogue.items() if "target is $" in line]
        promise = [int(index) for index, line in dialogue.items() if "follow up" in line]
        if prompt.startswith("Check priority requests"):
            return evidence_reply(request, EMPTY_DRAFT | {"commitments": promise})
        if "Draft (JSON): " in prompt:
            assert len(pay) == 2
            assert len(promise) == 1
            pay = pay[-1:]
        else:
            selection_calls.append(dialogue)
        return hermes_reply(json.dumps(EMPTY_DRAFT | {"pay": pay, "commitments": promise}))

    mock_hermes(monkeypatch, respond)
    with TestClient(app) as client:
        response = client.post(SUMMARY_PATH, json={"transcript": transcript})

    assert len(selection_calls) > 1
    assert response.status_code == 200
    body = response.json()
    assert body["key_facts"][0]["timestamps"] == ["09:15:00"]
    assert "$97,750" in body["key_facts"][0]["text"]
    assert body["action_items"][0]["due"] == "by Wednesday"


def test_priority_requests_need_a_direct_answer_to_close(monkeypatch: MonkeyPatch) -> None:
    transcript = (
        "[09:00:00] Candidate: Could I start after March 15?\n"
        "[09:00:10] Recruiter: Yes, March 20 works for us.\n"
        "[09:00:20] Candidate: Could you ask for a $1,500 sign-on bonus?\n"
        "[09:00:30] Recruiter: I'll check with HR."
    )

    def respond(request: httpx2.Request) -> httpx2.Response:
        prompt = json.loads(request.content)["messages"][0]["content"]
        if prompt.startswith("Check priority requests"):
            return hermes_reply(json.dumps({
                "answered": [{"request": 1, "answer": 2}, {"request": 3, "answer": 4}],
                "commitments": [4],
            }))
        return hermes_reply(json.dumps(EMPTY_DRAFT))

    mock_hermes(monkeypatch, respond)
    with TestClient(app) as client:
        response = client.post(SUMMARY_PATH, json={"transcript": transcript})

    assert response.status_code == 200
    question, = response.json()["open_questions"]
    assert "$1,500" in question["text"]
    assert question["timestamps"] == ["09:00:20"]


@mark.parametrize(
    ("answer", "resolved"),
    [("Monday and Tuesday are in office.", True), ("I think Monday might be in office.", False)],
)
def test_only_definite_office_days_close_a_schedule_question(
    monkeypatch: MonkeyPatch, answer: str, resolved: bool
) -> None:
    transcript = f"[09:00:00] Candidate: Which days are in office?\n[09:00:05] Recruiter: {answer}"
    draft = EMPTY_DRAFT | {"other_questions": [1]}
    mock_hermes(monkeypatch, lambda request: evidence_reply(request, draft))

    with TestClient(app) as client:
        response = client.post(SUMMARY_PATH, json={"transcript": transcript})

    assert response.status_code == 200
    body = response.json()
    if resolved:
        assert body["key_facts"] == [{"text": f"Recruiter: “{answer}”", "timestamps": ["09:00:05"]}]
        assert body["open_questions"] == []
    else:
        assert body["key_facts"] == []
        assert body["open_questions"][0]["timestamps"] == ["09:00:00"]


def test_summary_uses_latest_notice_and_closes_an_explicit_pay_rejection(
    monkeypatch: MonkeyPatch,
) -> None:
    transcript = (
        "[09:00:00] Candidate: I need 30 days' notice.\n"
        "[09:00:05] Candidate: Could you do EUR 105,000 annual base?\n"
        "[09:00:10] Recruiter: No, we can offer EUR 101,500 gross annual base.\n"
        "[09:00:20] Candidate: I only need two weeks after a signed written offer."
    )
    draft = EMPTY_DRAFT | {"availability": [1], "experience": [1], "pay_questions": [2]}
    mock_hermes(monkeypatch, lambda request: evidence_reply(request, draft))
    with TestClient(app) as client:
        response = client.post(SUMMARY_PATH, json={"transcript": transcript})

    assert response.status_code == 200
    body = response.json()
    assert body["open_questions"] == []
    assert {item["timestamps"][0] for item in body["key_facts"]} == {"09:00:10", "09:00:20"}


@mark.parametrize(
    "commitments",
    [
        [],
        [{"excerpt": 1, "owner": None, "due": None}],
    ],
    ids=["all-empty", "unknown-owner-and-deadline"],
)
def test_summary_accepts_empty_categories_and_null_details(
    monkeypatch: MonkeyPatch, commitments: list[dict]
) -> None:
    draft = EMPTY_DRAFT | {"commitments": commitments}
    mock_hermes(monkeypatch, lambda request: evidence_reply(request, draft))
    transcript = "[09:00:00] Recruiter: We agreed the forms need to be obtained."

    with TestClient(app) as client:
        response = client.post(SUMMARY_PATH, json={"transcript": transcript})

    assert response.status_code == 200
    body = response.json()
    assert body["key_facts"] == body["open_questions"] == []
    assert body["action_items"] == ([{
        "text": 'Recruiter: “We agreed the forms need to be obtained.”',
        "owner": None, "due": None, "timestamps": ["09:00:00"],
    }] if commitments else [])


@mark.parametrize(
    "body",
    [
        {},
        {"transcript": " \n\t "},
        {"transcript": TRANSCRIPT + "\nUntagged speech"},
        {"transcript": "[10:14:24] Recruiter: "},
        {"transcript": "[10:90:06] Candidate: Hello."},
        {"transcript": "[10:14:06] Unknown: Hello."},
        {"transcript": "[10:14:06] Candidate: " + "x" * 100_000},
        {"transcript": TRANSCRIPT, "session_id": "live-session"},
    ],
    ids=["missing", "blank", "untagged", "no-speech", "bad-time", "bad-role", "oversize", "session-id"],
)
def test_summary_rejects_invalid_transcripts(monkeypatch: MonkeyPatch, body: dict) -> None:
    def unexpected_request(_: httpx2.Request) -> httpx2.Response:
        raise AssertionError("Invalid transcripts must be rejected before calling Hermes.")

    mock_hermes(monkeypatch, unexpected_request)
    with TestClient(app) as client:
        response = client.post(SUMMARY_PATH, json=body)

    assert response.status_code == 422


@mark.parametrize(
    ("reply", "finish_reason", "expected_detail"),
    [
        ("Not JSON.", "stop", "Hermes returned invalid structured output."),
        (json.dumps(DRAFT), "length", "Hermes truncated the reply."),
        (
            json.dumps(DRAFT | {"pay": [0]}),
            "stop",
            "Hermes returned invalid structured output.",
        ),
        (
            json.dumps(DRAFT | {"pay": [9]}),
            "stop",
            "Hermes cited an excerpt outside the transcript.",
        ),
        (
            json.dumps(DRAFT | {"commitments": [{"excerpt": 3, "owner": "Recruiter", "due": "Monday"}]}),
            "stop",
            "Hermes returned a deadline outside the cited commitment.",
        ),
    ],
    ids=["malformed-json", "truncated", "invalid-excerpt", "invented-excerpt", "invented-deadline"],
)
def test_summary_rejects_invalid_hermes_output(
    monkeypatch: MonkeyPatch, reply: str, finish_reason: str, expected_detail: str
) -> None:
    def respond(request: httpx2.Request) -> httpx2.Response:
        prompt = json.loads(request.content)["messages"][0]["content"]
        if prompt.startswith("Check priority requests"):
            return evidence_reply(request, json.loads(reply))
        return hermes_reply(reply, finish_reason=finish_reason)

    mock_hermes(monkeypatch, respond)
    with TestClient(app) as client:
        response = client.post(SUMMARY_PATH, json={"transcript": TRANSCRIPT})

    assert response.status_code == 502
    assert response.json() == {"detail": expected_detail}


def test_summary_preserves_hermes_timeout_status(monkeypatch: MonkeyPatch) -> None:
    def timed_out(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ReadTimeout("Timed out", request=request)

    mock_hermes(monkeypatch, timed_out)
    with TestClient(app) as client:
        response = client.post(SUMMARY_PATH, json={"transcript": TRANSCRIPT})

    assert response.status_code == 504
    assert response.json() == {"detail": "Hermes timed out."}


def test_summary_keeps_tentative_request_open_and_cites_assignment_acceptance(monkeypatch: MonkeyPatch) -> None:
    transcript = (
        "[10:01:00] Candidate: Could you move the interview to Friday?\n"
        "[10:01:04] Recruiter: I think I'll move the interview to Friday.\n"
        "[10:02:00] Recruiter: Could you send the contact log by Wednesday?\n"
        "[10:02:10] Candidate: Absolutely, Wednesday works."
    )
    draft = EMPTY_DRAFT | {"commitments": [{"excerpt": 2, "owner": "Recruiter", "due": "Friday"}]}

    def respond(request: httpx2.Request) -> httpx2.Response:
        prompt = json.loads(request.content)["messages"][0]["content"]
        if prompt.startswith("Check priority requests"):
            return hermes_reply(json.dumps({
                "answered": [{"request": 1, "answer": 2}], "commitments": draft["commitments"],
            }))
        return evidence_reply(request, draft)

    mock_hermes(monkeypatch, respond)
    with TestClient(app) as client:
        response = client.post(SUMMARY_PATH, json={"transcript": transcript})

    assert response.status_code == 200
    body = response.json()
    assert [item["timestamps"] for item in body["open_questions"]] == [["10:01:00"]]
    assert body["action_items"] == [{
        "text": 'Recruiter: “Could you send the contact log by Wednesday?” Candidate: “Absolutely, Wednesday works.”',
        "timestamps": ["10:02:00", "10:02:10"], "owner": "Candidate", "due": "by Wednesday",
    }]


BRIEF = """S|The candidate seeks PHP 71,000 monthly. The recruiter will check whether HR can approve an exception.
F|1|Monthly target of PHP 71,000 gross.
Q|2,3|Can HR approve a pay exception?
R|3|Friday|Follow up with the candidate."""


def test_default_handoff_paraphrases_and_keeps_sources_separate(monkeypatch):
    prompts = []

    def respond(request):
        prompts.append(json.loads(request.content)["messages"][0]["content"])
        return hermes_reply(BRIEF)

    mock_hermes(monkeypatch, respond)
    with TestClient(app) as client:
        response = client.post(BRIEF_PATH, json={"transcript": TRANSCRIPT})
    assert len(prompts) == 1
    assert response.status_code == 200
    brief = response.json()
    assert brief["summary"] == BRIEF.splitlines()[0][2:]
    assert brief["key_facts"] == [{"text": "Monthly target of PHP 71,000 gross.", "timestamps": ["10:14:06"]}]
    assert brief["open_questions"][0]["timestamps"] == ["10:14:18", "10:14:24"]
    assert brief["action_items"] == [{"owner": "Recruiter", "due": "Friday",
        "text": "Follow up with the candidate.", "timestamps": ["10:14:24"]}]


def test_spoken_numbers_validate_without_rewriting_dialogue(monkeypatch):
    turns = [
        "Candidate: I can work twenty hours. My target is fifty-four dollars.",
        "Recruiter: The ceiling is fifty-three dollars and fifty cents per hour.",
        "Candidate: I'd consider fifty-three fifty for a three-day schedule.",
        "Recruiter: I'll check the four-oh-three-b match by December fourteenth.",
        "Candidate: I can move by February first, 2027.",
    ]
    transcript = "\n".join(f"[10:00:0{i}] {turn}" for i, turn in enumerate(turns))
    reply = (
        "S|The candidate wants 20 hours per week at $54.00 per hour.\n"
        "F|2,3|Would consider $53.50 for a 3-day schedule.\n"
        "F|5|Can relocate by February 1, 2027.\n"
        "R|4|December 14|Confirm the 403(b) match."
    )

    def respond(request):
        prompt = json.loads(request.content)["messages"][0]["content"]
        assert all(turn in prompt for turn in turns)
        if prompt.startswith("Audit candidate commitments"):
            return hermes_reply("OK")
        return hermes_reply(reply)

    mock_hermes(monkeypatch, respond)
    with TestClient(app) as client:
        response = client.post(BRIEF_PATH, json={"transcript": transcript})
    assert response.status_code == 200
    assert response.json()["summary"] == reply.splitlines()[0][2:]


def test_dollar_formatting_after_review_across_sections(monkeypatch):
    def respond(request):
        prompt = json.loads(request.content)["messages"][0]["content"]
        if prompt.startswith("Audit candidate commitments"):
            return hermes_reply("F1|Target $54/hr; would consider fifty-three fifty for three days.")
        return hermes_reply(
            "S|Seeks fifty-four dollars an hour. Would consider fifty-three fifty for three days.\n"
            "F|1,2|Target 54 per hour.\n"
            "Q|1|Is fifty-three dollars and fifty cents the ceiling?\n"
            "R|1|Monday|Check the $53.5 rate for 20 hours."
        )
    mock_hermes(monkeypatch, respond)
    with TestClient(app) as client:
        result = client.post(BRIEF_PATH, json={"transcript": (
            "[10:00:00] Recruiter: I'll check fifty-three dollars and fifty cents for 20 hours Monday.\n"
            "[10:00:01] Candidate: My target is fifty-four dollars. I'd consider fifty-three fifty for three days."
        )}).json()
    assert result["summary"] == "Seeks $54.00 an hour. Would consider $53.50 for three days."
    assert result["key_facts"][0]["text"] == "Target $54.00/hr; would consider $53.50 for three days."
    assert result["open_questions"][0]["text"] == "Is $53.50 the ceiling?"
    assert result["action_items"][0]["text"] == "Check the $53.50 rate for 20 hours."


@mark.parametrize("amount", ["$53.51", "$5350", "$53", "$50"])
def test_spoken_currency_cannot_be_split_or_rounded(monkeypatch, amount):
    mock_hermes(monkeypatch, lambda request: hermes_reply(f"S|The ceiling is {amount}."))
    with TestClient(app) as client:
        response = client.post(BRIEF_PATH, json={
            "transcript": "[10:00:00] Recruiter: The ceiling is fifty-three dollars and fifty cents."
        })
    assert response.status_code == 502


def test_brief_masks_suspect_numbers_before_generation(monkeypatch):
    def respond(request):
        prompt = json.loads(request.content)["messages"][0]["content"]
        assert "$53.50" in prompt and "[unclear amount]" in prompt and "[unclear date]" in prompt
        assert "5350" not in prompt and "September 20, 27" not in prompt
        if prompt.startswith("Audit candidate commitments"):
            return hermes_reply("OK")
        return hermes_reply("S|The rate needs clarification.\nQ|2|What rate is acceptable?")

    mock_hermes(monkeypatch, respond)
    with TestClient(app) as client:
        response = client.post(BRIEF_PATH, json={"transcript":
            "[01:02:03] Recruiter: The ceiling is $53.50 per hour.\n"
            "[01:02:04] Candidate: I might consider 5350. My license expires September 20, 27."})
    assert response.status_code == 200


UNCLEAR_RATE_CALL = (
    "[15:26:26] Recruiter: The ceiling is $53.55.\n"
    "[15:26:43] Candidate: Please use $54 an hour as my target.\n"
    "[15:26:52] Recruiter: 54 is above the posted ceiling of 5350.\n"
    "[15:27:01] Candidate: No, I'd consider 5350 if they can do the three-day schedule.\n"
    "[15:27:11] Recruiter: I'll check with the center on Monday."
)


def test_unclear_hourly_rate_keeps_supported_handoff_and_flags_sources(monkeypatch):
    def respond(request):
        prompt = json.loads(request.content)["messages"][0]["content"]
        if prompt.startswith("Audit candidate commitments"):
            return hermes_reply("OK")
        assert "5350" not in prompt
        return hermes_reply(
            "S|Target $54/hr. Would consider $53.50 for a three-day week.\n"
            "F|2,4|Target $54; would consider $53.50 for three days.\n"
            "Q|3|Is $53.50 the ceiling?\n"
            "R|5|Monday|Check the $53.50 rate with the center."
        )

    mock_hermes(monkeypatch, respond)
    with TestClient(app) as client:
        response = client.post(BRIEF_PATH, json={"transcript": UNCLEAR_RATE_CALL})
    assert response.status_code == 200
    assert "$53.50" not in response.text and "5350" not in response.text
    result = response.json()
    assert "$54.00" in result["summary"] and "three-day week" in result["summary"]
    assert "$54.00" in result["key_facts"][0]["text"]
    assert result["action_items"][0]["due"] == "Monday"
    flags = [q for q in result["open_questions"] if "Recruiter verification" in q["text"]]
    assert len(flags) == 1
    assert flags[0]["timestamps"] == ["15:26:52", "15:27:01"]


@mark.parametrize("bad", ["F|99|Check $53.50.", "F|2|Worked 97 years.", "F|2|Candidate: $53.50"])
def test_unclear_pay_does_not_bypass_other_validation(bad):
    dialogue = brief_dialogue(read_call_excerpts(UNCLEAR_RATE_CALL))
    with raises(ValueError):
        render_brief(parse_brief("S|Target $54.\n" + bad), dialogue)


@mark.parametrize("bad", ["F|99|Unsupported.", "F|1|The target is 97000.", "F|1|Candidate: direct quote"])
def test_brief_rejects_invalid_evidence(monkeypatch, bad):
    mock_hermes(monkeypatch, lambda request: hermes_reply(BRIEF + "\n" + bad))
    with TestClient(app) as client:
        assert client.post(BRIEF_PATH, json={"transcript": TRANSCRIPT}).status_code == 502


def test_brief_deadline_includes_retry(monkeypatch):
    import asyncio

    calls = []

    async def delayed(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            return "invalid", ""
        await asyncio.sleep(1)
        return BRIEF, ""

    mock_hermes(monkeypatch, lambda request: hermes_reply(""))
    monkeypatch.setattr("medflow.main._request_hermes", delayed)
    monkeypatch.setattr("medflow.main.BRIEF_DEADLINE", 0.05)
    with TestClient(app) as client:
        assert client.post(BRIEF_PATH, json={"transcript": TRANSCRIPT}).status_code == 504
    assert len(calls) == 2


def test_wrong_speaker_assignment_does_not_become_a_commitment(monkeypatch):
    mock_hermes(monkeypatch, lambda request: hermes_reply(BRIEF + "\nC|3|Friday|Follow up."))
    with TestClient(app) as client:
        response = client.post(BRIEF_PATH, json={"transcript": TRANSCRIPT})
    assert response.status_code == 200
    assert [task["owner"] for task in response.json()["action_items"]] == ["Recruiter"]


@mark.parametrize(("candidate", "claim", "correction"), [
    ("I'd consider $55 if remote.", "Accepts $55.", "Would consider $55.00 if remote."),
    ("Tuesday might work.", "Interview booked Tuesday.", "Tuesday is tentative."),
    ("I could move in June.", "Will relocate in June.", "Could relocate in June."),
    ("I'm open to discussing nights.", "Agreed to nights.", "Open to discussing nights."),
])
def test_review_corrects_commitment_in_every_section(monkeypatch, candidate, claim, correction):
    def respond(request):
        prompt = json.loads(request.content)["messages"][0]["content"]
        if prompt.startswith("Audit candidate commitments"):
            assert candidate in prompt and claim in prompt
            return hermes_reply(f"S|{correction}\nF1|{correction}\nQ1|DROP\nA1|DROP")
        return hermes_reply(f"S|{claim}\nF|1|{claim}\nQ|1|When does the agreement begin?\nC|1|-|Sign.")

    mock_hermes(monkeypatch, respond)
    with TestClient(app) as client:
        response = client.post(BRIEF_PATH, json={"transcript": f"[10:00:00] Candidate: {candidate}"})
    assert response.json() == {
        "summary": correction, "key_facts": [{"text": correction, "timestamps": ["10:00:00"]}],
        "action_items": [], "open_questions": [],
    }


def test_review_preserves_later_explicit_acceptance(monkeypatch):
    transcript = ("[10:00:00] Candidate: I'd consider Friday.\n"
                  "[10:00:01] Recruiter: Can you confirm now?\n"
                  "[10:00:02] Candidate: Yes, I accept the Friday shift.")
    def respond(request):
        prompt = json.loads(request.content)["messages"][0]["content"]
        if prompt.startswith("Audit candidate commitments"):
            assert "I'd consider Friday" in prompt and "I accept the Friday shift" in prompt
            return hermes_reply("F1|DROP")
        return hermes_reply("S|Accepted Friday.\nF|1|Considering Friday.\nF|3|Accepted Friday.")

    mock_hermes(monkeypatch, respond)
    with TestClient(app) as client:
        response = client.post(BRIEF_PATH, json={"transcript": transcript})
    assert response.json()["key_facts"] == [{"text": "Accepted Friday.", "timestamps": ["10:00:02"]}]


def test_remove_only_superseded_rate_after_firm_acceptance(monkeypatch):
    def respond(request):
        prompt = json.loads(request.content)["messages"][0]["content"]
        if prompt.startswith("Audit candidate commitments"):
            return hermes_reply("OK")
        return hermes_reply(
            "S|Accepted $65 per hour.\nF|1|Would consider $65 per hour.\n"
            "F|2|Would consider $70 per hour for nights.\nF|3|Candidate accepts $65 per hour."
        )

    mock_hermes(monkeypatch, respond)
    with TestClient(app) as client:
        response = client.post(BRIEF_PATH, json={"transcript": (
            "[10:00:00] Candidate: I'd consider $65 per hour.\n"
            "[10:00:01] Candidate: I'd consider $70 per hour for nights.\n"
            "[10:00:02] Candidate: Yes, I accept $65 per hour."
        )})
    assert [item["text"] for item in response.json()["key_facts"]] == [
        "Would consider $70.00 per hour for nights.", "Candidate accepts $65.00 per hour."
    ]


def test_unclear_resume_consent_keeps_explicit_limits(monkeypatch):
    def respond(request):
        prompt = json.loads(request.content)["messages"][0]["content"]
        assert "disposition" not in prompt
        assert "this opening" in prompt and "other facilities" in prompt
        return hermes_reply("S|Resume sharing is restricted.\nF|3,4|Only this opening.")

    mock_hermes(monkeypatch, respond)
    with TestClient(app) as client:
        response = client.post(BRIEF_PATH, json={"transcript": (
            "[10:00:00] Recruiter: Should I share your resume for this position?\n"
            "[10:00:01] Candidate: Yes, for disposition only.\n"
            "[10:00:02] Candidate: Do not send it to other facilities.\n"
            "[10:00:03] Recruiter: I'll limit it to this opening."
        )})
    assert response.status_code == 200


def test_brief_recognizes_split_repeat_and_questions_unconfirmed_floor(monkeypatch):
    def respond(request):
        prompt = json.loads(request.content)["messages"][0]["content"]
        assert "ceiling is 53.50." in prompt
        if prompt.startswith("Audit candidate commitments"):
            return hermes_reply("OK")
        return hermes_reply(
            "S|The candidate is seeking a rate exception.\n"
            "F|4|Target is $54; $54 is a firm minimum.\n"
            "R|5|Sam|Recruiter to check with the client."
        )

    mock_hermes(monkeypatch, respond)
    with TestClient(app) as client:
        response = client.post(BRIEF_PATH, json={"transcript": (
            "[10:00:00] Recruiter: It pays $53.50 per hour.\n"
            "[10:00:01] Recruiter: The ceiling is 53.\n"
            "[10:00:02] Recruiter: 50.\n"
            "[10:00:03] Candidate: My target is $54.\n"
            "[10:00:04] Recruiter: I'll check with the client."
        )})
    assert response.status_code == 200
    result = response.json()
    assert result["key_facts"][0]["text"] == "Target is $54.00"
    assert "minimum" in result["open_questions"][0]["text"]
    assert result["action_items"][0]["text"] == "Check with the client."
    assert result["action_items"][0]["due"] is None
