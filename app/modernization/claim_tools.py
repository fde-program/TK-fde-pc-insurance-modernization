"""The next-step assistant's five read-only lookups (W3-02, W3-08, ADR 0009).

``ClaimLookups`` is built for one claim and one signed-in person before a run starts. No lookup
takes a claim number or a person, so neither can be changed by anything the AI asks for. It is
given functions that read, never the repositories, so it holds no way to write. Each lookup
checks the person's permission again when it runs.

Every lookup has one of three results: found, nothing found, or failed. An empty reply counts as
failed: "we couldn't look" must never be read as "there is nothing there". Text is redacted by the
Week 1 allowlist and ``Redactor`` before it leaves this module, and is never logged.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import Any

from app.domain import Permission, can
from app.modernization import model_log
from app.modernization.claim_context import Redactor, build_claim_packet
from app.modernization.missing_items import Who, claim_origin, find_missing, in_customer_words
from app.modernization.policy_search import PolicySearch
from app.modernization.request_memory import first_asked, request_id, usual_recipient
from app.repositories import Repositories


class LookupStatus(StrEnum):
    FOUND = "found"
    NOTHING_FOUND = "nothing_found"
    FAILED = "failed"
    REFUSED = "refused"
    """The app did not run it: unknown, for another claim, or a repeat."""


@dataclass(frozen=True, slots=True)
class Lookup:
    label: str
    """How the page names it."""
    description: str
    """What the AI reads to choose it."""
    nothing: str
    unreadable: str


GET_CLAIM = "get_claim"
LIST_EVIDENCE = "list_evidence"
GET_MISSING_ITEMS = "get_missing_items"
GET_EARLIER_REQUESTS = "get_earlier_requests"
SEARCH_POLICY = "search_policy"
UNKNOWN_LOOKUP = "unknown_lookup"
"""Saved in place of a name the AI made up, so its text never reaches the record."""

LOOKUPS: dict[str, Lookup] = {
    GET_CLAIM: Lookup(
        "Claim and frozen coverage",
        "This claim's status, loss type, dates, summary, who reported it, and the coverage "
        "amounts frozen on it. Use it for the loss details.",
        "No claim details",
        "the claim",
    ),
    LIST_EVIDENCE: Lookup(
        "Evidence list",
        "Every evidence record on this claim: number, title, type, review status and text. "
        "Use it to see what we already hold.",
        "No evidence recorded on this claim",
        "the evidence",
    ),
    GET_MISSING_ITEMS: Lookup(
        "What's missing",
        "What this claim still needs, worked out by fixed rules: the next item, who acts on "
        "it, and anything after it. The note must be about the next item.",
        "Nothing to ask for on this claim",
        "what's missing",
    ),
    GET_EARLIER_REQUESTS: Lookup(
        "Earlier requests",
        "Requests an adjuster already approved on this claim, with dates. Use it to see "
        "whether the next item was already asked for.",
        "Nothing has been asked for on this claim before",
        "earlier requests",
    ),
    SEARCH_POLICY: Lookup(
        "Policy search",
        "Search the wording of this claim's own policy for a few plain words, such as "
        "'duties after a loss'. One search per note.",
        "No matching passage in this claim's policy",
        "the policy",
    ),
}
# Read in this order when the AI is not used, so a standard draft rests on the same records.
FIXED_ORDER = (GET_CLAIM, LIST_EVIDENCE, GET_MISSING_ITEMS, GET_EARLIER_REQUESTS)
POLICY_PASSAGES = 3


@dataclass(frozen=True, slots=True)
class LookupReply:
    status: LookupStatus
    records: tuple[str, ...] = ()
    content: Any = None

    def to_json(self) -> str:
        return json.dumps(
            {"result": self.status.value, "records": list(self.records), "content": self.content},
            ensure_ascii=False,
        )

    def texts(self) -> dict[str, str]:
        """Each record's own text, by id. What's missing names records but quotes none."""

        if self.status is not LookupStatus.FOUND:
            return {}
        if isinstance(self.content, list):
            return {item["id"]: json.dumps(item, ensure_ascii=False) for item in self.content}
        if isinstance(self.content, dict):
            return {key: self.content[key] for key in self.records if key in self.content}
        return {}

    @classmethod
    def from_json(cls, text: str) -> LookupReply:
        """Read a reply back. Anything empty or unexpected is a failed lookup."""

        try:
            data = json.loads(text)
            status = LookupStatus(data["result"])
            records = tuple(data["records"])
            if all(isinstance(item, str) for item in records):
                return cls(status, records, data["content"])
        except (ValueError, KeyError, TypeError):
            pass
        return cls(LookupStatus.FAILED)


class LookupDenied(PermissionError):
    """The signed-in person may not read this claim, or another claim was asked for."""


class _OneClaim:
    """Reads one claim. Any other claim number is refused."""

    __slots__ = ("_number", "_read")

    def __init__(self, number: str, read: Callable[[str], dict | None]) -> None:
        self._number = number
        self._read = read

    def get_claim(self, claim_number: str) -> dict | None:
        if claim_number != self._number:
            raise LookupDenied("Another claim was asked for.")
        return self._read(claim_number)


class ClaimLookups:
    def __init__(
        self,
        *,
        claim_number: str,
        read_claim: Callable[[str], dict | None],
        read_requests: Callable[[str], list[dict]],
        may_read: Callable[[], bool],
        policy_search: PolicySearch,
    ) -> None:
        self._number = claim_number
        self._claims = _OneClaim(claim_number, read_claim)
        self._read_requests = read_requests
        self._may_read = may_read
        self._policy_search = policy_search

    @classmethod
    def for_person(
        cls,
        repositories: Repositories,
        *,
        claim_number: str,
        actor_id: str,
        policy_search: PolicySearch,
    ) -> ClaimLookups:
        def may_read() -> bool:
            actor = repositories.get_actor(actor_id)
            return actor is not None and all(
                can(actor.role, permission)
                for permission in (Permission.VIEW_CLAIM, Permission.PREPARE_REQUEST)
            )

        return cls(
            claim_number=claim_number,
            read_claim=repositories.get_claim,
            read_requests=repositories.list_claim_requests,
            may_read=may_read,
            policy_search=policy_search,
        )

    def run(self, name: str, query: str = "") -> LookupReply:
        """Run one lookup. Never raises: whatever goes wrong is a failed lookup."""

        try:
            if not self._may_read():
                raise LookupDenied("This person may not read the claim.")
            match name:
                case "get_claim":
                    return self._claim()
                case "list_evidence":
                    return self._evidence()
                case "get_missing_items":
                    return self._missing()
                case "get_earlier_requests":
                    return self._requests()
                case "search_policy":
                    return self._policy(query)
            raise KeyError("unknown lookup")
        except Exception as exc:
            # The error type only: a message could hold claim text.
            model_log.logger.warning(
                "lookup FAILED name=%s error=%s",
                name if name in LOOKUPS else UNKNOWN_LOOKUP,
                type(exc).__name__,
            )
            return LookupReply(LookupStatus.FAILED)

    def _load(self) -> dict:
        claim = self._claims.get_claim(self._number)
        if not claim:
            raise LookupError("The claim came back empty.")
        return claim

    def _packet(self):
        # With a policy search and no question, the packet holds no policy wording.
        packet = build_claim_packet(
            self._claims,  # type: ignore[arg-type]  # only get_claim is used
            self._number,
            policy_search=self._policy_search,
        )
        if packet is None:
            raise LookupError("The claim came back empty.")
        return packet

    def _claim(self) -> LookupReply:
        origin = claim_origin(self._load())
        sources = [item for item in self._packet().sources if item.kind in ("claim", "coverage")]
        content = {item.source_id: item.text for item in sources}
        content["reported_by"] = (
            "a partner connection; no person is recorded" if origin.from_partner else "our desk"
        )
        return LookupReply(LookupStatus.FOUND, tuple(item.source_id for item in sources), content)

    def _evidence(self) -> LookupReply:
        sources = [item for item in self._packet().sources if item.kind == "evidence"]
        if not sources:
            return LookupReply(LookupStatus.NOTHING_FOUND, (), LOOKUPS[LIST_EVIDENCE].nothing)
        return LookupReply(
            LookupStatus.FOUND,
            tuple(item.source_id for item in sources),
            [{"id": item.source_id, "title": item.title, "text": item.text} for item in sources],
        )

    def _missing(self) -> LookupReply:
        claim = self._load()
        found = find_missing(claim)
        if found.next_item is None:
            return LookupReply(LookupStatus.NOTHING_FOUND, (), found.headline)
        items = (found.next_item, *found.later)
        earlier = first_asked(claim, self._earlier_requests(), items[0], usual_recipient(items[0]))

        def view(item) -> dict:
            return {
                "item": item.title,
                "why": item.why,
                "who_acts": item.who.value,
                "sources": list(item.sources),
            }

        extras = {}
        if items[0].who is Who.CUSTOMER:
            extras["ask_the_customer_for"] = in_customer_words(found)
        if earlier:
            extras["first_asked_on"] = earlier["approved_at"][:10]
            extras["first_asked_in"] = request_id(earlier)
        return LookupReply(
            LookupStatus.FOUND,
            tuple(dict.fromkeys(source for item in items for source in item.sources)),
            {
                "next": {**view(items[0]), **extras},
                "after_that": [view(item) for item in items[1:]],
            },
        )

    def _earlier_requests(self) -> list[dict]:
        rows = self._read_requests(self._number)
        if rows is None:
            raise LookupError("Earlier requests came back empty.")
        return rows

    def _requests(self) -> LookupReply:
        rows = self._earlier_requests()
        if not rows:
            nothing = LOOKUPS[GET_EARLIER_REQUESTS].nothing
            # Without the second sentence, the AI often told the customer so.
            return LookupReply(
                LookupStatus.NOTHING_FOUND, (), f"{nothing}. Leave this out of the note."
            )
        # Never the wording: the adjuster may have typed in someone else's name, and the redactor
        # only knows the policyholder's. These fields are all fixed codes, dates and numbers.
        return LookupReply(
            LookupStatus.FOUND,
            tuple(request_id(row) for row in rows),
            [
                {
                    "id": request_id(row),
                    "kind": row["kind"],
                    "item": row["item"],
                    "asked_of": row["recipient"],
                    "approved_on": row["approved_at"][:10],
                    "note": "Asked for. This does not mean it was received.",
                }
                for row in rows
            ],
        )

    def _policy(self, query: str) -> LookupReply:
        claim = self._load()
        redact = _redactor(claim)
        # Re-ranking stays off here whatever the page uses: fewer AI calls (design, section 2).
        result = self._policy_search.search(
            claim["policy_number"],
            date.fromisoformat(claim["incident_date"]),
            query,
            redact=redact,
            limit=POLICY_PASSAGES,
            rerank=False,
        )
        if not result.hits:
            return LookupReply(LookupStatus.NOTHING_FOUND, (), LOOKUPS[SEARCH_POLICY].nothing)
        return LookupReply(
            LookupStatus.FOUND,
            tuple(hit.passage.passage_id for hit in result.hits),
            [
                {
                    "id": hit.passage.passage_id,
                    "title": hit.passage.label,
                    "text": redact(hit.passage.text),
                }
                for hit in result.hits
            ],
        )


def _redactor(claim: Mapping[str, Any]) -> Redactor:
    return Redactor(
        holder_name=claim.get("holder_name") or "",
        property_address=claim.get("property_address") or "",
    )
