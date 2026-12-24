"""What a claim still needs before decision review, by fixed rules (W3-01, W3-05).

No model, no writes: the same claim always gives the same list. The first rule that matches is
the next item:

1. Approved or denied: nothing, the claim is already decided.
2. Evidence received but not verified: our reviewer checks it. It comes before asking the
   customer, so nobody is asked for something we may already hold.
3. Fewer verified records than ``VERIFIED_EVIDENCE_REQUIRED``: the customer provides more.
4. Otherwise nothing is missing. That is never a hint to approve.

Coverage comes only from the claim's frozen snapshot. An amount that was not migrated is a job
for our own team; it is never a question for the customer and never filled in.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from app.domain import VERIFIED_EVIDENCE_REQUIRED, ClaimStatus, EvidenceStatus
from app.legacy.coverage import UnknownCoverageShape, coverage_view

DECIDED = frozenset({ClaimStatus.APPROVED, ClaimStatus.DENIED})
CHECK_THE_FORM = "Check the archived Polaris form. Don't use today's policy amounts."


class Who(StrEnum):
    """Who acts on an item."""

    CUSTOMER = "The customer"
    REVIEWER = "Our evidence reviewer"
    TEAM = "Our team"


class State(StrEnum):
    DECIDED = "decided"
    NOTHING_MISSING = "nothing_missing"
    ITEM_MISSING = "item_missing"


@dataclass(frozen=True, slots=True)
class Item:
    code: str
    title: str
    why: str
    who: Who
    sources: tuple[str, ...]
    """Records behind the item: an evidence number, CLAIM or COVERAGE."""


@dataclass(frozen=True, slots=True)
class MissingItems:
    state: State
    headline: str
    next_item: Item | None = None
    later: tuple[Item, ...] = ()
    team_items: tuple[Item, ...] = ()
    """Gaps in our own records. They never hold up the claim and never go to the customer."""
    verified: tuple[str, ...] = ()
    waiting: tuple[str, ...] = ()
    rejected: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Origin:
    """Who reported the claim, as far as the app knows (W3-04)."""

    from_partner: bool
    label: str
    partner: str | None = None
    has_other_version: bool = False


def _records(count: int) -> str:
    words = {1: "One more verified evidence record is", 2: "Two verified evidence records are"}
    return f"{words.get(count, f'{count} more verified evidence records are')} needed"


def _shortfall_item(count: int, *, after_review: bool, sources: tuple[str, ...]) -> Item:
    why = (
        f"A claim needs {VERIFIED_EVIDENCE_REQUIRED} verified evidence records before decision "
        "review, whatever the type of loss."
    )
    if after_review:
        why = f"This is still needed if the evidence above is verified. {why}"
    return Item("more_evidence", f"{_records(count)}.", why, Who.CUSTOMER, ("CLAIM", *sources))


def _team_items(claim: Mapping[str, Any]) -> tuple[Item, ...]:
    try:
        view = coverage_view(claim["coverage_snapshot"])
    except UnknownCoverageShape:
        return (
            Item(
                "coverage_unreadable",
                "The frozen coverage can't be read, so its amounts are unknown.",
                CHECK_THE_FORM,
                Who.TEAM,
                ("COVERAGE",),
            ),
        )
    items = []
    if view.no_limits:
        items.append(
            Item(
                "no_limits",
                "The frozen coverage has no limits, so they are unknown.",
                CHECK_THE_FORM,
                Who.TEAM,
                ("COVERAGE",),
            )
        )
    unknown = [line.label for line in (*view.lines, *view.deductibles) if line.amount_usd is None]
    if unknown:
        items.append(
            Item(
                "unknown_amounts",
                f"Not migrated, so unknown: {', '.join(unknown)}.",
                CHECK_THE_FORM,
                Who.TEAM,
                ("COVERAGE",),
            )
        )
    return tuple(items)


def find_missing(claim: Mapping[str, Any]) -> MissingItems:
    """Apply the rules to one claim as ``Repositories.get_claim`` returns it."""

    by_status: dict[str, tuple[str, ...]] = {
        status: tuple(
            sorted(
                item["evidence_number"] for item in claim["evidence"] if item["status"] == status
            )
        )
        for status in EvidenceStatus
    }
    verified = by_status[EvidenceStatus.VERIFIED]
    waiting = by_status[EvidenceStatus.RECEIVED]
    rejected = by_status[EvidenceStatus.REJECTED]
    common = {
        "team_items": _team_items(claim),
        "verified": verified,
        "waiting": waiting,
        "rejected": rejected,
    }

    if ClaimStatus(claim["status"]) in DECIDED:
        # Coverage we can't use at all belongs in the main message, or it is easy to miss here.
        gaps = [
            item.title
            for item in common["team_items"]
            if item.code in ("coverage_unreadable", "no_limits")
        ]
        headline = " ".join(["This claim is already decided, so nothing is asked for.", *gaps])
        return MissingItems(State.DECIDED, headline, **common)

    items: list[Item] = []
    if waiting:
        one = len(waiting) == 1
        items.append(
            Item(
                "verify_evidence",
                f"Check {', '.join(waiting)}.",
                f"{'It is' if one else 'They are'} received but not verified. We already hold "
                f"{'it' if one else 'them'}, so don't ask the customer again.",
                Who.REVIEWER,
                waiting,
            )
        )
    # Evidence waiting for review may still be verified, so only the rest is certain to be needed.
    shortfall = VERIFIED_EVIDENCE_REQUIRED - len(verified) - len(waiting)
    if shortfall > 0:
        items.append(
            _shortfall_item(shortfall, after_review=bool(waiting), sources=verified + rejected)
        )
    if not items:
        return MissingItems(
            State.NOTHING_MISSING, "Nothing is missing for decision review.", **common
        )
    return MissingItems(
        State.ITEM_MISSING, items[0].title, next_item=items[0], later=tuple(items[1:]), **common
    )


def still_needed(missing: MissingItems) -> int:
    """Records still to come, once everything waiting for review is verified."""

    return max(0, VERIFIED_EVIDENCE_REQUIRED - len(missing.verified) - len(missing.waiting))


COUNT_WORDS = {1: "one", 2: "two", 3: "three"}


def in_customer_words(missing: MissingItems) -> str:
    """What to ask a customer or partner for, without our internal terms."""

    count = still_needed(missing)
    more = " more" if missing.verified else ""
    things = "document or photo" if count == 1 else "documents or photos"
    return (
        f"{COUNT_WORDS.get(count, count)}{more} {things} showing what happened or what was damaged"
    )


def claim_origin(claim: Mapping[str, Any]) -> Origin:
    """Who reported the claim. A system account is never presented as a person."""

    submission = claim.get("partner_submission")
    if submission is None and claim.get("created_by_kind") == "person":
        return Origin(False, f"{claim['created_by_name']}, our service desk")
    submission = submission or {}
    return Origin(
        True,
        "Partner connection, no person recorded",
        partner=submission.get("reported_by"),
        has_other_version=bool(submission.get("conflict_count")),
    )
