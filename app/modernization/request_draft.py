"""Draft notes for the next missing item: standard wording, and checks on the AI's (W3-03).

Fixed code picks the kind of note and who it is for. The AI only writes the words, and its words
reach the page only if every check here passes; otherwise the adjuster gets the standard draft
and the reason. The checks look for known patterns, so they are deliberately strict: a wrong
refusal costs a standard draft, a wrong pass could reach a customer. They can't catch every bad
sentence, which is why an adjuster reads every draft.

The policyholder's name is filled in here, after the AI is done. Nothing is saved or sent.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date
from enum import StrEnum
from typing import Any

from app.domain import VERIFIED_EVIDENCE_REQUIRED
from app.modernization.claim_assistant import (
    _ANSWER_FIGURE_RE,
    _PACKET_FIGURE_RE,
    _figure_key,
    gives_decision_advice,
)
from app.modernization.claim_context import EMAIL_RE, PHONE_RE, REDACTED_NAME, Redactor
from app.modernization.missing_items import (
    Item,
    MissingItems,
    Origin,
    Who,
    claim_origin,
    find_missing,
)
from app.modernization.request_agent import STANDARD, Ended, NextStepNote, RunResult

MAX_NOTE_CHARS = 1500


class Kind(StrEnum):
    REQUEST = "request"
    INTERNAL = "internal_note"


@dataclass(frozen=True, slots=True)
class Draft:
    kind: Kind
    item: str
    """The missing item's code."""
    addressed_to: str
    text: str = field(repr=False)
    sources: tuple[str, ...]
    by_ai: bool = False


def kind_of(item: Item) -> Kind:
    return Kind.REQUEST if item.who is Who.CUSTOMER else Kind.INTERNAL


def _addressed_to(item: Item) -> str:
    return "Policyholder" if item.who is Who.CUSTOMER else item.who.value


# --- Standard drafts --------------------------------------------------------------------------

_COUNTS = {1: "one", 2: "two", 3: "three"}
# What a customer can send, by the app's evidence categories.
_EXAMPLES = {
    "photo_note": "photos of the damage",
    "estimate": "a repair estimate or invoice",
    "statement": "a written statement of what happened",
    "report": "a report, such as one from a contractor or the police",
}


def still_needed(missing: MissingItems) -> int:
    return max(0, VERIFIED_EVIDENCE_REQUIRED - len(missing.verified) - len(missing.waiting))


def _held_categories(claim: Mapping[str, Any]) -> set[str]:
    return {item["category"] for item in claim["evidence"] if item["status"] != "REJECTED"}


def _long_date(iso: str) -> str:
    day = date.fromisoformat(iso)
    return f"{day:%B} {day.day}, {day.year}"


def standard_draft(claim: Mapping[str, Any], missing: MissingItems) -> Draft:
    item = missing.next_item
    if item is None:
        raise ValueError("Nothing is missing, so there is nothing to draft.")
    number = claim["claim_number"]
    needed = still_needed(missing)
    if kind_of(item) is Kind.INTERNAL:
        one = len(missing.waiting) == 1
        lines = [
            f"Please check {', '.join(missing.waiting)} on claim {number}. "
            f"{'It has' if one else 'They have'} been received but not verified, so we shouldn't "
            f"ask the customer for {'it' if one else 'them'} again."
        ]
        if needed:
            records = "record" if needed == 1 else "records"
            lines.append(
                f"After that, the claim will still need {_COUNTS.get(needed, needed)} more "
                f"evidence {records}."
            )
        text = "\n\n".join(lines)
    else:
        redact = _redactor(claim)
        loss = redact(claim["loss_type"]).strip().lower() or "loss"
        held = _held_categories(claim)
        examples = [text for key, text in _EXAMPLES.items() if key not in held]
        things = "document or photo" if needed == 1 else "documents or photos"
        lines = [
            f"Dear {claim['holder_name']},",
            f"We are working on claim {number}, for the {loss} on "
            f"{_long_date(claim['incident_date'])}. To continue, we need "
            f"{_COUNTS.get(needed, needed)} more {things} showing what happened or what was "
            "damaged.",
        ]
        if examples:
            lines.append(f"For example: {'; '.join(examples)}.")
        lines += [
            f"Please put the claim number, {number}, on anything you send.",
            "Thank you,\nJuniper Vale Mutual Claims",
        ]
        text = "\n\n".join(lines)
    return Draft(kind_of(item), item.code, _addressed_to(item), text, item.sources)


