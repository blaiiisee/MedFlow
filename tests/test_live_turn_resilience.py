"""Exercise the normal live API against a controlled stateful Hermes transport."""

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import httpx2
import pytest
from fastapi.testclient import TestClient

from medflow.live_policy import PayHistory, prepare_policies, stated_base_target
from medflow.live_turns import LiveTurnLedger
from medflow.main import app
from medflow.models import HermesResponse, LiveCallInferenceRequest
from medflow.quick_screening import ScreeningFacts
from medflow.recruiter_prompt import DialogueContext, candidate_cue, is_personal_pay_readback


DOCUMENTS = {"resume": "Candidate resume", "job_listing": "Job listing", "recruitment_flow": "Recruiter procedure"}
HEARD = "[10:14:12] Candidate: My current target is $92,700."
QUESTION = "[10:14:18] Candidate: What annual target did I just tell you"


def listen(monkeypatch, responder):
    monkeypatch.setenv("HERMES_API_URL", "https://hermes.example")
    monkeypatch.setenv("HERMES_API_KEY", "fixture-key")
    real_client = httpx2.AsyncClient
    monkeypatch.setattr(httpx2, "AsyncClient", lambda **settings: real_client(
        transport=httpx2.MockTransport(responder), **settings,
    ))


def prompt_of(request):
    return json.loads(request.content)["messages"][0]["content"]


def reply_to(request, reply):
    return httpx2.Response(200, headers={"X-Hermes-Session-Id": request.headers["X-Hermes-Session-Id"]},
                           json={"choices": [{"message": {"content": reply}}]})


def prepare(client):
    response = client.post("/recruitment/prepare-ai-tool", json=DOCUMENTS)
    assert response.status_code == 200
    return response.json()["session_id"]


def turn(client, session, number, transcript=QUESTION, **extra):
    return client.post("/recruitment/live-call/inference", json={
        "session_id": session, "turn_id": number, "transcript": transcript, "reasoning_effort": "none", **extra,
    })


def test_followups_retain_speaker_context_across_noise_and_recovery(monkeypatch):
    prompts = []

    def respond(request):
        prompts.append(prompt_of(request))
        return reply_to(request, "READY" if "Recruiting references:" in prompts[-1] else "When could you start?")

    listen(monkeypatch, respond)
    history = [
        {"transcript": "[08:12:10] Recruiter: What shift would work?\n[08:12:15] Candidate: Weekends."},
        {"transcript": "[08:12:16] Candidate: (typing)"},
    ]
    with TestClient(app) as client:
        session = client.post("/recruitment/prepare-ai-tool", json=DOCUMENTS | {"accepted_turns": history}).json()["session_id"]
        answer = turn(client, session, 1, "[08:12:20] Candidate: Both days.", prefer_document_answers=True)
        assert answer.json()["reply"] == "When could you start?"
        assert "Last recruiter speech: What shift would work?" in prompts[-1]
        assert "Previous candidate fragment: Weekends." in prompts[-1]
        noise = turn(client, session, 2, "[08:12:23] Candidate: [noise]", prefer_document_answers=True)
        assert noise.json()["reply"] == "None" and len(prompts) == 2
        assert turn(client, session, 3, "[08:12:25] Candidate: Mornings.").json()["reply"] == "None"
        assert "Previous candidate fragment: Both days." in prompts[-1]
        assert turn(client, session, 4, "[08:12:28] Candidate: What comes next?").json()["reply"] == "When could you start?"
        assert "Previous candidate fragment: Mornings." in prompts[-1]


def test_uncertain_lines_cannot_become_reliable_anchors():
    context = DialogueContext()
    context.observe("[11:00:00] Recruiter: Can you do Friday?\n[11:00:01] Candidate: Yes.",
                    uncertain=True, recruiter_uncertain=True)
    assert not context.guidance("[11:00:02] Candidate: How late?", "question")
    assert context.clarification("[11:00:02] Recruiter: Which days work?\n[11:00:03] Candidate: No.", "unspecified")
    assert not context.clarification("[11:00:02] Recruiter: Can you work nights?\n[11:00:03] Candidate: No.", "unspecified")
    assert context.clarification("[11:00:04] Candidate: It expires in May 20, 29.", "unspecified")
    assert not context.clarification("[11:00:04] Candidate: It expires on May 20, 2029.", "unspecified")
    assert candidate_cue("[11:00:05] Candidate: After I give notice,") == "unfinished"


