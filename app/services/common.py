from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any


def utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def record_audit(
    connection: Any,
    *,
    actor_id: str,
    action: str,
    entity_type: str,
    entity_id: str,
    details: dict[str, Any],
    created_at: str | None = None,
) -> None:
    connection.execute(
        """
        INSERT INTO audit_log(
            actor_id, action, entity_type, entity_id, details_json, created_at
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            actor_id,
            action,
            entity_type,
            entity_id,
            json.dumps(details, sort_keys=True),
            created_at or utc_now(),
        ),
    )


def next_number(connection: Any, *, table: str, column: str, prefix: str) -> str:
    allowed = {
        ("claims", "claim_number"): 260000,
        ("evidence", "evidence_number"): 260000,
        ("payment_instructions", "instruction_id"): 0,
        ("assistant_runs", "run_number"): 0,
    }
    if (table, column) not in allowed:
        raise ValueError("Unsupported number sequence.")
    row = connection.execute(
        f"SELECT {column} FROM {table} ORDER BY id DESC LIMIT 1"  # noqa: S608
    ).fetchone()
    last = int(row[column].split("-")[-1]) if row else allowed[(table, column)]
    return f"{prefix}{last + 1:06d}"
