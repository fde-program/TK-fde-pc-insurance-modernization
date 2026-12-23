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
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from enum import StrEnum
from typing import Any

from app.modernization.claim_assistant import (
    _ANSWER_FIGURE_RE,
    _PACKET_FIGURE_RE,
    _figure_key,
    gives_decision_advice,
)
from app.modernization.claim_context import EMAIL_RE, PHONE_RE, REDACTED_NAME, Redactor
from app.modernization.claim_tools import LOOKUPS
from app.modernization.missing_items import (
    COUNT_WORDS,
    Item,
    MissingItems,
    Origin,
    Who,
    claim_origin,
    find_missing,
    in_customer_words,
    still_needed,
)
from app.modernization.request_agent import STANDARD, Ended, NextStepNote, RunResult
from app.modernization.request_memory import (
    PARTNER,
    RECIPIENTS,
    first_asked,
    request_id,
    usual_recipient,
)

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
    first_asked_on: str = ""
    """Set when this is a reminder: the day the first request was approved."""
    partner_text: str = field(default="", repr=False)
    """On a partner claim, the fixed note used if the adjuster chooses the partner."""


def kind_of(item: Item) -> Kind:
    return Kind.REQUEST if item.who is Who.CUSTOMER else Kind.INTERNAL


def _addressed_to(item: Item) -> str:
    return RECIPIENTS[usual_recipient(item)]


# --- Standard drafts --------------------------------------------------------------------------

# What a customer can send, by the app's evidence categories.
_EXAMPLES = {
    "photo_note": "photos of the damage",
    "estimate": "a repair estimate or invoice",
    "statement": "a written statement of what happened",
    "report": "a report, such as one from a contractor or the police",
}


def _held_categories(claim: Mapping[str, Any]) -> set[str]:
    return {item["category"] for item in claim["evidence"] if item["status"] != "REJECTED"}


def _long_date(iso: str) -> str:
    day = date.fromisoformat(iso[:10])
    return f"{day:%B} {day.day}, {day.year}"


def partner_note(
    claim: Mapping[str, Any], missing: MissingItems, earlier: Mapping[str, Any] | None = None
) -> str:
    """The note to a partner: the claim number and what we need, and nothing about the customer."""

    lines = [f"About claim {claim['claim_number']}, which came to us through your connection."]
    if earlier:
        lines.append(
            f"This is a reminder. We first asked for this on {_long_date(earlier['approved_at'])}."
        )
    if claim_origin(claim).has_other_version:
        lines.append(
            "You sent this claim again with different details. Those details are not on our "
            "record, so please send them to us and tell us which version is right."
        )
    lines += [
        f"We also need {in_customer_words(missing)}, if you have them."
        if claim_origin(claim).has_other_version
        else f"We need {in_customer_words(missing)}, if you have them.",
        "Please put the claim number on anything you send.",
        "Thank you,\nJuniper Vale Mutual Claims",
    ]
    return "\n\n".join(lines)


