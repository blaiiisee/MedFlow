"""Suggestion-generation boundary and its offline synthetic implementation."""

from collections.abc import Sequence
from typing import Protocol

from medflow.models import Suggestion, TranscriptTurn


class SuggestionGenerator(Protocol):
    """Interface for mock and future Ollama-backed suggestion generators."""

    async def generate(
        self,
        turn: TranscriptTurn,
        transcript: Sequence[TranscriptTurn],
    ) -> Suggestion:
        """Generate a suggestion for a remote transcript turn."""


class SyntheticSuggestionGenerator:
    """Deterministic, network-free suggestions backed by a tiny playbook."""

    _QUESTION_PREFIXES = (
        "can ",
        "could ",
        "do ",
        "does ",
        "how ",
        "is ",
        "may ",
        "should ",
        "what ",
        "when ",
        "where ",
        "which ",
        "who ",
        "why ",
        "will ",
        "would ",
    )

    async def generate(
        self,
        turn: TranscriptTurn,
        transcript: Sequence[TranscriptTurn],
    ) -> Suggestion:
        del transcript  # Reserved for a context-aware Ollama implementation.

        normalized_text = turn.text.casefold()
        is_question = turn.text.endswith("?") or normalized_text.startswith(
            self._QUESTION_PREFIXES
        )

        if is_question:
            return Suggestion(
                type="answer",
                text=(
                    "Acknowledge the question, provide the relevant synthetic "
                    "details, and confirm the next action."
                ),
                source="synthetic-playbook#answering-questions",
            )

        return Suggestion(
            type="next_topic",
            text=(
                "Confirm the caller's goal, then agree on an owner and a "
                "time-bound next step."
            ),
            source="synthetic-playbook#next-steps",
        )