def test_hourly_readback_survives_a_conditional_alternative_and_recovery(monkeypatch):
    prompts = []

    def respond(request):
        prompts.append(prompt_of(request))
        return reply_to(request, "READY")

    listen(monkeypatch, respond)
    history = [{"transcript": "[08:00:01] Candidate: My hourly target is $38.25."}]
    alternative = "[08:00:02] Candidate: I'd accept 3700 if evenings are optional."
    with TestClient(app) as client:
        session = client.post("/recruitment/prepare-ai-tool", json=DOCUMENTS | {"accepted_turns": history}).json()["session_id"]
        answer = turn(client, session, 1, alternative, prefer_document_answers=True)
        assert "confirm" in answer.json()["reply"] and "3700" not in answer.json()["reply"]
        turn(client, session, 2, "[08:00:03] Candidate: Can I ask something?")
        assert "Next candidate line is ambiguous" in prompts[-1] and prompts[-1].count(alternative) == 1
        session = client.post("/recruitment/prepare-ai-tool", json=DOCUMENTS | {
            "accepted_turns": [*history, {"transcript": alternative}],
        }).json()["session_id"]
        recovered = json.loads(prompts[-1].split("Accepted call transcript (JSON): ")[-1])
        assert recovered[1]["transcript_uncertain"] and not recovered[0]["transcript_uncertain"]
        result = turn(client, session, 1, "[08:00:04] Candidate: What rate will you record on my profile?",
                      prefer_document_answers=True)
        assert "$38.25 per hour" in result.json()["reply"]
    assert not is_personal_pay_readback("What rate of turnover did I mention?")
    assert not PayHistory("$38 per hour").ambiguous_alternative("I'd take a $3800 bonus.", "unspecified")
    assert not PayHistory("$38 per hour").ambiguous_alternative("I'd take 3800 monthly.", "unspecified")
    assert not PayHistory("$3800 monthly").ambiguous_alternative("I'd take 3800.", "unspecified")


def test_repeated_followup_keeps_numbers_negations_and_new_speaker_turns():
    context = DialogueContext(suggestion="Are the 12 shifts workable?")
    assert context.repeated_follow_up("Are 12 shifts workable?", "unspecified", HEARD)
    assert not context.repeated_follow_up("Are 10 shifts workable?", "unspecified", HEARD)
    assert not context.repeated_follow_up("Are 12 shifts not workable?", "unspecified", HEARD)
    assert not context.repeated_follow_up("Are 12 shifts workable?", "question", QUESTION)
    assert not context.repeated_follow_up("Are 12 shifts workable?", "unspecified",
                                          "[10:14:00] Recruiter: Let's discuss coverage.\n" + HEARD)


def test_obligations_are_distinct_from_listed_duties_and_hours():
    def answer(listing, text):
        facts = ScreeningFacts.from_references(DOCUMENTS | {"job_listing": listing})
        return facts.answer(text, "question", start=None, accepted=False)

    duty = "Would I be required to run the lab alone?"
    assert "confirm" in answer("Duties include running a lab.", duty)
    assert answer("You run the lab independently.", duty) is None
    assert answer("Work under supervision.", duty + " Who trains me?") is None
    shift = "Schedule: Evening shift. The branch operates 24 hours."
    assert "evening shift" in answer(shift, "Will I be opening the branch?")
    assert answer(shift, "Will I be opening an account?") is None
    assert answer(shift + " Opening duties required.", "Will I be opening the branch?") is None


def test_candidate_preference_never_creates_an_interview_booking(monkeypatch):
    listen(monkeypatch, lambda request: reply_to(request, "I've booked your afternoon interview."))
    with TestClient(app) as client:
        session = prepare(client)
        answer = turn(client, session, 1, "[09:42:00] Candidate: Afternoons work for me. I prefer Friday.")
        assert answer.json()["reply"] == "I'll verify availability before confirming the interview."


def test_direct_answers_defer_context_until_hermes_needs_it(monkeypatch):
    requests = []

    def respond(request):
        requests.append(prompt_of(request))
        return reply_to(request, "READY" if len(requests) == 1 else "I’ll check that for you.")

    listen(monkeypatch, respond)
    packet = DOCUMENTS | {"job_listing": "Compensation\n$28/hour"}
    question = "[10:14:10] Candidate: Is the base pay $27 an hour?"
    follow_up = "[10:14:15] Candidate: Does this include parking?"
    with TestClient(app) as client:
        prepared = client.post("/recruitment/prepare-ai-tool", json=packet)
        session = prepared.json()["session_id"]
        result = turn(client, session, 1, question, prefer_document_answers=True)
        retry = turn(client, session, 1, question, prefer_document_answers=True)
        assert result.json() == retry.json() == {"reply": "The base pay is $28 per hour.", "session_id": session}
        assert len(requests) == 1
        assert turn(client, session, 2, follow_up, prefer_document_answers=True).status_code == 200
    assert requests[1].count(question) == 1
    assert follow_up in requests[1]


