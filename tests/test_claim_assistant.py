from __future__ import annotations

import sqlite3
from datetime import date

import pytest

from app.modernization.claim_context import build_claim_packet
from app.modernization.policy_documents import document_for_loss

SEEDED_CLAIMS = (
    "JVM-CL-250871",
    "JVM-CL-250902",
    "JVM-CL-260014",
    "JVM-CL-260015",
    "JVM-CL-260016",
)


def _sensitive_values(database_path) -> list[str]:
    with sqlite3.connect(database_path) as connection:
        policies = connection.execute("SELECT holder_name, property_address FROM policies")
        values = []
        for name, address in policies:
            values.extend([name, *name.split(), address, address.split(",")[0]])
        refs = connection.execute("SELECT legacy_case_ref FROM claims").fetchall()
    return values + [ref for (ref,) in refs if ref]


@pytest.mark.parametrize("claim_number", SEEDED_CLAIMS)
def test_packet_never_contains_names_addresses_or_legacy_refs(app, claim_number):
    packet = build_claim_packet(app.state.repositories, claim_number)
    model_input = packet.to_model_input()
    for value in _sensitive_values(app.state.settings.database_path):
        assert value not in model_input, f"{value!r} leaked into the model input"
    assert "AS400" not in model_input
    for field in ("holder_name", "property_address", "legacy_case_ref", "location"):
        assert f"{field}:" not in model_input


def test_unmigrated_limit_stays_unknown_and_is_not_filled_from_current_policy(app):
    packet = build_claim_packet(app.state.repositories, "JVM-CL-250902")
    coverage = packet.source("COVERAGE").text
    assert "Dwelling: UNKNOWN" in coverage
    assert "Deductible: UNKNOWN" in coverage or "deductible: UNKNOWN" in coverage
    model_input = packet.to_model_input()
    # The current mirror and the policy declarations both say $365,000 for this policy.
    assert "365,000" not in model_input and "365000" not in model_input
    assert any("not migrated" in caveat for caveat in packet.caveats)
    assert any("unknown' placeholder" in caveat for caveat in packet.caveats)


def test_historical_snapshot_is_used_even_when_policy_has_newer_values(app):
    old = build_claim_packet(app.state.repositories, "JVM-CL-250871").source("COVERAGE").text
    # The claim's generation-1 snapshot froze $338,000; the current mirror also says $338,000
    # but the snapshot is the only source, read through app.legacy.coverage.
    assert "Snapshot generation: 1" in old
    assert "Dwelling: $338,000" in old


def test_policy_document_version_follows_the_loss_date():
    before = document_for_loss("JVM-HO-20481", date(2026, 10, 24))
    after = document_for_loss("JVM-HO-20481", date(2026, 10, 29))
    assert before.doc_id == "JVM-DOC-HO-20481-2026"
    assert after.doc_id == "JVM-DOC-HO-20481-2026-A1"
    assert document_for_loss("JVM-HO-20481", date(2027, 2, 1)) is None


def test_policy_document_sections_exclude_the_declarations_page(app):
    packet = build_claim_packet(app.state.repositories, "JVM-CL-260014")
    wording = [source for source in packet.sources if source.kind == "policy_wording"]
    assert wording, "expected policy wording sections"
    assert all("Named insured" not in source.text for source in wording)
    assert all("Declarations" not in source.title for source in wording)


def test_redactor_handles_polaris_name_format_and_legacy_refs():
    from app.modernization.claim_context import Redactor

    redact = Redactor(
        holder_name="NORTH, RILEY", property_address="707 MOSS HARBOR AVENUE, CEDAR REACH, WA"
    )
    text = redact(
        "Riley North called from 707 Moss Harbor Avenue about AS400-884233 and as400 884000."
    )
    for leaked in ("Riley", "North", "Moss Harbor", "884233", "884000", "AS400"):
        assert leaked.lower() not in text.lower()
