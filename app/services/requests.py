"""Saves the note an adjuster approved (W3-06). The assistant has no reference to this.

Drafts aren't stored. The form carries a token that ties a draft to its run, its claim, the person
who prepared it, the claim as it was then and its next step. The token is worked out again when
they approve, so a changed claim, another person or a made-up run number never matches.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from collections.abc import Mapping, Sequence
from typing import Any

from app.domain import Actor, DomainError, Permission, can
from app.modernization.missing_items import MissingItems, State, claim_origin, find_missing
from app.modernization.request_draft import Kind, kind_of, partner_note
from app.modernization.request_memory import (
    PARTNER,
    POLICYHOLDER,
    RECIPIENTS,
    REVIEWER,
    first_asked,
)
from app.repositories import Repositories
from app.services.common import record_audit, utc_now

MAX_TEXT_CHARS = 4000


class RequestService:
    def __init__(self, repositories: Repositories, *, secret: str) -> None:
        self.repositories = repositories
        self._secret = secret.encode()

    def draft_token(
        self,
        *,
        actor: Actor,
        run_number: str,
        claim: Mapping[str, Any],
        requests: Sequence[Mapping[str, Any]],
    ) -> str:
        """Ties a draft to this run, person, claim and next step as they are now."""

        next_item = find_missing(claim).next_item
        state = [
            "draft",
            run_number,
            actor.id,
            claim["claim_number"],
            claim["status"],
            claim["holder_name"],
            sorted((e["evidence_number"], e["status"]) for e in claim["evidence"]),
            (claim.get("partner_submission") or {}).get("conflict_count"),
            [row["id"] for row in requests],
            next_item.code if next_item else None,
        ]
        return hmac.new(self._secret, json.dumps(state).encode(), hashlib.sha256).hexdigest()

    def approve(
        self,
        *,
        actor: Actor,
        claim_number: str,
        run_number: str,
        draft_id: str,
        recipient: str,
        text: str,
    ) -> bool:
        """Save the approved note. False when this draft was already approved (a second click)."""

        if not can(actor.role, Permission.APPROVE_REQUEST):
            raise DomainError("Only an adjuster can approve a request.")
        with self.repositories.write() as connection:
            # The write lock is held, so nothing read below can change before it is saved.
            claim = self.repositories.get_claim(claim_number)
            if claim is None:
                raise DomainError("Claim not found.")
            requests = self.repositories.list_claim_requests(claim_number)
            if any(row["draft_id"] == draft_id for row in requests):
                return False
            missing = find_missing(claim)
            if missing.state is State.DECIDED:
                raise DomainError("This claim is already decided, so nothing can be asked for.")
            expected = self.draft_token(
                actor=actor, run_number=run_number, claim=claim, requests=requests
            )
            if missing.next_item is None or not hmac.compare_digest(
                expected.encode(), draft_id.encode()
            ):
                raise DomainError(
                    "This claim changed after the draft was made. Prepare the next step again."
                )
            recipient = _confirmed_recipient(claim, missing, recipient)
            if recipient == PARTNER:
                # Always our own wording, whatever the form sent: no policyholder details.
                earlier = first_asked(claim, requests, missing.next_item, PARTNER)
                text = partner_note(claim, missing, earlier)
            text = text.replace("\r\n", "\n")
            if not text.strip():
                raise DomainError("The request is empty. Prepare the next step again.")
            if len(text) > MAX_TEXT_CHARS:
                raise DomainError(f"The request is longer than {MAX_TEXT_CHARS} characters.")
            kind = kind_of(missing.next_item)
            now = utc_now()
            cursor = connection.execute(
                """
                INSERT INTO claim_requests(
                    claim_id, kind, item, recipient, approved_text, approved_by, approved_at,
                    run_number, draft_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    claim["id"],
                    kind.value,
                    missing.next_item.code,
                    recipient,
                    text,
                    actor.id,
                    now,
                    run_number,
                    draft_id,
                ),
            )
            # The timeline says what and who for. The wording stays in claim_requests only.
            connection.execute(
                """
                INSERT INTO claim_events(
                    claim_id, event_type, from_status, to_status, note, actor_id, created_at
                ) VALUES (?, ?, NULL, NULL, ?, ?, ?)
                """,
                (
                    claim["id"],
                    "REQUEST_APPROVED" if kind is Kind.REQUEST else "INTERNAL_NOTE_APPROVED",
                    f"For: {RECIPIENTS[recipient]}. {missing.next_item.title} Not sent. "
                    f"Prepared in {run_number}.",
                    actor.id,
                    now,
                ),
            )
            record_audit(
                connection,
                actor_id=actor.id,
                action="request.approve",
                entity_type="claim_request",
                entity_id=f"REQUEST-{cursor.lastrowid}",
                details={
                    "claim_number": claim_number,
                    "kind": kind.value,
                    "item": missing.next_item.code,
                    "recipient": recipient,
                    "run_number": run_number,
                },
                created_at=now,
            )
        return True


def _confirmed_recipient(claim: Mapping[str, Any], missing: MissingItems, chosen: str) -> str:
    """Internal notes always go to our reviewer. For a request, the adjuster must have chosen."""

    if kind_of(missing.next_item) is Kind.INTERNAL:
        return REVIEWER
    allowed = {POLICYHOLDER, PARTNER} if claim_origin(claim).from_partner else {POLICYHOLDER}
    if chosen not in allowed:
        raise DomainError("Choose who the request is for, then approve it.")
    return chosen
