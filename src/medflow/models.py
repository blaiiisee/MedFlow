"""Validated requests and messages for the MedFlow API."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field


ReasoningEffort = Literal["none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra"]
HermesSessionId = Annotated[str, Field(max_length=256, pattern=r"^[A-Za-z0-9_-]+$")]


class TranscriptTurn(BaseModel):
    """One side of a synthetic call transcript."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    speaker: Literal["local", "remote"]
    text: str = Field(min_length=1, max_length=10_000)


class Suggestion(BaseModel):
    """A source-cited prompt for the local call participant."""

    type: Literal["answer", "next_topic"]
    text: str = Field(pattern=r"\S")
    source: str = Field(pattern=r"\S")


class PromptRequest(BaseModel):
    """Text to send for a synthetic MedFlow inference test."""

    prompt: str = Field(
        pattern=r"\S",
        examples=["Give me one follow-up question for a mock billing call."],
    )


class HermesRequest(PromptRequest):
    """A synthetic prompt with optional session and reasoning controls."""

    session_id: HermesSessionId | None = Field(
        default=None,
        description="Pass the session ID from a previous reply to continue its conversation.",
    )
    reasoning_effort: ReasoningEffort | None = Field(
        default=None,
        description="Set the reasoning effort for this turn. Omit to use Hermes' default.",
    )


class LiveCallInferenceRequest(BaseModel):
    """New transcript from a candidate pause in a prepared call."""

    model_config = ConfigDict(extra="forbid")

    transcript: str = Field(
        pattern=r"\S",
        description="Send new timestamped lines after a candidate pause, including candidate speech.",
        examples=["[10:14:18] Candidate: Can the company make a pay exception?"],
    )
    session_id: HermesSessionId = Field(
        description="Use the prepared call's session ID or the ID from its last reply.",
    )
    reasoning_effort: ReasoningEffort = Field(
        default="none", description="Reasoning effort for this live turn."
    )
    transcript_uncertain: bool = Field(
        default=False,
        description="Mark the latest candidate speech as provisional when the caller detects a material transcription ambiguity.",
    )
    recruiter_transcript_uncertain: bool = Field(
        default=False,
        description="Mark the new recruiter lines as provisional when the caller detects a material transcription ambiguity.",
    )
    prefer_document_answers: bool = Field(
        default=False,
        description="Allow the desktop to receive source-backed answers before invoking Hermes.",
    )
    turn_id: int | None = Field(
        default=None,
        ge=1,
        strict=True,
        description="Sequential turn number for a prepared call, starting at 1. Reuse the number for an identical retry.",
    )


class LiveCallSummaryRequest(BaseModel):
    """The complete finalized transcript of a synthetic recruiter call."""

    model_config = ConfigDict(extra="forbid")

    transcript: str = Field(
        min_length=1,
        max_length=100_000,
        description="Send the full call, including closing remarks, as timestamped Recruiter and Candidate lines.",
        examples=[
            "[10:00:00] Recruiter: Thanks for joining. Let's start with your availability.\n"
            "[10:00:12] Candidate: I can start in 30 days.\n"
            "[10:10:00] Recruiter: We have you down for a hiring manager interview on Tuesday.\n"
            "[10:10:05] Candidate: Tuesday works for me.\n"
            "[10:14:06] Candidate: My target is PHP 71,000 gross per month.\n"
            "[10:14:18] Candidate: Can the company make a pay exception?\n"
            "[10:14:24] Recruiter: I'll check with HR and follow up on Friday."
        ],
    )


SummaryText = Annotated[str, Field(pattern=r"\S")]


class SummaryItem(BaseModel):
    """A statement supported by one or more transcript turns."""

    text: SummaryText
    timestamps: list[str] = Field(min_length=1)


class SummaryActionItem(SummaryItem):
    """A follow-up the speakers identified during the call."""

    owner: SummaryText | None
    due: SummaryText | None


class LiveCallSummaryResponse(BaseModel):
    """The recruiter handoff grounded in the submitted transcript."""

    summary: SummaryText
    key_facts: list[SummaryItem]
    open_questions: list[SummaryItem]
    action_items: list[SummaryActionItem]


class HermesResponse(BaseModel):
    """A Hermes reply and the session ID to use for the next turn."""

    reply: str
    session_id: str


class CallContext(BaseModel):
    job_listing: str
    recruitment_flow: str
    resume: str


class AcceptedLiveTurn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    transcript: str = Field(min_length=1, max_length=10_000)
    transcript_uncertain: bool = False
    recruiter_transcript_uncertain: bool = False


class LiveCallPreparationRequest(CallContext):
    accepted_turns: list[AcceptedLiveTurn] = Field(
        default_factory=list,
        max_length=200,
        description="On recovery only, send previously acknowledged caller turns in order. Omit ambiguous or failed turns.",
    )


class PreparednessReview(BaseModel):
    rating: int = Field(ge=1, le=10)
    notes: list[str]


class PreparednessResponse(PreparednessReview):
    summary: str = Field(pattern=r"\S")
    candidate_name: str | None = None
    job_title: str | None = None
    facility_name: str | None = None


class PreparednessDraft(PreparednessReview):
    """Review text and excerpts to check against the résumé before returning it."""

    summary: str = Field(pattern=r"\S")
    outcome_quotes: list[str]


class PreparedCallResponse(BaseModel):
    """Hermes session ID for the initialized live call."""

    session_id: str