def standard_draft(
    claim: Mapping[str, Any],
    missing: MissingItems,
    requests: Sequence[Mapping[str, Any]] = (),
) -> Draft:
    item = missing.next_item
    if item is None:
        raise ValueError("Nothing is missing, so there is nothing to draft.")
    number = claim["claim_number"]
    needed = still_needed(missing)
    earlier = first_asked(claim, requests, item, usual_recipient(item))
    first_day = _long_date(earlier["approved_at"]) if earlier else ""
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
                f"After that, the claim will still need {COUNT_WORDS.get(needed, needed)} more "
                f"evidence {records}."
            )
        if earlier:
            lines.insert(0, f"Reminder: we first asked for this check on {first_day}.")
        text = "\n\n".join(lines)
    else:
        redact = _redactor(claim)
        loss = redact(claim["loss_type"]).strip().lower() or "loss"
        held = _held_categories(claim)
        examples = [text for key, text in _EXAMPLES.items() if key not in held]
        lines = [
            f"Dear {claim['holder_name']},",
            f"We are working on claim {number}, for the {loss} on "
            f"{_long_date(claim['incident_date'])}. "
            f"To continue, we need {in_customer_words(missing)}.",
        ]
        if earlier:
            lines.insert(1, f"This is a reminder. We first asked for this on {first_day}.")
        if examples:
            lines.append(f"For example: {'; '.join(examples)}.")
        lines += [
            f"Please put the claim number, {number}, on anything you send.",
            "Thank you,\nJuniper Vale Mutual Claims",
        ]
        text = "\n\n".join(lines)
    sources = (*item.sources, request_id(earlier)) if earlier else item.sources
    return Draft(kind_of(item), item.code, _addressed_to(item), text, sources)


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
_ASKED_BEFORE_RE = re.compile(
    r"\bremind\w*\b|\bfollow(?:ing)?[- ]?up\b"
    r"|\bwe(?:'ve| have)?\s+(?:\w+\s+){0,2}(?:asked|requested|wrote|written|contacted)\b"
    r"|\b(?:been|was|were) (?:asked|requested)\b.{0,40}\b(?:from you|before)\b"
    r"|\b(?:earlier|previous|prior|last|first|second) (?:request|letter|message|note)\b",
    re.I,
)
_CONTACT_RE = re.compile(r"https?://|\bwww\.|@", re.I)
# How to send things. We have no record of any channel, so the adjuster adds it.
_CHANNEL_RE = re.compile(
    r"\bportal\b|\breply(?:ing)? to this\b|\byour account\b|\busual (?:channel|way|route)\b"
    r"|\bby (?:e-?mail|post|mail|phone|text)\b",
    re.I,
)
# Telling a customer we hold something. Wrong when what we hold was rejected.
_WE_HOLD_RE = re.compile(
    r"\balready\b|\bon file\b|\bwe (?:hold|have your|have the|have received your)\b"
    r"|\bneed(?:ed)? again\b|\b(?:don't|do not|no) need to (?:re)?send\b",
    re.I,
)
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
# "Your estimate is on file, so please don't send it again" is fine.
_NOT_ASKING_RE = re.compile(r"\b(?:don't|do not|no need|needn't)\b", re.I)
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
        if not _ASK_RE.search(sentence) or _NOT_ASKING_RE.search(sentence):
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
    requests: Sequence[Mapping[str, Any]] = (),
) -> str:
    """The first rule the note breaks, as a key of ``request_agent.REASONS``, or ""."""

    item = missing.next_item
    text = note.note.strip().replace("\u2019", "'")
    # A lookup's name isn't a record. Listing one is harmless beside a real record.
    sources = _records_cited(note)
    cited = "\n".join(read.get(source, "") for source in sources)
    if item is None or not text or len(text) > MAX_NOTE_CHARS:
        return "draft_shape"
    if not sources or any(source not in read for source in sources):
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
    if _POLICY_TERM_RE.search(text) and not any("-DOC-" in source for source in sources):
        return "draft_policy_term"
    if origin.from_partner and _YOU_REPORTED_RE.search(text):
        return "draft_you_told_us"
    earlier = first_asked(claim, requests, item, usual_recipient(item))
    if earlier is None and _ASKED_BEFORE_RE.search(text):
        return "draft_false_reminder"
    if earlier is not None:
        first_day = date.fromisoformat(earlier["approved_at"][:10])
        if (first_day.year, first_day.month, first_day.day) not in _dates(
            text
        ) or not _ASKED_BEFORE_RE.search(text):
            return "draft_not_a_reminder"
    if _PERSONAL_RE.search(text):
        return "draft_other_item"
    if kind_of(item) is Kind.INTERNAL:
        if _TO_CUSTOMER_RE.search(text):
            return "draft_wrong_reader"
        # The next item is this evidence, so a note that doesn't name it is about something else.
        return "" if all(number in text for number in missing.waiting) else "draft_other_item"
    if not text.startswith(f"Dear {REDACTED_NAME}") or _TO_STAFF_RE.search(text):
        return "draft_wrong_reader"
    if _CHANNEL_RE.search(text):
        return "draft_contact_details"
    if any(item["status"] == "REJECTED" for item in claim["evidence"]) and _WE_HOLD_RE.search(text):
        return "draft_rejected_evidence"
    if not _ASK_RE.search(text):
        return "draft_other_item"
    counts = {
        _COUNT_WORDS.get(match["n"].lower()) or int(match["n"])
        for match in _COUNT_RE.finditer(text)
    }
    if counts - {still_needed(missing)}:
        return "draft_other_item"
    if _asks_for_held(text, claim):
        return "draft_already_held"
    needed = still_needed(missing)
    says = rf"{COUNT_WORDS.get(needed, needed)}|{needed}"
    if needed == 1:
        says += "|another|an additional|a further"
    if not re.search(rf"\b(?:{says})\b", text, re.I):
        return "draft_no_count"
    return ""


