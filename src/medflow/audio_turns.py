"""Schedule one turn per committed pause and keep listening afterwards."""

import re
from dataclasses import dataclass, field
from typing import Literal

PauseEvent = Literal["speech_started", "speech_resumed", "speculate", "commit"]
DURATION_FOLLOWUP = re.compile(r"^(?:and|also)[, ]+(?:how long|for how long|how many minutes|how much time)\b", re.I)


def restore_duration_question(text: str) -> str:
    """Restore a question mark on an unambiguous duration follow-up."""
    if DURATION_FOLLOWUP.match(text) and not text.endswith(("?", "...", "…", "!")):
        return text.removesuffix(".") + "?"
    return text


@dataclass
class PauseScheduler:
    silence_frames: int
    speculation_frames: int | None = None
    active: bool = field(init=False, default=False)
    quiet_frames: int = field(init=False, default=0)

    def __post_init__(self) -> None:
        if self.silence_frames < 1:
            raise ValueError("The silence threshold must be positive.")
        if self.speculation_frames is not None and not 0 < self.speculation_frames < self.silence_frames:
            raise ValueError("Speculation must start before the silence threshold.")

    def observe(self, speech: bool) -> PauseEvent | None:
        if speech:
            event: PauseEvent | None = None
            if not self.active:
                event = "speech_started"
            elif self.quiet_frames:
                event = "speech_resumed"
            self.active = True
            self.quiet_frames = 0
            return event
        if not self.active:
            return None
        self.quiet_frames += 1
        if self.quiet_frames == self.silence_frames:
            self.active = False
            self.quiet_frames = 0
            return "commit"
        if self.quiet_frames == self.speculation_frames:
            return "speculate"
        return None