def test_published_base_answer_avoids_blocking_on_hermes_in_desktop_mode(monkeypatch):
    requests = []

    def respond(request):
        requests.append(prompt_of(request))
        return reply_to(request, "READY" if len(requests) == 1 else "I’ll check that.")

    listen(monkeypatch, respond)
    documents = DOCUMENTS | {
        "job_listing": "[Job Listing, page 1]\nBase\nApproved annual base is $88,000 to $107,000 USD.",
    }
    question = "[10:14:10] Candidate: What is the approved annual base range?"
    with TestClient(app) as client:
        prepared = client.post("/recruitment/prepare-ai-tool", json=documents).json()
        session = prepared["session_id"]
        result = turn(client, session, 1, question, prefer_document_answers=True)
        assert result.json()["reply"] == "USD $88k to $107k annual base."
        assert len(requests) == 1
        turn(client, session, 2, "[10:14:15] Candidate: Is parking covered?", prefer_document_answers=True)
    assert requests[1].count(question) == 1


def test_published_interviewer_and_duration_avoid_hermes_and_defer_context(monkeypatch):
    requests = []

    def respond(request):
        requests.append(prompt_of(request))
        return reply_to(request, "READY" if len(requests) == 1 else "I’ll check that.")

    listen(monkeypatch, respond)
    documents = DOCUMENTS | {
        "job_listing": "[Job Listing, page 1]\nStage 2\nThe Access Director leads a 30-minute interview on Google Meet.",
    }
    questions = [
        ("Who leads the next interview?", "You’ll meet the Access Director."),
        ("And how long.", "The interview lasts 30 minutes."),
        ("Who runs the next interview and how long is it?", "You’ll meet the Access Director for 30 minutes."),
    ]
    with TestClient(app) as client:
        session = client.post("/recruitment/prepare-ai-tool", json=documents).json()["session_id"]
        for number, (question, reply) in enumerate(questions, 1):
            candidate = f"[10:14:1{number}] Candidate: {question}"
            assert turn(client, session, number, candidate, prefer_document_answers=True).json()["reply"] == reply
        assert len(requests) == 1
        assert turn(client, session, 4, "[10:14:14] Candidate: And how long?", prefer_document_answers=True).status_code == 200
    for question, _ in questions:
        assert requests[1].count(question) == 1


def test_conflicting_published_interviews_require_hermes(monkeypatch):
    requests = []

    def respond(request):
        requests.append(prompt_of(request))
        return reply_to(request, "READY" if len(requests) == 1 else "I’ll verify who leads the interview.")

    listen(monkeypatch, respond)
    documents = DOCUMENTS | {
        "job_listing": "[Job Listing, page 1]\nStage 2\nThe Access Director leads a 30-minute interview on Google Meet.",
        "recruitment_flow": "Microsoft Teams with the Panel Coordinator for 45 minutes.",
    }
    with TestClient(app) as client:
        session = client.post("/recruitment/prepare-ai-tool", json=documents).json()["session_id"]
        result = turn(client, session, 1, "[10:14:11] Candidate: Who leads the next interview?", prefer_document_answers=True)
    assert result.json()["reply"] == "I’ll verify who leads the interview."
    assert len(requests) == 2


def test_link_request_does_not_promise_immediate_delivery(monkeypatch):
    listen(monkeypatch, lambda request: reply_to(request, "I’ll send the link right away for your scheduled interview."))
    with TestClient(app) as client:
        session = prepare(client)
        response = turn(client, session, 1, "[10:14:10] Candidate: Please send me the interview link.")
    assert response.json()["reply"] == "I’ve noted your request for the interview link."


@pytest.mark.parametrize(("model_reply", "spoken"), [
    ("Are you available Tuesday and Thursday?\nNext action: Confirm onsite days.", "Are you available Tuesday and Thursday?"),
    ("None\nNext action: None", "None"),
])
def test_live_reply_excludes_action_label(monkeypatch, model_reply, spoken):
    listen(monkeypatch, lambda request: reply_to(request, model_reply))
    with TestClient(app) as client:
        session = prepare(client)
        response = turn(client, session, 1, "[10:14:10] Candidate: I scheduled outpatient visits for three years.")
    assert response.json()["reply"] == spoken

