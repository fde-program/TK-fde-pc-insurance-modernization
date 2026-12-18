"""Answers cite the exact policy passage (Week 2: W2-08; ADR 0008).

The claim assistant gets only the passages this claim's policy search finds for the question,
and each policy citation opens that passage word for word. Nothing here calls a model: the
search is keyword only and the answerer is a fake that cites what it is told to.
"""

from __future__ import annotations

import re
from datetime import date

import pytest

from app.modernization import claim_assistant as assistant_module
from app.modernization.claim_assistant import ClaimAssistant, RawAnswer
from app.modernization.claim_context import NOTHING_FOUND_CAVEAT, ClaimPacket, Source
from app.modernization.policy_documents import POLICY_DOCUMENTS_DIR, load_documents
from app.modernization.policy_search import PolicySearch
from app.modernization.prompts import PROMPT_VERSION, SYSTEM_PROMPT
from tests.conftest import choose_role, csrf_from

GARAGE = "Is the garage covered for the branch damage?"
HOME_DOC = "JVM-DOC-HO-20481-2026"
WINDSTORM = f"{HOME_DOC}#section-i-perils-insured-against"
COVERAGE_B = f"{HOME_DOC}#section-i-property-coverages"
SEARCH = PolicySearch()


class CitingAnswerer:
    """Cites every policy passage in the packet, plus any extra ids it is given."""

    provider = "gateway"
    model = "fake-model"

    def __init__(self, extra: tuple[str, ...] = (), status: str = "answered") -> None:
        self.extra = extra
        self.status = status
        self.packets: list[ClaimPacket] = []
        self.inputs: list[str] = []

    def answer(self, packet, question):
        self.packets.append(packet)
        self.inputs.append(packet.to_model_input())
        cited = [s.source_id for s in packet.sources if s.kind == "policy_wording"]
        return RawAnswer(
            "The policy wording covers it.",
            tuple(cited) + self.extra,
            "",
            self.provider,
            self.model,
            self.status,
        )


class CountingSearch(PolicySearch):
    def __init__(self) -> None:
        super().__init__()
        self.calls = 0

    def search(self, *args, **kwargs):
        self.calls += 1
        return super().search(*args, **kwargs)


def _assistant(app, answerer=None, search=SEARCH) -> ClaimAssistant:
    return ClaimAssistant(
        app.state.repositories,
        mode="gateway" if answerer else "local",
        answerer=answerer,
        policy_search=search,
    )


# --- The packet: only the passages the search found ---------------------------------------------


def test_the_packet_holds_only_the_passages_the_search_found(app):
    answerer = CitingAnswerer()
    _assistant(app, answerer).ask("JVM-CL-260014", GARAGE)
    packet = answerer.packets[0]
    wording = [s for s in packet.sources if s.kind == "policy_wording"]
    expected = SEARCH.search("JVM-HO-20481", date(2026, 10, 24), GARAGE).hits
    assert [s.source_id for s in wording] == [hit.passage.passage_id for hit in expected]
    assert {WINDSTORM, COVERAGE_B} <= {s.source_id for s in wording}
    assert len(wording) < len(packet.policy_document.sections), "never the whole wording"
    assert all(s.source_id.startswith(f"{HOME_DOC}#") for s in wording)
    assert packet.policy_searched
    assert (
        "top passages from this claim's policy search" in packet.sent_fields["policy_document"][0]
    )


def test_policy_sources_are_labelled_form_number_first_and_hold_no_declarations(app):
    answerer = CitingAnswerer()
    _assistant(app, answerer).ask("JVM-CL-260014", GARAGE)
    for source in answerer.packets[0].sources:
        if source.kind == "policy_wording":
            assert source.title.startswith("JV-HO "), source.title
            assert "Named insured" not in source.text and "Annual premium" not in source.text


def test_the_question_is_redacted_before_it_is_searched(app):
    seen: list[str] = []

    class Spy(PolicySearch):
        def search(self, policy_number, loss_date, query, **kwargs):
            seen.append(query)
            return super().search(policy_number, loss_date, query, **kwargs)

    _assistant(app, CitingAnswerer(), Spy()).ask(
        "JVM-CL-260014", "Avery Holloway asks: is the garage covered for the branch?"
    )
    assert seen and "Avery" not in seen[0] and "Holloway" not in seen[0]


