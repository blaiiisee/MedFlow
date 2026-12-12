"""Recognize explicit interview and contact statements in recruiter transcripts."""

import re


_INTERVIEW = r"(?:the |this |that |my |your |an? )?(?:(?:next|proposed|scheduled|upcoming) )?interview"
_ACCEPT = re.compile(
    rf"^(?:yes[, ]+)?I (?:accept|agree to|will attend|can attend|confirm my attendance (?:at|for)) {_INTERVIEW}\b", re.I,
)
_WITHDRAW = re.compile(
    rf"^(?:(?:actually|sorry)[, ]+)?I (?:decline|cannot attend|can['’]t attend|won['’]t attend|"
    rf"will not attend|no longer accept|need to cancel) {_INTERVIEW}\b", re.I,
)
_QUALIFIED = re.compile(r"\b(?:if|unless|provided|assuming|might|maybe|tentatively|but|not)\b", re.I)
LINK_REQUEST = re.compile(
    r"^(?:and\s+)?(?:please\s+send(?: me)?|send me|I['’]d like)\s+(?:the|my|an?)\s+"
    r"(?:(?:interview|meeting|Google Meet|Teams|Zoom)\s+)?link\b", re.I,
)
_LINK_ONLY = re.compile(LINK_REQUEST.pattern + r"[.!]?$", re.I)
NO_EMPLOYER_CONTACT = re.compile(
    r"^(?:please\s+)?(?:do not|don['’]t|never)\s+(?:contact|call|email|reach out to)\s+my current employer[.!]?$",
    re.I,
)


def accepts_interview(text: str) -> bool:
    sentence = re.split(r"(?<=[.!?])\s+", text.strip(), maxsplit=1)[0]
    return bool(_ACCEPT.match(sentence) and not sentence.endswith("?") and not _QUALIFIED.search(sentence))


def is_interview_closing(text: str, accepted: bool) -> bool:
    """Recognize acceptance and its link request without swallowing other questions."""
    if accepted and _LINK_ONLY.fullmatch(text):
        return True
    if not accepts_interview(text):
        return False
    parts = re.split(r"(?<=[.!?])\s+", text.strip(), maxsplit=1)
    return len(parts) == 1 or bool(_LINK_ONLY.fullmatch(parts[1]))


def withdraws_interview(text: str) -> bool:
    return bool(_WITHDRAW.match(text))


def is_unsupported_link_reply(text: str, reply: str) -> bool:
    """Keep a request for a link from turning into a promise about scheduling or timing."""
    return bool(
        LINK_REQUEST.match(text) and re.search(
            r"\bsend\b.*\b(?:now|right away|immediately)\b|\byour scheduled\b", reply, re.I
        )
    )


def invents_booking(text: str, reply: str) -> bool:
    """Giving a preference or availability cannot book a meeting."""
    return bool(
        re.search(r"\b(?:prefer\w*|available|availability|works? for me|better for me)\b", text, re.I)
        and re.search(r"\b(?:I(?: have|['’]ve)? (?:scheduled|booked|confirmed)\b[^.!?]*\b(?:interview|meeting|slot)|"
                      r"(?:interview|meeting|slot) (?:is|has been) (?:scheduled|booked|confirmed))\b", reply, re.I)
    )
