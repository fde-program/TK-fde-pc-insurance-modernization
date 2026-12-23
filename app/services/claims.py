from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from app.domain import (
    VERIFIED_EVIDENCE_REQUIRED,
    Actor,
    ClaimStatus,
    DomainError,
    assert_transition,
)
from app.legacy.coverage import UnknownCoverageShape, coverage_view
from app.repositories import Repositories
from app.services.common import next_number, record_audit, utc_now
from app.services.outbox import enqueue_payment_instruction


def parse_amount_cents(raw: str) -> int:
    try:
        cents = int(Decimal(raw.strip()) * 100)
    except (InvalidOperation, ValueError) as exc:
        raise DomainError("The approved amount must be a dollar figure.") from exc
    if cents <= 0:
        raise DomainError("The approved amount must be greater than zero.")
    return cents


@dataclass(slots=True)
class ClaimService:
    repositories: Repositories

    def create_claim(
        self,
        *,
        actor: Actor,
        policy_number: str,
        incident_date: str,
        loss_type: str,
        summary: str,
        location: str,
        connection: sqlite3.Connection | None = None,
    ) -> str:
        """Record first notice. An open caller transaction keeps bridge dedupe atomic."""
        if connection is not None:
            return self._create_claim(
                connection,
                actor=actor,
                policy_number=policy_number,
                incident_date=incident_date,
                loss_type=loss_type,
                summary=summary,
                location=location,
            )
        with self.repositories.write() as owned_connection:
            return self._create_claim(
                owned_connection,
                actor=actor,
                policy_number=policy_number,
                incident_date=incident_date,
                loss_type=loss_type,
                summary=summary,
                location=location,
            )

    def _create_claim(
        self,
        connection: sqlite3.Connection,
        *,
        actor: Actor,
        policy_number: str,
        incident_date: str,
        loss_type: str,
        summary: str,
        location: str,
    ) -> str:
        if not all(value.strip() for value in (incident_date, loss_type, summary, location)):
            raise DomainError("Every first-notice field is required.")
        if len(summary.strip()) < 20:
            raise DomainError("The loss summary must be at least 20 characters.")
        now = utc_now()
        policy = connection.execute(
            "SELECT * FROM policies WHERE policy_number = ? AND status = 'ACTIVE'",
            (policy_number,),
        ).fetchone()
        if policy is None:
            raise DomainError("An active policy is required before a claim can be created.")
        if incident_date < policy["effective_date"] or incident_date > policy["expiry_date"]:
            raise DomainError("The incident date is outside the policy term.")
        claim_number = next_number(
            connection, table="claims", column="claim_number", prefix="JVM-CL-"
        )
        legacy_case_ref = f"AS400-{884000 + int(claim_number[-3:])}"
        cursor = connection.execute(
            """
            INSERT INTO claims(
                claim_number, policy_id, incident_date, loss_type, summary, location,
                coverage_snapshot_json, status, assigned_actor_id, created_by, created_at,
                legacy_case_ref
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'SUBMITTED', 'eli.brooks', ?, ?, ?)
            """,
            (
                claim_number,
                policy["id"],
                incident_date,
                loss_type.strip(),
                summary.strip(),
                location.strip(),
                policy["coverage_json"],
                actor.id,
                now,
                legacy_case_ref,
            ),
        )
        connection.execute(
            """
            INSERT INTO claim_events(
                claim_id, event_type, from_status, to_status, note, actor_id, created_at
            ) VALUES (?, 'CLAIM_CREATED', NULL, 'SUBMITTED', ?, ?, ?)
            """,
            (cursor.lastrowid, "First notice of loss recorded.", actor.id, now),
        )
        record_audit(
            connection,
            actor_id=actor.id,
            action="claim.create",
            entity_type="claim",
            entity_id=claim_number,
            details={"policy_number": policy_number, "status": "SUBMITTED"},
            created_at=now,
        )
        return claim_number

    def transition(
        self,
        *,
        actor: Actor,
        claim_number: str,
        target: ClaimStatus,
        note: str,
    ) -> None:
        if len(note.strip()) < 8:
            raise DomainError("Add a short reason for the state change.")
        now = utc_now()
        with self.repositories.write() as connection:
            claim = connection.execute(
                "SELECT * FROM claims WHERE claim_number = ?", (claim_number,)
            ).fetchone()
            if claim is None:
                raise DomainError("Claim not found.")
            current = ClaimStatus(claim["status"])
            assert_transition(current, target)
            verified_count = connection.execute(
                "SELECT COUNT(*) AS count FROM evidence WHERE claim_id = ? AND status = 'VERIFIED'",
                (claim["id"],),
            ).fetchone()["count"]
            if target is ClaimStatus.READY_DECISION and verified_count < VERIFIED_EVIDENCE_REQUIRED:
                raise DomainError("Two verified evidence records are required for decision review.")
            if current is ClaimStatus.EVIDENCE_REQUIRED and target is ClaimStatus.UNDER_REVIEW:
                if verified_count < 1:
                    raise DomainError("Verify at least one evidence record before resuming review.")
            connection.execute(
                "UPDATE claims SET status = ? WHERE id = ?", (target.value, claim["id"])
            )
            connection.execute(
                """
                INSERT INTO claim_events(
                    claim_id, event_type, from_status, to_status, note, actor_id, created_at
                ) VALUES (?, 'STATUS_CHANGED', ?, ?, ?, ?, ?)
                """,
                (claim["id"], current.value, target.value, note.strip(), actor.id, now),
            )
            record_audit(
                connection,
                actor_id=actor.id,
                action="claim.transition",
                entity_type="claim",
                entity_id=claim_number,
                details={"from": current.value, "to": target.value, "note": note.strip()},
                created_at=now,
            )

    def decide(
        self,
        *,
        actor: Actor,
        claim_number: str,
        decision: ClaimStatus,
        reason: str,
        approved_amount: str = "",
    ) -> None:
        if decision not in {ClaimStatus.APPROVED, ClaimStatus.DENIED}:
            raise DomainError("Decision must be approved or denied.")
        if len(reason.strip()) < 20:
            raise DomainError("Decision rationale must be at least 20 characters.")
        amount_cents = 0
        if decision is ClaimStatus.APPROVED:
            if not approved_amount.strip():
                raise DomainError("An approval requires the settlement amount in dollars.")
            amount_cents = parse_amount_cents(approved_amount)
        now = utc_now()
        with self.repositories.write() as connection:
            claim = connection.execute(
                """
                SELECT c.*, p.policy_number FROM claims c
                JOIN policies p ON p.id = c.policy_id
                WHERE c.claim_number = ?
                """,
                (claim_number,),
            ).fetchone()
            if claim is None:
                raise DomainError("Claim not found.")
            if ClaimStatus(claim["status"]) is not ClaimStatus.READY_DECISION:
                raise DomainError("The claim must be ready for decision.")
            limit_check = "not-applicable"
            instruction_id = None
            if decision is ClaimStatus.APPROVED:
                limit_check = self._check_frozen_limit(claim, amount_cents)
                instruction_id = enqueue_payment_instruction(
                    connection,
                    claim_id=claim["id"],
                    claim_number=claim_number,
                    policy_number=claim["policy_number"],
                    legacy_case_ref=claim["legacy_case_ref"],
                    amount_cents=amount_cents,
                    approved_at=now,
                )
            connection.execute(
                """
                UPDATE claims
                SET status = ?, decision = ?, decision_reason = ?, decided_at = ?
                WHERE id = ?
                """,
                (decision.value, decision.value, reason.strip(), now, claim["id"]),
            )
            note = reason.strip()
            if instruction_id:
                note = f"{note} Payment instruction {instruction_id} queued."
            connection.execute(
                """
                INSERT INTO claim_events(
                    claim_id, event_type, from_status, to_status, note, actor_id, created_at
                ) VALUES (?, 'HUMAN_DECISION', 'READY_DECISION', ?, ?, ?, ?)
                """,
                (claim["id"], decision.value, note, actor.id, now),
            )
            details = {"decision": decision.value, "reason": reason.strip()}
            if decision is ClaimStatus.APPROVED:
                details.update(
                    {
                        "approved_amount_cents": amount_cents,
                        "limit_check": limit_check,
                        "payment_instruction": instruction_id,
                    }
                )
            record_audit(
                connection,
                actor_id=actor.id,
                action="claim.decide",
                entity_type="claim",
                entity_id=claim_number,
                details=details,
                created_at=now,
            )

    @staticmethod
    def _check_frozen_limit(claim, amount_cents: int) -> str:
        """Validate against the coverage frozen at first notice, never the live mirror."""
        try:
            view = coverage_view(json.loads(claim["coverage_snapshot_json"]))
        except UnknownCoverageShape as exc:
            raise DomainError(f"The frozen coverage snapshot is unreadable: {exc}") from exc
        max_limit = view.max_limit_usd
        if max_limit is None:
            # Generation-1 migration sentinel: the limit never left Polaris, so the
            # amount cannot be machine-checked. The audit trail records that gap.
            return "legacy-snapshot-unverified"
        if amount_cents > max_limit * 100:
            raise DomainError(
                "The approved amount exceeds the largest limit frozen at first notice "
                f"(${max_limit:,})."
            )
        return "within-frozen-limit"
