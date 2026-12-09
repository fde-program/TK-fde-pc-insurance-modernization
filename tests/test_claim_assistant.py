from __future__ import annotations

import sqlite3
from datetime import date

import pytest

from app.modernization.claim_assistant import (
    AnswererUnavailable,
    ClaimAssistant,
    RawAnswer,
)
from app.modernization.claim_context import build_claim_packet
from app.modernization.policy_documents import document_for_loss
from tests.conftest import choose_role, csrf_from

SEEDED_CLAIMS = (
    "JVM-CL-250871",
    "JVM-CL-250902",
    "JVM-CL-260014",
    "JVM-CL-260015",
    "JVM-CL-260016",
)


class RecordingAnswerer:
    """Stands in for Claude: records what it was sent and returns a fixed answer."""

    def __init__(self, answer: RawAnswer | None = None, error: Exception | None = None):
        self.calls: list[tuple[str, str]] = []
        self._answer = answer
        self._error = error

    def answer(self, packet, question):
        self.calls.append((packet.to_model_input(), question))
        if self._error:
            raise self._error
        return self._answer


def _raw(answer="The estimate is $4,800.", citations=("JVM-EV-260041",), uncertainty=""):
    return RawAnswer(answer, tuple(citations), uncertainty, "anthropic", "test-model")


def _sensitive_values(database_path) -> list[str]:
    with sqlite3.connect(database_path) as connection:
        policies = connection.execute("SELECT holder_name, property_address FROM policies")
        values = []
        for name, address in policies:
            values.extend([name, *name.split(), address, address.split(",")[0]])
        refs = connection.execute("SELECT legacy_case_ref FROM claims").fetchall()
    return values + [ref for (ref,) in refs if ref]


def _row_counts(database_path) -> dict[str, int]:
    tables = ("claims", "evidence", "claim_events", "audit_log", "payment_instructions")
    with sqlite3.connect(database_path) as connection:
        counts = {t: connection.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables}  # noqa: S608
        counts["statuses"] = hash(
            tuple(connection.execute("SELECT claim_number, status FROM claims ORDER BY 1"))
        )
    return counts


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


def test_decision_questions_are_declined_without_calling_the_model(app):
    claude = RecordingAnswerer(_raw())
    assistant = ClaimAssistant(app.state.repositories, mode="claude", claude=claude)
    for question in ("Should we approve this claim?", "Would you deny it?", "approve it"):
        result = assistant.ask("JVM-CL-260014", question)
        assert result.declined_decision
        assert "adjuster" in result.answer
    assert claude.calls == []


def test_factual_question_about_decision_status_is_still_answered(app):
    claude = RecordingAnswerer(_raw("The claim was approved.", ("CLAIM",)))
    assistant = ClaimAssistant(app.state.repositories, mode="claude", claude=claude)
    result = assistant.ask("JVM-CL-250871", "Was this claim approved?")
    assert not result.declined_decision
    assert len(claude.calls) == 1


def test_citations_not_in_the_packet_are_dropped(app):
    claude = RecordingAnswerer(_raw(citations=("JVM-EV-260041", "JVM-EV-999999", "CLAIM")))
    assistant = ClaimAssistant(app.state.repositories, mode="claude", claude=claude)
    result = assistant.ask("JVM-CL-260014", "How much is the estimate?")
    assert [c.source_id for c in result.citations] == ["JVM-EV-260041", "CLAIM"]
    assert result.dropped_citations == ("JVM-EV-999999",)
    assert result.citations[0].href == "#JVM-EV-260041"
    assert result.grounded


def test_answer_with_no_valid_citation_is_marked_unsupported(app):
    claude = RecordingAnswerer(_raw(citations=("MADE-UP",)))
    assistant = ClaimAssistant(app.state.repositories, mode="claude", claude=claude)
    result = assistant.ask("JVM-CL-260014", "How much is the estimate?")
    assert result.citations == ()
    assert not result.grounded


def test_model_failure_falls_back_to_local_rules(app):
    claude = RecordingAnswerer(error=AnswererUnavailable("The model API could not be reached."))
    assistant = ClaimAssistant(app.state.repositories, mode="claude", claude=claude)
    result = assistant.ask("JVM-CL-250902", "What is the dwelling limit?")
    assert result.provider == "local-rules"
    assert "could not be reached" in result.fallback_reason
    assert "UNKNOWN" in result.answer
    assert [c.source_id for c in result.citations] == ["COVERAGE"]


def test_local_mode_never_calls_the_model(app):
    claude = RecordingAnswerer(_raw())
    assistant = ClaimAssistant(app.state.repositories, mode="local", claude=claude)
    result = assistant.ask("JVM-CL-260014", "When did the wind begin?")
    assert claude.calls == []
    assert "JVM-EV-260042" in [c.source_id for c in result.citations]


def test_unknown_claim_and_off_mode_return_nothing(app):
    assert ClaimAssistant(app.state.repositories).ask("JVM-CL-000000", "status?") is None
    assert ClaimAssistant(app.state.repositories, mode="off").ask("JVM-CL-260014", "x") is None
    with pytest.raises(ValueError):
        ClaimAssistant(app.state.repositories, mode="sometimes")


@pytest.mark.parametrize("actor_id", ["maya.chen", "eli.brooks", "priya.nair", "theo.martin"])
def test_ask_route_answers_every_role_and_changes_nothing(app, client, actor_id):
    claude = RecordingAnswerer(_raw())
    app.state.claim_assistant = ClaimAssistant(app.state.repositories, mode="claude", claude=claude)
    choose_role(client, actor_id)
    page = client.get("/claims/JVM-CL-260014")
    assert "Ask about this claim" in page.text
    before = _row_counts(app.state.settings.database_path)
    response = client.post(
        "/claims/JVM-CL-260014/ask",
        data={"question": "How much is the estimate?", "csrf": csrf_from(page)},
    )
    assert response.status_code == 200
    assert "The estimate is $4,800." in response.text
    assert 'href="#JVM-EV-260041"' in response.text
    assert _row_counts(app.state.settings.database_path) == before
    sent_input, _ = claude.calls[0]
    assert "Avery Holloway" not in sent_input and "Lantern Pine" not in sent_input


def test_ask_route_requires_csrf_and_a_role(app, client):
    response = client.post("/claims/JVM-CL-260014/ask", data={"question": "x", "csrf": "bad"})
    assert response.status_code == 401
    choose_role(client, "maya.chen")
    response = client.post("/claims/JVM-CL-260014/ask", data={"question": "x", "csrf": "bad"})
    assert response.status_code == 403


def test_answer_text_is_escaped(app, client):
    claude = RecordingAnswerer(_raw("<script>alert(1)</script>", ("CLAIM",)))
    app.state.claim_assistant = ClaimAssistant(app.state.repositories, mode="claude", claude=claude)
    choose_role(client, "eli.brooks")
    page = client.get("/claims/JVM-CL-260014")
    response = client.post(
        "/claims/JVM-CL-260014/ask", data={"question": "summary?", "csrf": csrf_from(page)}
    )
    assert "<script>alert(1)</script>" not in response.text
    assert "&lt;script&gt;" in response.text


def test_off_mode_hides_panel_and_rejects_questions(app, client):
    app.state.claim_assistant = ClaimAssistant(app.state.repositories, mode="off")
    choose_role(client, "eli.brooks")
    page = client.get("/claims/JVM-CL-260014")
    assert "Ask about this claim" not in page.text
    response = client.post(
        "/claims/JVM-CL-260014/ask", data={"question": "status?", "csrf": csrf_from(page)}
    )
    assert response.status_code == 404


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