def _records_cited(note: NextStepNote) -> tuple[str, ...]:
    return tuple(dict.fromkeys(source for source in note.sources if source not in LOOKUPS))


def _system_names(claim: Mapping[str, Any], origin: Origin) -> tuple[str, ...]:
    creator = claim.get("created_by_name") if claim.get("created_by_kind") != "person" else None
    return tuple(name for name in (creator, origin.partner) if name)


def _redactor(claim: Mapping[str, Any]) -> Redactor:
    return Redactor(
        holder_name=claim.get("holder_name") or "",
        property_address=claim.get("property_address") or "",
    )


def with_draft(
    result: RunResult, claim: Mapping[str, Any], requests: Sequence[Mapping[str, Any]] = ()
) -> RunResult:
    """Add the draft the adjuster will see. ``claim`` and ``requests`` are read after the run.

    The AI's note is used only when every check passes. A run that failed, or a claim with
    nothing missing, never gets a draft.
    """

    if result.ended not in (Ended.NOTE_WRITTEN, Ended.STANDARD_DRAFT):
        return replace(result, note=None)
    missing = find_missing(claim)
    item = missing.next_item
    if item is None:  # decided or completed by someone else while the assistant was reading
        return replace(result, note=None, reason="", ended=Ended.NOTHING_TO_PREPARE)
    kind = kind_of(item)
    origin = claim_origin(claim)
    extras: dict[str, str] = {}
    if earlier := first_asked(claim, requests, item, usual_recipient(item)):
        extras["first_asked_on"] = earlier["approved_at"][:10]
    if kind is Kind.REQUEST and origin.from_partner:
        extras["partner_text"] = partner_note(
            claim, missing, first_asked(claim, requests, item, PARTNER)
        )
    standard = replace(standard_draft(claim, missing, requests), **extras)
    if result.note is None:
        return replace(result, draft=standard)
    note = result.note
    problem = problem_with(
        note, claim=claim, missing=missing, origin=origin, read=result.read, requests=requests
    )
    if problem:
        return replace(
            result,
            ended=Ended.STANDARD_DRAFT,
            engine=STANDARD,
            reason=problem,
            note=None,
            draft=standard,
        )
    # Our reviewer doesn't need the name, so an internal note never carries it.
    name = claim["holder_name"] if kind is Kind.REQUEST else "the policyholder"
    # The date was checked above; a customer just shouldn't have to read 2026-10-28.
    text = note.note.strip()
    if kind is Kind.REQUEST:
        text = _ISO_DATE_RE.sub(lambda match: _long_date(match.group()), text)
    draft = Draft(
        kind,
        item.code,
        _addressed_to(item),
        text.replace(REDACTED_NAME, name),
        _records_cited(note),
        by_ai=True,
        **extras,
    )
    return replace(result, note=None, draft=draft)