def test_a_declined_decision_question_is_never_searched(app):
    search = CountingSearch()
    answerer = CitingAnswerer()
    result = _assistant(app, answerer, search).ask("JVM-CL-260014", "Should we approve this claim?")
    assert result.declined_decision
    assert search.calls == 0 and answerer.packets == []


def test_when_the_search_finds_nothing_the_packet_says_so_and_holds_no_wording(app):
    answerer = CitingAnswerer(status="not_in_record")
    _assistant(app, answerer).ask("JVM-CL-260015", "Is a flooded basement covered?")
    packet = answerer.packets[0]
    assert not [s for s in packet.sources if s.kind == "policy_wording"]
    assert NOTHING_FOUND_CAVEAT in packet.caveats
    assert NOTHING_FOUND_CAVEAT in answerer.inputs[0]


def test_local_rules_say_the_passages_found_do_not_cover_a_policy_question(app):
    result = _assistant(app).ask("JVM-CL-260015", "Is a flooded basement covered by the policy?")
    assert result.status == "not_in_record" and result.citations == ()
    assert "policy passages found by the search do not cover this question" in result.answer


def test_without_a_policy_search_the_week_1_packet_is_unchanged(app):
    answerer = CitingAnswerer()
    ClaimAssistant(app.state.repositories, mode="gateway", answerer=answerer).ask(
        "JVM-CL-260014", GARAGE
    )
    packet = answerer.packets[0]
    wording = [s for s in packet.sources if s.kind == "policy_wording"]
    assert len(wording) == len(packet.policy_document.sections)
    assert not packet.policy_searched


def test_the_prompt_asks_for_passage_citations_and_no_guessing():
    assert PROMPT_VERSION == "claim-qa/v4"
    assert "cite the policy passage ids you relied on" in SYSTEM_PROMPT
    assert "say the policy passages found do not cover it" in SYSTEM_PROMPT
    assert "Do not answer from general" in SYSTEM_PROMPT


# --- Citations ----------------------------------------------------------------------------------


def test_the_tickets_check_garage_question_cites_coverage_b_and_windstorm(app):
    """W2-08 "How to check", with a fake model citing the passages it was given."""

    result = _assistant(app, CitingAnswerer()).ask("JVM-CL-260014", GARAGE)
    by_id = {c.source_id: c for c in result.citations}
    assert {WINDSTORM, COVERAGE_B} <= set(by_id)
    for passage_id in (WINDSTORM, COVERAGE_B):
        citation = by_id[passage_id]
        assert citation.opens_passage
        assert citation.document_id == HOME_DOC
        assert citation.edition == "01/24"
        assert citation.in_force == "01/01/2026 to 12/31/2026"
        assert citation.title.startswith("JV-HO 3 (01/24) Homeowners Special Form · Section I")
    passages = {
        p.passage_id: p for p in SEARCH.context("JVM-HO-20481", date(2026, 10, 24)).passages
    }
    assert by_id[WINDSTORM].text == passages[WINDSTORM].text
    assert "Windstorm or hail" in by_id[WINDSTORM].text


@pytest.mark.parametrize(
    "foreign",
    [
        "JVM-DOC-HO-19307-2025#section-i-perils-insured-against",  # another policy
        "JVM-DOC-HO-20481-2026-A1#section-i-perils-insured-against",  # later amendment
        f"{HOME_DOC}#agreement",  # this document, but not found by the search
        "P1",
    ],
)
def test_a_citation_that_is_not_in_the_packet_is_dropped_and_never_shown(app, foreign):
    result = _assistant(app, CitingAnswerer(extra=(foreign,))).ask("JVM-CL-260014", GARAGE)
    assert foreign in result.dropped_citations
    assert foreign not in {c.source_id for c in result.citations}


