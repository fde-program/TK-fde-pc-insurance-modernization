"""What was already asked for on one claim (W3-07).

The only memory is the requests an adjuster approved on this claim. It never says what is missing:
``find_missing`` works that out from the current record every time. It never says something was
received either, because the app can't tell which record answers which request.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from app.modernization.missing_items import Item, Who

POLICYHOLDER = "policyholder"
PARTNER = "partner"
REVIEWER = "reviewer"
RECIPIENTS = {
    POLICYHOLDER: "Policyholder",
    PARTNER: "The partner who reported it",
    REVIEWER: "Our evidence reviewer",
}
ASKED_FOR = {
    "more_evidence": "More documents or photos",
    "verify_evidence": "A check of evidence we hold",
}


def request_id(row: Mapping[str, Any]) -> str:
    return f"REQUEST-{row['id']}"


def usual_recipient(item: Item) -> str:
    return POLICYHOLDER if item.who is Who.CUSTOMER else REVIEWER


def first_asked(
    claim: Mapping[str, Any],
    requests: Sequence[Mapping[str, Any]],
    item: Item,
    recipient: str,
) -> Mapping[str, Any] | None:
    """The first approved request for this item to this reader, or None if this is the first.

    Asking someone else doesn't count, so nobody is reminded of a request they never got. A note
    about other evidence doesn't count either: all evidence in question must be older than it.
    """

    newest = ""
    if item.who is Who.REVIEWER:
        newest = max(
            (e["created_at"] for e in claim["evidence"] if e["evidence_number"] in item.sources),
            default="",
        )
    for row in requests:
        if (row["item"], row["recipient"]) == (item.code, recipient):
            if newest <= row["approved_at"]:
                return row
    return None


@dataclass(frozen=True, slots=True)
class AskedFor:
    what: str
    recipient: str
    approved_at: str
    approved_by: str
    run_number: str
    text: str
    since: tuple[tuple[str, str], ...]
    """Evidence added after the request, with its status. It may not be what was asked for."""


def already_asked(
    claim: Mapping[str, Any], requests: Sequence[Mapping[str, Any]]
) -> tuple[AskedFor, ...]:
    """The approved requests for the page, newest first."""

    return tuple(
        AskedFor(
            what=ASKED_FOR.get(row["item"], row["item"]),
            recipient=RECIPIENTS.get(row["recipient"], row["recipient"]),
            approved_at=row["approved_at"],
            approved_by=row["approved_by_name"],
            run_number=row["run_number"],
            text=row["approved_text"],
            since=tuple(
                (e["evidence_number"], e["status"].lower())
                for e in sorted(claim["evidence"], key=lambda e: e["evidence_number"])
                if e["created_at"] >= row["approved_at"]
            ),
        )
        for row in reversed(requests)
    )
