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


class HermesResponse(BaseModel):
    """A Hermes reply and the session ID to use for the next turn."""

    reply: str
    session_id: str


class CallContext(BaseModel):
    job_listing: str
    recruitment_flow: str
    resume: str


class PreparednessResponse(BaseModel):
    rating: int = Field(ge=1, le=10)
    notes: list[str]
    summary: str = Field(pattern=r"\S")


class PreparednessDraft(PreparednessResponse):
    """Review text and excerpts to check against the résumé before returning it."""

    outcome_quotes: list[str]


class PreparedCallResponse(BaseModel):
    """Hermes session ID for the initialized live call."""

    session_id: str