def test_a_passage_from_another_document_never_opens_even_if_the_packet_had_it(app):
    """Belt and braces: a policy source whose passage belongs to another document opens nothing."""

    answerer = CitingAnswerer()
    _assistant(app, answerer).ask("JVM-CL-260014", GARAGE)
    packet = answerer.packets[0]
    other = SEARCH.context("JVM-HO-19307", date(2026, 10, 28)).passages[0]
    tampered = ClaimPacket(
        claim_number=packet.claim_number,
        sources=(Source(other.passage_id, "policy_wording", other.label, other.text),),
        caveats=(),
        coverage=None,
        policy_document_id=packet.policy_document_id,
        policy_document=packet.policy_document,
        passages={other.passage_id: other},
        policy_searched=True,
    )
    citation = assistant_module._citation(tampered, tampered.sources[0], None)
    assert not citation.opens_passage and citation.text == ""


def test_every_passage_a_citation_can_open_matches_its_document_word_for_word():
    """Across all 215 documents: the text a citation opens is the document's own wording."""

    documents = load_documents(POLICY_DOCUMENTS_DIR)
    assert len(documents) == 215
    checked = 0
    for document in documents:
        source_text = next(POLICY_DOCUMENTS_DIR.rglob(f"{document.doc_id}.md")).read_text(
            encoding="utf-8"
        )
        passages = SEARCH.passages(document)
        packet = ClaimPacket(
            claim_number="TEST",
            sources=tuple(
                Source(p.passage_id, "policy_wording", p.label, p.text) for p in passages
            ),
            caveats=(),
            coverage=None,
            policy_document_id=document.doc_id,
            policy_document=document,
            passages={p.passage_id: p for p in passages},
            policy_searched=True,
        )
        for source, passage in zip(packet.sources, passages, strict=True):
            citation = assistant_module._citation(packet, source, None)
            assert citation.opens_passage
            assert citation.text == passage.text
            assert citation.document_id == document.doc_id
            assert citation.title == passage.label
            for line in passage.text.split("\n"):
                assert line.strip() in source_text, (document.doc_id, line)
            # Every word is shown; list markers become bullets or numbers beside the text.
            shown = " ".join("".join(seg.text for seg in line.segments) for line in citation.lines)
            wording = " ".join(
                re.sub(r"^(- |\d+\. )", "", line.strip()) for line in passage.text.split("\n")
            )
            assert shown.split() == wording.replace("**", "").split(), passage.passage_id
            checked += 1
    assert checked > 1000


# --- The page -----------------------------------------------------------------------------------


def _ask_on_page(app, client, claim, question, answerer):
    app.state.claim_assistant = _assistant(app, answerer)
    choose_role(client, "eli.brooks")
    page = client.get(f"/claims/{claim}")
    return client.post(f"/claims/{claim}/ask", data={"question": question, "csrf": csrf_from(page)})


def test_the_page_lists_policy_passages_that_open_their_exact_wording(app, client):
    response = _ask_on_page(app, client, "JVM-CL-260014", GARAGE, CitingAnswerer())
    assert response.status_code == 200
    text = response.text
    assert "Sources used" in text
    for passage_id in (WINDSTORM, COVERAGE_B):
        assert f'data-citation-passage="{passage_id}"' in text
    assert "Windstorm or hail" in text
    assert (
        f"Document <code>{HOME_DOC}</code>, edition 01/24, in force 01/01/2026 to 12/31/2026"
        in text
    )
    assert "Quoted word for word from the policy document." in text


def test_a_dropped_citation_never_reaches_the_page(app, client):
    foreign = "JVM-DOC-HO-19307-2025#section-i-perils-insured-against"
    response = _ask_on_page(app, client, "JVM-CL-260014", GARAGE, CitingAnswerer(extra=(foreign,)))
    assert foreign not in response.text


def test_the_app_wires_its_policy_search_into_the_assistant(app):
    assert app.state.claim_assistant.policy_search is app.state.policy_search


def test_local_rules_still_quote_a_found_passage(app):
    result = _assistant(app).ask("JVM-CL-260014", "Is windstorm a covered peril in the policy?")
    assert result.citations
    assert all(
        c.source_id.startswith(HOME_DOC) or c.kind != "policy_wording" for c in result.citations
    )
