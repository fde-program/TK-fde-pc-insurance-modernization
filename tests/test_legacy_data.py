"""Mixed-generation data is a permanent constraint, not seed noise."""

from __future__ import annotations

import pytest

from app.db import connect
from app.legacy.coverage import UnknownCoverageShape, coverage_view
from tests.conftest import choose_role


def test_coverage_view_normalizes_both_generations():
    gen1 = coverage_view(
        {
            "schemaVersion": 1,
            "covLines": [{"cd": "DWEL", "lim": 33800000}, {"cd": "OS", "lim": 3380000}],
            "dedAmt": 150000,
        }
    )
    assert gen1.generation == 1
    assert [line.amount_usd for line in gen1.lines] == [338000, 33800]
    assert gen1.deductibles[0].amount_usd == 1500
    assert not gen1.unmigrated and gen1.max_limit_usd == 338000

    sentinel = coverage_view({"schemaVersion": 1, "covLines": [{"cd": "DWEL", "lim": 0}]})
    assert sentinel.unmigrated and sentinel.max_limit_usd is None

    gen2 = coverage_view(
        {"schema_version": 2, "dwelling": 420000, "other_structures": 42000, "deductible": 2500}
    )
    assert gen2.generation == 2
    assert gen2.max_limit_usd == 420000
    assert [line.label for line in gen2.deductibles] == ["All perils deductible"]

    with pytest.raises(UnknownCoverageShape):
        coverage_view({"schema_version": 3, "dwelling": 1})
    with pytest.raises(UnknownCoverageShape):
        coverage_view({"schemaVersion": 1, "covLines": [{"cd": "DWEL", "lim": "lots"}]})


@pytest.mark.parametrize(
    "raw",
    [
        {"schemaVersion": 9},
        {"schemaVersion": 2, "dwelling": 420000},
        {"schemaVersion": 1, "covLines": None},
        {"schemaVersion": 1, "covLines": ["DWEL"]},
        [],
        None,
    ],
)
def test_an_unknown_format_is_never_read_as_amounts(raw):
    with pytest.raises(UnknownCoverageShape):
        coverage_view(raw)


def test_a_snapshot_without_limits_says_so():
    assert coverage_view({"schema_version": 2}).no_limits
    assert coverage_view({"schemaVersion": 1}).no_limits
    assert not coverage_view({"schemaVersion": 1, "covLines": [{"cd": "DWEL", "lim": 0}]}).no_limits


def test_backfill_ledger_matches_the_unchecksummed_evidence(app):
    with connect(app.state.settings.database_path) as connection:
        remaining = connection.execute(
            "SELECT remaining_count, completed_at FROM backfill_jobs "
            "WHERE job_name = 'evidence-sha256-backfill'"
        ).fetchone()
        unchecksummed = connection.execute(
            "SELECT COUNT(*) AS count FROM evidence WHERE sha256 = ''"
        ).fetchone()["count"]
    assert remaining["completed_at"] is None
    assert remaining["remaining_count"] == unchecksummed == 2


def test_premigration_claim_renders_generation_one_snapshot(client):
    choose_role(client, "eli.brooks")
    page = client.get("/claims/JVM-CL-250871")
    assert page.status_code == 200
    assert "Older AS400 format" in page.text
    assert "$338,000" in page.text
    assert "Awaiting backfill" in page.text
    assert "AS400-771203" in page.text


def test_sentinel_claim_shows_unmigrated_limits_and_sentinel_case_ref(client):
    choose_role(client, "eli.brooks")
    page = client.get("/claims/JVM-CL-250902")
    assert "Not migrated" in page.text
    assert "AS400-000000" in page.text
    assert "never moved over from Polaris" in page.text


def test_expired_policy_blocks_new_notices_but_keeps_history(client):
    choose_role(client, "maya.chen")
    page = client.get("/policies/JVM-HO-17254")
    assert "Expired" in page.text
    assert "Record loss" not in page.text
    assert "JVM-CL-250871" in page.text

    page = client.get("/claims/new?policy_number=JVM-HO-17254")
    from tests.conftest import csrf_from

    blocked = client.post(
        "/claims",
        data={
            "csrf": csrf_from(page),
            "policy_number": "JVM-HO-17254",
            "incident_date": "2025-07-20",
            "loss_type": "Hail",
            "summary": "A new notice against the expired mirror row must be refused today.",
            "location": "Primary dwelling",
        },
        follow_redirects=True,
    )
    assert "An active policy is required" in blocked.text