def test_statement_suggestions_keep_the_same_session_and_one_request_per_turn(monkeypatch):
    samples = [
        ("[10:14:01] Recruiter: Can you work Thursdays onsite?\n"
         "[10:14:04] Candidate: I cannot get there by nine on Thursdays.",
         "unspecified", "Address a blocker before advancing", "What time could you get onsite on Thursdays?", False),
        ("[10:14:08] Recruiter: Can you now work Thursdays onsite?\n[10:14:11] Candidate: Yes.",
         "acknowledgment", "first applicable uncovered topic", "When could you start?", False),
        ("[10:14:16] Recruiter: When could you start?\n[10:14:19] Candidate: I can start January 11.",
         "unspecified", "first applicable uncovered topic", "Does morning or afternoon work for your interview?", False),
        ("[10:14:25] Candidate: Okay, thanks.",
         "acknowledgment", "Reply exactly None", "None", False),
        ("[10:14:27] Candidate: I have more to add about my availability.",
         "unspecified", "Reply exactly None", "None", False),
        ("[10:14:30] Candidate: Afternoon should work.",
         "unspecified", "uncertain speech-to-text", "None", True),
    ]
    requests = iter(samples)
    sessions = []

    def respond(request):
        prompt = prompt_of(request)
        sessions.append(request.headers["X-Hermes-Session-Id"])
        assert json.loads(request.content)["model_options"]["reasoning_effort"] == "none"
        if "Recruiting references:" in prompt:
            assert "Confirm onsite availability, earliest start, then interview slot." in prompt
            return reply_to(request, "READY")
        transcript, cue, instruction, reply, _ = next(requests)
        assert f"Candidate cue {cue}." in prompt
        assert instruction in prompt
        assert f"<transcript>\n{transcript}\n</transcript>" in prompt
        return reply_to(request, "Unexpected model reply" if reply == "None" else reply)

    listen(monkeypatch, respond)
    playbook = "Confirm onsite availability, earliest start, then interview slot."
    with TestClient(app) as client:
        seed = client.post("/recruitment/prepare-ai-tool", json={**DOCUMENTS, "recruitment_flow": playbook})
        session = seed.json()["session_id"]
        for number, (transcript, _, _, expected, uncertain) in enumerate(samples, 1):
            response = turn(client, session, number, transcript, transcript_uncertain=uncertain)
            assert response.status_code == 200
            assert response.json() == {"session_id": session, "reply": expected}
    assert sessions == [session] * (1 + len(samples))


def test_without_a_playbook_statements_can_raise_objections_but_cannot_advance(monkeypatch):
    def respond(request):
        prompt = prompt_of(request)
        if "Recruiting references:" in prompt:
            return reply_to(request, "READY")
        assert "No recruitment playbook was supplied." in prompt
        assert "partial or completed screening answer, output exactly None." in prompt
        reply = "I can check whether any later shifts are available." if "before seven" in prompt else "None"
        return reply_to(request, reply)

    listen(monkeypatch, respond)
    with TestClient(app) as client:
        seed = client.post("/recruitment/prepare-ai-tool", json={**DOCUMENTS, "recruitment_flow": ""})
        session = seed.json()["session_id"]
        answer = "[10:14:12] Candidate: I worked in inventory for three years."
        objection = "[10:14:18] Candidate: I cannot start before seven."
        assert turn(client, session, 1, answer).json()["reply"] == "None"
        assert turn(client, session, 2, objection).json()["reply"] == "I can check whether any later shifts are available."


def test_recruiter_and_candidate_uncertainty_are_independent_and_survive_recovery(monkeypatch):
    prompts = []

    def respond(request):
        prompt = prompt_of(request)
        prompts.append(prompt)
        if "Recruiting references:" in prompt:
            return reply_to(request, "READY")
        return reply_to(request, "Tuesdays and Thursdays are onsite.")

    listen(monkeypatch, respond)
    question = "[10:14:00] Recruiter: Tuesdays and Fridays onsite.\n[10:14:12] Candidate: Which days are onsite"
    short_reply = "[10:14:13] Recruiter: You cannot cover the onsite days.\n[10:14:15] Candidate: Uh-huh."
    ambiguous = "[10:14:17] Recruiter: Confirm your start.\n[10:14:19] Candidate: Is that January 11 or January 18?"
    accepted = [
        {"transcript": question, "recruiter_transcript_uncertain": True},
        {"transcript": short_reply, "recruiter_transcript_uncertain": True},
        {"transcript": ambiguous, "transcript_uncertain": True, "recruiter_transcript_uncertain": True},
    ]
    with TestClient(app) as client:
        session = prepare(client)
        for number, (payload, expected) in enumerate(zip(accepted, [
            "Tuesdays and Thursdays are onsite.", "None", "Could you repeat that last detail so I can confirm?",
        ], strict=True), 1):
            response = turn(client, session, number, **payload)
            assert response.json() == {"session_id": session, "reply": expected}
        assert "Candidate cue question" in prompts[1]
        assert "The Recruiter lines in this transcript block are uncertain" in prompts[1]
        assert "Record this transcript in the call context." in prompts[2]
        assert "uncertain speech-to-text. Candidate amounts" in prompts[3]
        recovered = client.post("/recruitment/prepare-ai-tool", json={**DOCUMENTS, "accepted_turns": accepted})
        assert recovered.status_code == 200
    history = json.loads(prompts[-1].split("Accepted call transcript (JSON): ", 1)[1])
    assert [(row["transcript_uncertain"], row["recruiter_transcript_uncertain"]) for row in history] == [
        (False, True), (False, True), (True, True),
    ]


