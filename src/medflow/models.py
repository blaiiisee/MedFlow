"""Validated requests and messages for the MedFlow API."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class TranscriptTurn(BaseModel):
    """One side of a synthetic call transcript."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    speaker: Literal["local", "remote"]
    text: str = Field(min_length=1, max_length=10_000)


class Suggestion(BaseModel):
    """A source-cited prompt for the local call participant."""

    type: Literal["answer", "next_topic"]
    text: str
    source: str


class PromptRequest(BaseModel):
    """Text to send for a synthetic MedFlow inference test."""

    prompt: str = Field(
        pattern=r"\S",
        examples=["Give me one follow-up question for a mock billing call."],
    )