# --- Checks on the AI's words -----------------------------------------------------------------

_MONTHS = {
    name: number
    for number, names in enumerate(
        (
            "january jan",
            "february feb",
            "march mar",
            "april apr",
            "may",
            "june jun",
            "july jul",
            "august aug",
            "september sept sep",
            "october oct",
            "november nov",
            "december dec",
        ),
        start=1,
    )
    for name in names.split()
}
_MONTH = "|".join(sorted(_MONTHS, key=len, reverse=True))
_ISO_DATE_RE = re.compile(r"\b(?P<y>\d{4})-(?P<m>\d{2})-(?P<d>\d{2})(?!\d)")
_US_DATE_RE = re.compile(r"\b(?P<m>\d{1,2})/(?P<d>\d{1,2})(?:/(?P<y>\d{4}|\d{2}))?\b")
_MONTH_DAY_RE = re.compile(
    rf"\b(?P<m>{_MONTH})\.?\s+(?P<d>\d{{1,2}})(?:st|nd|rd|th)?\b(?:,?\s+(?P<y>\d{{4}}))?", re.I
)
_DAY_MONTH_RE = re.compile(
    rf"\b(?P<d>\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?(?P<m>{_MONTH})\b\.?(?:,?\s+(?P<y>\d{{4}}))?",
    re.I,
)
_NUMBER = r"(?:\d+|a|an|one|two|three|four|five|six|seven|ten|fourteen|thirty|sixty|ninety|few)"
_DEADLINE_RE = re.compile(
    rf"\b{_NUMBER}\s+(?:business\s+|working\s+|calendar\s+)?(?:hours?|days?|weeks?|months?)\b"
    r"|\b(?:mon|tues|wednes|thurs|fri|satur|sun)day\b"
    r"|\b(?:tomorrow|today|tonight|deadline|due date|next (?:week|month)|end of (?:the )?\w+)\b"
    r"|\bno later than\b",
    re.I,
)
_MONEY_WORD_RE = re.compile(r"\b(?:dollars?|usd|cents)\b|\d\s*(?:%|percent\b|k\b)", re.I)