def test_numbered_turns_retry_while_pending_and_refuse_reordering(monkeypatch):
    upstream_received = Event()
    release_upstream = Event()
    live_requests = []

    async def respond(request):
        prompt = prompt_of(request)
        if "Recruiting references:" in prompt:
            return reply_to(request, "READY")
        live_requests.append(prompt)
        if len(live_requests) == 1:
            upstream_received.set()
            await asyncio.to_thread(release_upstream.wait, 2)
        return reply_to(request, "None")

    listen(monkeypatch, respond)
    with TestClient(app) as client, ThreadPoolExecutor(max_workers=2) as executor:
        session = prepare(client)
        assert turn(client, session, 2).status_code == 409
        first = executor.submit(turn, client, session, 1, HEARD)
        try:
            assert upstream_received.wait(2)
            retry = executor.submit(turn, client, session, 1, HEARD)
            assert turn(client, session, 1, QUESTION).status_code == 409
            assert turn(client, session, 2).status_code == 409
        finally:
            release_upstream.set()
        assert first.result(2).json() == retry.result(2).json() == {"session_id": session, "reply": "None"}
        assert turn(client, session, 1, HEARD).status_code == 200
        assert turn(client, session, 2, HEARD.replace("Candidate:", "Recruiter:")).status_code == 422
        assert turn(client, session, 2).json()["reply"] == "I'll check and get back to you."
        assert turn(client, session, 1, HEARD).status_code == 409
    assert len(live_requests) == 2
    assert "Candidate cue question" in live_requests[-1]


@pytest.mark.parametrize(("fault", "status"), [("timeout", 504), ("unavailable", 502), ("malformed", 502)])
def test_ambiguous_upstream_fault_cannot_repeat_a_turn(monkeypatch, fault, status):
    accepted = []

    def respond(request):
        prompt = prompt_of(request)
        if "Recruiting references:" in prompt:
            return reply_to(request, "READY")
        accepted.append(prompt)
        if fault == "timeout":
            raise httpx2.ReadTimeout("reply lost after the transcript was received", request=request)
        if fault == "unavailable":
            return httpx2.Response(503, text="upstream unavailable")
        return httpx2.Response(200, json={"unexpected": "instead of a usable reply"})

    listen(monkeypatch, respond)
    with TestClient(app) as client:
        session = prepare(client)
        first = turn(client, session, 1)
        duplicate = turn(client, session, 1)
        assert first.status_code == duplicate.status_code == status
        assert first.json() == duplicate.json()
        assert "reply" not in first.json()
        assert turn(client, session, 2).status_code == 409
        assert len(accepted) == 1
        assert prepare(client) != session


def test_caller_timeout_keeps_the_pending_hermes_submission():
    async def run():
        ledger = LiveTurnLedger()
        ledger.register("prepared-call")
        release = asyncio.Event()
        submitted = asyncio.Event()
        count = 0

        async def infer(_pending, _uncertain):
            nonlocal count
            count += 1
            submitted.set()
            await release.wait()
            return HermesResponse(session_id="prepared-call", reply="None")

        request = LiveCallInferenceRequest(session_id="prepared-call", transcript=HEARD, turn_id=1)
        first = asyncio.create_task(ledger.submit(request, "unspecified", infer))
        await asyncio.wait_for(submitted.wait(), 1)
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        retry = asyncio.create_task(ledger.submit(request, "unspecified", infer))
        release.set()
        assert (await asyncio.wait_for(retry, 1)).reply == "None"
        assert count == 1

    asyncio.run(run())


def test_unsubmitted_configuration_failure_can_retry_same_turn(monkeypatch):
    live_calls = []

    def respond(request):
        prompt = prompt_of(request)
        if "Recruiting references:" in prompt:
            return reply_to(request, "READY")
        live_calls.append(prompt)
        return reply_to(request, "None")

    listen(monkeypatch, respond)
    with TestClient(app) as client:
        session = prepare(client)
        monkeypatch.setenv("HERMES_API_URL", "")
        assert turn(client, session, 1).status_code == 503
        assert not live_calls
        monkeypatch.setenv("HERMES_API_URL", "https://hermes.example")
        assert turn(client, session, 1).status_code == 200
        assert len(live_calls) == 1


