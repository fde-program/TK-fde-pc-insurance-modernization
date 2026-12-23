"""Saves every run of the next-step assistant, so anyone can trace what it looked at (W3-02).

The route calls this; the assistant has no reference to it and can't write or change the record.
The run is saved before the assistant starts and completed when it ends, so a failed or
interrupted run still leaves its record. It holds record numbers, results and timings only.
"""

from __future__ import annotations

import json
from collections.abc import Callable

from app.domain import Actor, DomainError
from app.modernization.request_agent import Ended, RunResult
from app.repositories import Repositories
from app.services.common import next_number, utc_now


class AssistantRunService:
    def __init__(self, repositories: Repositories) -> None:
        self.repositories = repositories

    def record(
        self, *, actor: Actor, claim_number: str, work: Callable[[str], RunResult]
    ) -> tuple[str, RunResult]:
        """Save the run, do ``work(run_number)``, then save how it went. Returns both."""

        run_number = self._start(actor, claim_number)
        result = RunResult(Ended.ERROR)
        try:
            result = work(run_number)
        finally:
            self._finish(run_number, result)
        return run_number, result

    def _start(self, actor: Actor, claim_number: str) -> str:
        with self.repositories.write() as connection:
            claim = connection.execute(
                "SELECT id FROM claims WHERE claim_number = ?", (claim_number,)
            ).fetchone()
            if claim is None:
                raise DomainError("Claim not found.")
            run_number = next_number(
                connection, table="assistant_runs", column="run_number", prefix="JVM-RUN-"
            )
            connection.execute(
                """
                INSERT INTO assistant_runs(run_number, claim_id, actor_id, started_at, ended)
                VALUES (?, ?, ?, ?, ?)
                """,
                (run_number, claim["id"], actor.id, utc_now(), Ended.RUNNING.value),
            )
        return run_number

    def _finish(self, run_number: str, result: RunResult) -> None:
        with self.repositories.write() as connection:
            connection.execute(
                """
                UPDATE assistant_runs
                SET finished_at = ?, engine = ?, ended = ?, reason = ?, ai_calls = ?, tokens = ?,
                    duration_ms = ?
                WHERE run_number = ?
                """,
                (
                    utc_now(),
                    result.engine,
                    result.ended.value,
                    result.reason,
                    result.ai_calls,
                    result.usage.total_tokens,
                    result.duration_ms,
                    run_number,
                ),
            )
            connection.executemany(
                """
                INSERT INTO assistant_run_steps(
                    run_number, step_order, lookup, result, records_json, duration_ms
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        run_number,
                        order,
                        step.lookup,
                        step.result.value,
                        json.dumps(step.records),
                        step.duration_ms,
                    )
                    for order, step in enumerate(result.steps, 1)
                ],
            )