# Words that say or hint at cover, a decision or payment. A note about missing evidence needs
# none of them, so any use is refused.
_HINT_RE = re.compile(
    r"\b(?:cover(?:s|ed|age|ing)?|approv\w*|den(?:y|ies|ied|ial|ying)|declin\w*|pay(?:s|ing|able|"
    r"ments?|outs?)?|paid|reimburs\w*|settle\w*|compensat\w*|refund\w*|eligib\w*|entitle\w*|"
    r"liab\w*|guarantee\w*|qualif\w*|likely|successful|good news|limits?|deductibles?)\b"
    r"|\breject\w*\b(?=.{0,20}\bclaim)|\bclaim\b.{0,20}\breject\w*"
    r"|\b(?:valid|strong|weak|good) claim\b"
    r"|\bwe(?:'ll| will| can) (?:repair|fix|replace|take care of)\b",
    re.I,
)
_POLICY_TERM_RE = re.compile(
    r"\b(?:policy|contract|terms|conditions?|clause|endorsement)\b.{0,40}"
    r"\b(?:requires?|required|says?|states?|asks?|obliges?|must|needs?|provides?)\b"
    r"|\b(?:under|required by|according to|as part of)\s+(?:the|your|this)\s+policy\b",
    re.I,
)
_SYSTEM_RE = re.compile(
    r"\bfnol\b|\b[\w-]*-bridge\b|\bpartner bridge\b|\bintake (?:bridge|connection|system)\b"
    r"|\bas400\b|\bpolaris\b|\blegacy (?:case|system|intake)\b",
    re.I,
)
_YOU_REPORTED_RE = re.compile(
    r"\byou(?:'ve| have)?\s+(?:\w+\s+){0,2}(?:told|reported|said|mentioned|described|informed|"
    r"notified|called|explained|stated|submitted|filed|let us know)\b"
    r"|\b(?:reported|told|described|submitted|filed) by you\b"
    r"|\byour (?:\w+ )?(?:call|report|description|account of)\b"
    r"|\b(?:thank you|thanks) for (?:\w+ )?(?:reporting|telling|letting|calling|notifying|"
    r"contacting|informing|submitting|filing|making)\b"
    r"|\b(?:thank you|thanks) for your (?:\w+ ){0,3}(?:claim|call|report|notice|message)\b",
    re.I,
)
_CONTACT_RE = re.compile(r"https?://|\bwww\.|@", re.I)
_PERSONAL_RE = re.compile(
    r"\b(?:bank|account number|routing|social security|ssn|passwords?|passcode|card number|"
    r"credit card|date of birth|licen[cs]e number|passport)\b",
    re.I,
)
_ASK_RE = re.compile(
    r"\b(?:send|provide|share|upload|submit|supply|forward|need|require|attach|email|mail)\b", re.I
)
_TO_CUSTOMER_RE = re.compile(
    r"\bdear\b|\byour (?:claim|policy|home|house|car|vehicle|property|damage|loss|statement|"
    r"photos?|roof|garage|kitchen)\b|\bplease (?:send|provide|share|upload|submit)\b(?! it to)"
    r"|\b(?:thank you|thanks) for (?:reporting|sending)\b",
    re.I,
)
_TO_STAFF_RE = re.compile(
    r"\b(?:the|this) (?:customer|policyholder|insured|claimant)\b|\bour (?:evidence )?reviewers?\b"
    r"|\binternal\b|\bverified\b|\bdecision review\b|\bnext (?:missing )?item\b"
    r"|\bevidence records?\b",
    re.I,
)
_COUNT_RE = re.compile(
    r"\b(?P<n>one|two|three|four|five|\d+)\s+(?:more\s+|additional\s+|further\s+|other\s+)?"
    r"(?:verified\s+)?(?:pieces?\s+of\s+)?(?:evidence|records?|documents?|items?|photos?|things)\b",
    re.I,
)
_COUNT_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5}
# Words that name each kind of evidence, to spot a request for a kind we already hold.
_HELD_WORDS = {
    "photo_note": r"photos?|photographs?|pictures?",
    "estimate": r"estimates?|quotes?",
    "statement": r"statements?",
    "report": r"reports?",
}
_ANOTHER_RE = re.compile(r"\b(?:another|additional|second|different|other|further|new)\b", re.I)
_RECORD_RE = re.compile(r"\bJVM-[A-Z]{2,}-[A-Z0-9-]*\d\b")
_PLACEHOLDER_RE = re.compile(r"\[[^\]]*\]")
_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+|\n+")


def _dates(text: str) -> set[tuple[int | None, int, int]]:
    found = set()
    for pattern in (_ISO_DATE_RE, _US_DATE_RE, _MONTH_DAY_RE, _DAY_MONTH_RE):
        for match in pattern.finditer(text):
            month = match["m"].lower()
            year = int(match["y"]) if match["y"] else None
            if year is not None and year < 100:
                year += 2000
            found.add((year, _MONTHS.get(month) or int(month), int(match["d"])))
    return found


def _unsupported_date(note: str, cited: str) -> bool:
    known = _dates(cited)
    without_year = {(month, day) for _, month, day in known}
    return any(
        (month, day) not in without_year if year is None else (year, month, day) not in known
        for year, month, day in _dates(note)
    )


def _unsupported_amount(note: str, cited: str) -> bool:
    known = {_figure_key(match) for match in _PACKET_FIGURE_RE.findall(cited)}
    if any(_figure_key(match) not in known for match in _ANSWER_FIGURE_RE.findall(note)):
        return True
    return any(
        match.group().lower() not in cited.lower() for match in _MONEY_WORD_RE.finditer(note)
    )


def _asks_for_held(note: str, claim: Mapping[str, Any]) -> bool:
    held = _held_categories(claim)
    titles = [item["title"].lower() for item in claim["evidence"] if item["status"] != "REJECTED"]
    for sentence in _SENTENCE_RE.split(note):
        if not _ASK_RE.search(sentence) or _ANOTHER_RE.search(sentence):
            continue
        if any(title and title in sentence.lower() for title in titles):
            return True
        if any(
            re.search(rf"\b(?:{words})\b", sentence, re.I)
            for category, words in _HELD_WORDS.items()
            if category in held
        ):
            return True
    return False