def test_uncertain_candidate_turn_is_provisional_and_confirmed_none(monkeypatch):
    prompts = []

    def respond(request):
        prompt = prompt_of(request)
        if "Recruiting references:" in prompt:
            return reply_to(request, "READY")
        prompts.append(prompt)
        if "Candidate cue unfinished" in prompt:
            return reply_to(request, "None")
        return reply_to(request, "Your latest annual base target is $97,500.")

    listen(monkeypatch, respond)
    with TestClient(app) as client:
        session = prepare(client)
        recording = turn(client, session, 1, HEARD, transcript_uncertain=True)
        asking = turn(client, session, 2, QUESTION, transcript_uncertain=True)
        readback = turn(client, session, 3, QUESTION.replace(":18]", ":22]"))
        correction = turn(client, session, 4, "[10:14:25] Candidate: My corrected annual base target is $97,500...")
        after_correction = turn(client, session, 5, QUESTION.replace(":18]", ":28]"))
    assert recording.json() == {"reply": "None", "session_id": session}
    assert asking.json()["reply"] == "Could you repeat that last detail so I can confirm?"
    assert readback.json()["reply"] == asking.json()["reply"]
    assert correction.json()["reply"] == "None"
    assert after_correction.json()["reply"] == "You stated a base target of $97,500 annually."
    assert len(prompts) == 5
    assert all("uncertain speech-to-text" in prompt and "provisional" in prompt for prompt in prompts[:2])
    assert "latest request refers to a provisional detail" in prompts[2]
    assert f"<transcript>\n{HEARD}\n</transcript>" in prompts[0]


def test_recovery_seeds_only_acknowledged_history_and_restores_pending_state(monkeypatch):
    prompts = []

    def respond(request):
        prompt = prompt_of(request)
        prompts.append(prompt)
        if "Recruiting references:" in prompt:
            return reply_to(request, "READY")
        return reply_to(request, "An unconfirmed model suggestion.")

    listen(monkeypatch, respond)
    with TestClient(app) as client:
        previous = prepare(client)
        assert turn(client, previous, 1, HEARD, transcript_uncertain=True).json()["reply"] == "None"
        recovered = client.post("/recruitment/prepare-ai-tool", json={
            **DOCUMENTS, "accepted_turns": [{"transcript": HEARD, "transcript_uncertain": True}],
        })
        assert recovered.status_code == 200
        session = recovered.json()["session_id"]
        assert session != previous
        assert turn(client, session, 1).json()["reply"] == "Could you repeat that last detail so I can confirm?"

    history = json.loads(prompts[2].split("Accepted call transcript (JSON): ", 1)[1])
    assert history == [{"transcript": HEARD, "transcript_uncertain": True}]
    assert "provisional detail" in prompts[3]


def test_prepared_source_reply_records_the_turn_once(monkeypatch):
    prompts = []

    def respond(request):
        prompt = prompt_of(request)
        prompts.append(prompt)
        return reply_to(request, "READY" if "Recruiting references:" in prompt else "Unsupported model reply.")

    listen(monkeypatch, respond)
    listing = ("[Job Listing, page 2]\nBase and annual incentive\n"
               "Approved annual base is $82,000 to $103,000 USD. There is no placement commission.\n")
    with TestClient(app) as client:
        seed = client.post("/recruitment/prepare-ai-tool", json={**DOCUMENTS, "job_listing": listing})
        session = seed.json()["session_id"]
        question = "[10:14:30] Candidate: What is the approved base range and is there a placement commission?"
        reply = turn(client, session, 1, question)
        assert reply.json() == {"session_id": session, "reply": "USD $82k to $103k annual base, no placement commission."}
        assert turn(client, session, 1, question).json() == reply.json()

    assert len(prompts) == 2
    assert "Reply exactly None" in prompts[1]
    assert f"<transcript>\n{question}\n</transcript>" in prompts[1]


def test_preparation_session_collision_is_quarantined(monkeypatch):
    def respond(_):
        return httpx2.Response(200, headers={"X-Hermes-Session-Id": "collision"},
                               json={"choices": [{"message": {"content": "READY"}}]})

    listen(monkeypatch, respond)
    with TestClient(app) as client:
        session = prepare(client)
        assert client.post("/recruitment/prepare-ai-tool", json=DOCUMENTS).status_code == 502
        assert turn(client, session, 1).status_code == 409