def problem_with(
    note: NextStepNote,
    *,
    claim: Mapping[str, Any],
    missing: MissingItems,
    origin: Origin,
    read: Mapping[str, str],
) -> str:
    """The first rule the note breaks, as a key of ``request_agent.REASONS``, or ""."""

    item = missing.next_item
    text = note.note.strip().replace("\u2019", "'")
    cited = "\n".join(read.get(source, "") for source in note.sources)
    if item is None or not text or len(text) > MAX_NOTE_CHARS:
        return "draft_shape"
    if not note.sources or any(source not in read for source in note.sources):
        return "draft_unread_record"
    known_records = {claim["claim_number"], claim["policy_number"], *read}
    if any(match not in known_records for match in _RECORD_RE.findall(text)):
        return "draft_unread_record"
    if _HINT_RE.search(text) or gives_decision_advice(text):
        return "draft_decision_hint"
    if _SYSTEM_RE.search(text):
        return "draft_system_name"
    if any(value and value.lower() in text.lower() for value in _system_names(claim, origin)):
        return "draft_system_name"
    if _CONTACT_RE.search(text) or EMAIL_RE.search(text) or PHONE_RE.search(text):
        return "draft_contact_details"
    if any(match != REDACTED_NAME for match in _PLACEHOLDER_RE.findall(text)):
        return "draft_blank"
    if _unsupported_amount(text, cited):
        return "draft_amount"
    if _unsupported_date(text, cited) or any(
        match.group().lower() not in cited.lower() for match in _DEADLINE_RE.finditer(text)
    ):
        return "draft_date"
    if _POLICY_TERM_RE.search(text) and not any("-DOC-" in source for source in note.sources):
        return "draft_policy_term"
    if origin.from_partner and _YOU_REPORTED_RE.search(text):
        return "draft_you_told_us"
    if kind_of(item) is Kind.INTERNAL:
        if _TO_CUSTOMER_RE.search(text):
            return "draft_wrong_reader"
        # The next item is this evidence, so a note that doesn't name it is about something else.
        return "" if all(number in text for number in missing.waiting) else "draft_other_item"
    if not text.startswith(f"Dear {REDACTED_NAME}") or _TO_STAFF_RE.search(text):
        return "draft_wrong_reader"
    if _PERSONAL_RE.search(text) or not _ASK_RE.search(text):
        return "draft_other_item"
    counts = {
        _COUNT_WORDS.get(match["n"].lower()) or int(match["n"])
        for match in _COUNT_RE.finditer(text)
    }
    if counts - {still_needed(missing)}:
        return "draft_other_item"
    return "draft_already_held" if _asks_for_held(text, claim) else ""


def _system_names(claim: Mapping[str, Any], origin: Origin) -> tuple[str, ...]:
    creator = claim.get("created_by_name") if claim.get("created_by_kind") != "person" else None
    return tuple(name for name in (creator, origin.partner) if name)


def _redactor(claim: Mapping[str, Any]) -> Redactor:
    return Redactor(
        holder_name=claim.get("holder_name") or "",
        property_address=claim.get("property_address") or "",
    )


def with_draft(result: RunResult, claim: Mapping[str, Any]) -> RunResult:
    """Add the draft the adjuster will see. ``claim`` is read again after the run.

    The AI's note is used only when every check passes. A run that failed, or a claim with
    nothing missing, never gets a draft.
    """

    if result.ended not in (Ended.NOTE_WRITTEN, Ended.STANDARD_DRAFT):
        return replace(result, note=None)
    missing = find_missing(claim)
    item = missing.next_item
    if item is None:  # decided or completed by someone else while the assistant was reading
        return replace(result, note=None, reason="", ended=Ended.NOTHING_TO_PREPARE)
    if result.note is None:
        return replace(result, draft=standard_draft(claim, missing))
    note = result.note
    problem = problem_with(
        note, claim=claim, missing=missing, origin=claim_origin(claim), read=result.read
    )
    if problem:
        return replace(
            result,
            ended=Ended.STANDARD_DRAFT,
            engine=STANDARD,
            reason=problem,
            note=None,
            draft=standard_draft(claim, missing),
        )
    kind = kind_of(item)
    # Our reviewer doesn't need the name, so an internal note never carries it.
    name = claim["holder_name"] if kind is Kind.REQUEST else "the policyholder"
    draft = Draft(
        kind,
        item.code,
        _addressed_to(item),
        note.note.strip().replace(REDACTED_NAME, name),
        tuple(dict.fromkeys(note.sources)),
        by_ai=True,
    )
    return replace(result, note=None, draft=draft)