@pytest.mark.parametrize(("second_range", "question"), [
    ("\nApproved annual base is $90,000 to $115,000 USD.", "What's the approved base range?"),
    ("", "What's the approved base range and what day is normally remote?"),
])
def test_prepared_resolver_leaves_conflicting_or_incomplete_answers_to_hermes(monkeypatch, second_range, question):
    prompts = []

    def respond(request):
        prompt = prompt_of(request)
        prompts.append(prompt)
        return reply_to(request, "READY" if "Recruiting references:" in prompt else "I’ll verify those terms.")

    listen(monkeypatch, respond)
    listing = ("[Job Listing, page 2]\nBase and annual incentive\n"
               "Approved annual base is $82,000 to $103,000 USD." + second_range)
    with TestClient(app) as client:
        seed = client.post("/recruitment/prepare-ai-tool", json={**DOCUMENTS, "job_listing": listing})
        reply = turn(client, seed.json()["session_id"], 1, f"[10:14:30] Candidate: {question}")
    assert reply.json()["reply"] == "I’ll verify those terms."
    assert "Verified recruiter reply" not in prompts[1]


def test_resume_date_mismatch_asks_once_without_repeating_uncertain_dates(monkeypatch):
    prompts = []

    def respond(request):
        prompt = prompt_of(request)
        prompts.append(prompt)
        return reply_to(request, "READY" if "Recruiting references:" in prompt else "None")

    listen(monkeypatch, respond)
    documents = {**DOCUMENTS, "resume": "Intake lead at Easton Access from 2020 through 2024."}
    with TestClient(app) as client:
        seed = client.post("/recruitment/prepare-ai-tool", json=documents)
        session = seed.json()["session_id"]
        response = turn(client, session, 1, "[10:14:12] Candidate: I worked at Easton from 2018 until 2021.")
        assert response.json()["reply"] == "Could you confirm your dates at Easton Access?"
    assert len(prompts) == 2
    assert "Record this transcript in the call context" in prompts[1]
    policies = prepare_policies(documents)
    assert policies.employment_date_followup("I worked at Easton from 2021 to 2023.") is None
    assert policies.employment_date_followup("I did not work at Easton from 2018 to 2021.") is None
    assert policies.employment_date_followup("I worked at Easton Access for six years.") == (
        "Could you confirm how long you worked at Easton Access?"
    )
    ambiguous = documents | {"resume": documents["resume"] + " Later at Easton Clinic from 2024 to 2025."}
    assert prepare_policies(ambiguous).employment_date_followup("I worked at Easton from 2018 to 2021.") is None


def test_split_candidate_correction_invalidates_prior_readback_cache(monkeypatch):
    prompts = []

    def respond(request):
        prompt = prompt_of(request)
        prompts.append(prompt)
        if "Recruiting references:" in prompt:
            return reply_to(request, "READY")
        if "Candidate cue question" in prompt:
            return reply_to(request, "You stated a base target of $84,300 annually.")
        return reply_to(request, "None")

    listen(monkeypatch, respond)
    with TestClient(app) as client:
        session = prepare(client)
        assert turn(client, session, 1, "[10:14:12] Candidate: My annual base target is $92,700.").status_code == 200
        assert turn(client, session, 2, "[10:14:15] Candidate: I need to correct my annual base target...").status_code == 200
        assert turn(client, session, 3, "[10:14:16] Candidate: Eighty-four thousand three hundred dollars annually.").status_code == 200
        assert turn(client, session, 4).json()["reply"] == "You stated a base target of $84,300 annually."
    assert "Verified recruiter reply" not in prompts[-1]


@pytest.mark.parametrize(("spoken", "compact"), [("$95k", "$95k"), ("$95 thousand", "$95k"), ("PHP 1.25 million", "PHP 1.25m")])
def test_pay_readback_preserves_the_magnitude_of_abbreviated_values(spoken, compact):
    assert stated_base_target(f"My annual base target is {spoken}.", "unspecified") == f"{compact} annually"


def test_prepared_range_preserves_scale_when_only_one_bound_is_abbreviated():
    listing = "[Job Listing, page 2]\nBase and annual incentive\nApproved annual base is $90,000 to $115k USD."
    policies = prepare_policies({"job_listing": listing, "recruitment_flow": ""})
    assert policies.answer("What's the approved base range?") == "USD $90k to $115k annual base."


@pytest.mark.parametrize("provisional", [
    "My annual base target is not $95k.",
    "My annual base target is $95k if the healthcare coverage works for me.",
    "My annual base target is around $95k.",
])
def test_qualified_pay_statements_arent_cached_as_exact_targets(provisional):
    assert stated_base_target(provisional, "unspecified") is None


def test_large_revision_after_a_split_requires_a_value_free_confirmation(monkeypatch):
    prompts = []

    def respond(request):
        prompt = prompt_of(request)
        prompts.append(prompt)
        if "Candidate cue unspecified" in prompt:
            return reply_to(request, "None")
        return reply_to(request, "READY" if "Recruiting references:" in prompt else "Your latest target is $6,400.")

    listen(monkeypatch, respond)
    history = [
        "[10:14:10] Candidate: My annual base target is $96,000.",
        "[10:14:11] Candidate: I need to correct my base target.",
        "[10:14:12] Candidate: My revised base target is $6,400 annually.",
    ]
    with TestClient(app) as client:
        first = prepare(client)
        for number, transcript in enumerate(history, start=1):
            result = turn(client, first, number, transcript)
            assert result.status_code == 200
            if number > 1:
                assert result.json()["reply"] == "None"
        assert turn(client, first, 4).json()["reply"] == "Could you repeat that last detail so I can confirm?"
        recovered = client.post("/recruitment/prepare-ai-tool", json={**DOCUMENTS, "accepted_turns": [
            {"transcript": text} for text in history
        ]})
        second = recovered.json()["session_id"]
        assert turn(client, second, 1).json()["reply"] == "Could you repeat that last detail so I can confirm?"
        turn(client, second, 2, "[10:14:20] Candidate: My corrected annual base target is $96,400...")
        assert turn(client, second, 3).json()["reply"] == "You stated a base target of $96,400 annually."
    assert "continue, think, or correct themselves" in prompts[2]
    assert "uncertain speech-to-text" in prompts[3]
    rebuilt = json.loads(prompts[5].split("Accepted call transcript (JSON): ", 1)[1])
    assert [t["transcript_uncertain"] for t in rebuilt] == [False, False, True]


def test_candidate_can_explicitly_confirm_a_large_revision():
    before = PayHistory("$90k annually", "$90k annually")
    text = "I confirm my annual base target is $20,000."
    after, uncertain = before.observe(f"[10:14:20] Candidate: {text}", text, "unspecified", uncertain=False)
    assert not uncertain
    assert after.target == "$20k annually"


def test_split_base_figures_stay_provisional_until_a_correction_is_accepted(monkeypatch):
    def respond(request):
        prompt = prompt_of(request)
        if "Recruiting references:" in prompt:
            return reply_to(request, "READY")
        if "My corrected annual base target is $103,400." in prompt:
            return reply_to(request, "None")
        return reply_to(request, "Your target was $100 and $1,600 annually.")

    listen(monkeypatch, respond)
    split = "[10:14:10] Candidate: My current base target is $100 and $1,600 annually."
    clarification = "Could you repeat that last detail so I can confirm?"
    with TestClient(app) as client:
        session = prepare(client)
        assert turn(client, session, 1, split).json()["reply"] == "None"
        assert turn(client, session, 2).json()["reply"] == clarification

        recovered = client.post("/recruitment/prepare-ai-tool", json={**DOCUMENTS, "accepted_turns": [{"transcript": split}]})
        assert recovered.status_code == 200
        session = recovered.json()["session_id"]
        assert turn(client, session, 1).json()["reply"] == clarification
        corrected = "[10:14:20] Candidate: My corrected annual base target is $103,400."
        assert turn(client, session, 2, corrected).json()["reply"] == "None"
        assert turn(client, session, 3).json()["reply"] == "You stated a base target of $103,400 annually."


@pytest.mark.parametrize("text", [
    "My annual base target is between $96,000 and $101,000.",
    "My annual base target is $96,000 to $101,000.",
    "My annual base target is $96,000 and $5,000 as a sign-on bonus.",
    "My annual base target is $96,000 and $5,000 more than I earn currently.",
])
def test_explicit_pay_ranges_and_labeled_components_arent_split_figures(text):
    _, uncertain = PayHistory().observe(f"[10:14:20] Candidate: {text}", text, "unspecified", uncertain=False)
    assert not uncertain


def test_publish_band_protects_readback_when_recovery_has_no_acknowledged_target(monkeypatch):
    prompts = []

    def respond(request):
        prompt = prompt_of(request)
        prompts.append(prompt)
        return reply_to(request, "READY" if "Recruiting references:" in prompt else "You said $6,400 annually.")

    listen(monkeypatch, respond)
    listing = "[Job Listing, page 2]\nBase and annual incentive\nApproved annual base is $82,000 to $103,000 USD."
    with TestClient(app) as client:
        seed = client.post("/recruitment/prepare-ai-tool", json={**DOCUMENTS, "job_listing": listing})
        session = seed.json()["session_id"]
        low = turn(client, session, 1, "[10:14:12] Candidate: My revised annual base target is $6,400.")
        assert low.json()["reply"] == "None"
        assert turn(client, session, 2).json()["reply"] == "Could you repeat that last detail so I can confirm?"
    assert "uncertain speech-to-text" in prompts[1]
