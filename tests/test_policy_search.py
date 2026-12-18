"""Search this claim's policy (Week 2: W2-01, W2-03, W2-04, W2-06; ADR 0008)."""

from __future__ import annotations

import re
import sqlite3
from datetime import date

import pytest

from app.modernization.claim_context import Redactor
from app.modernization.policy_documents import (
    POLICY_DOCUMENTS_DIR,
    document_for_loss,
    later_versions,
    load_documents,
)
from app.modernization.policy_search import (
    ENDORSEMENT_SECTION,
    ENDORSEMENTS_HEADING,
    PolicySearch,
    build_passages,
    display_lines,
    stem,
    tokens,
)
from tests.conftest import choose_role, csrf_from

DOCUMENTS = load_documents(POLICY_DOCUMENTS_DIR)
SEEDED_CLAIMS = (
    "JVM-CL-250871",
    "JVM-CL-250902",
    "JVM-CL-260014",
    "JVM-CL-260015",
    "JVM-CL-260016",
)
QUESTIONS = (
    "a tree branch fell on the garage",
    "water came through the ceiling from upstairs",
    "water backed up from the drain into the basement",
    "how is the roof paid out",
    "hail damage to the car",
    "how long do I have to sue",
    "earthquake cracked the foundation",
)
_NAME_RE = re.compile(r"^\| Named insured \| (?P<value>[^|]+?) \|", re.MULTILINE)
_ADDRESS_RE = re.compile(
    r"^\| (?:Residence premises|Garaging address) \| (?P<value>[^|]+?) \|", re.MULTILINE
)


@pytest.fixture(scope="module")
def search() -> PolicySearch:
    return PolicySearch()


def _source_text(doc_id: str) -> str:
    path = next(POLICY_DOCUMENTS_DIR.rglob(f"{doc_id}.md"))
    return path.read_text(encoding="utf-8")


def _document(doc_id: str):
    return next(document for document in DOCUMENTS if document.doc_id == doc_id)


# --- W2-01: labelled passages, read from the document itself ---------------------------------


def test_every_document_is_split_into_labelled_passages():
    assert len(DOCUMENTS) == 215
    passages = [passage for document in DOCUMENTS for passage in build_passages(document)]
    assert len(passages) == 1539
    assert len({passage.text for passage in passages}) == 22
    assert len({passage.passage_id for passage in passages}) == len(passages)


@pytest.mark.parametrize("document", DOCUMENTS, ids=lambda document: document.doc_id)
def test_labels_come_from_the_documents_own_forms_and_headings(document):
    headings = {section.heading for section in document.sections}
    for passage in build_passages(document):
        assert passage.form in document.forms
        assert passage.label.startswith(passage.form_number)
        assert re.match(r"^JV-[A-Z]{2} [A-Z0-9 ]+ \(\d{2}/\d{2}\)$", passage.form_number)
        assert passage.heading in headings
        if passage.section == ENDORSEMENT_SECTION:
            assert passage.heading == ENDORSEMENTS_HEADING
        elif passage.section:
            assert passage.form == document.policy_form
            assert passage.section == passage.heading
        else:
            # A state amendatory endorsement: its heading is the form's own name.
            assert passage.form.lower().endswith(passage.heading.lower())


@pytest.mark.parametrize("document", DOCUMENTS, ids=lambda document: document.doc_id)
def test_passages_are_word_for_word_and_wording_only(document):
    source = _source_text(document.doc_id)
    declarations, _, wording = source.partition("## Policy wording")
    name = _NAME_RE.search(declarations)["value"]
    address = _ADDRESS_RE.search(declarations)["value"]
    for passage in build_passages(document):
        assert passage.text in wording
        for value in (name, address, address.split(",")[0]):
            assert value not in passage.text
        assert "AS400" not in passage.text
        assert "Annual premium" not in passage.text and "Six-month premium" not in passage.text


def test_no_passage_anywhere_holds_any_policyholder_name_or_address():
    sensitive: set[str] = set()
    for document in DOCUMENTS:
        declarations = _source_text(document.doc_id).partition("## Policy wording")[0]
        name = _NAME_RE.search(declarations)["value"]
        address = _ADDRESS_RE.search(declarations)["value"]
        sensitive.update({name, address, address.split(",")[0]})
    texts = {passage.text for document in DOCUMENTS for passage in build_passages(document)}
    for text in texts:
        for value in sensitive:
            assert value not in text


def test_endorsements_are_their_own_passages_with_their_own_words():
    passages = build_passages(_document("JVM-DOC-HO-61247-2026-A1"))
    water = next(passage for passage in passages if passage.form_number == "JV-HO 208 (01/24)")
    assert water.label == "JV-HO 208 (01/24) Water Backup and Sump Discharge · Endorsement"
    assert water.text.startswith("We pay up to the limit shown for direct physical loss")
    state = next(passage for passage in passages if not passage.section)
    assert state.label == "JV-HO WA AM (01/24) Washington Amendatory Endorsement"


def test_changes_to_the_main_form_quote_only_the_endorsement():
    documents = [document for document in DOCUMENTS if "JV-HO 312" in " ".join(document.forms)]
    assert documents
    for document in documents:
        wind = next(p for p in build_passages(document) if p.form_number.startswith("JV-HO 312"))
        assert wind.note == "in place of the all-perils deductible"
        assert wind.note in wind.text
    plain = [p for p in build_passages(_document("JVM-DOC-HO-20481-2026")) if p.note]
    assert plain == []


def test_display_keeps_every_word_and_only_marks_matches():
    passage = next(
        p
        for p in build_passages(_document("JVM-DOC-HO-20481-2026"))
        if p.heading == "Section I: Conditions"
    )
    lines = display_lines(passage.text, frozenset(tokens("roof")))
    rebuilt = "\n".join(
        ("- " if line.prefix == "•" else f"{line.prefix} " if line.prefix else "")
        + "".join(f"**{s.text}**" if s.strong else s.text for s in line.segments)
        for line in lines
    )
    assert _normalise_bold(rebuilt) == _normalise_bold(passage.text)
    marked = [s.text for line in lines for s in line.segments if s.mark]
    assert marked == ["Roof"]


def _normalise_bold(text: str) -> str:
    return re.sub(
        r"\*\*", "", "\n".join(line.strip() for line in text.splitlines() if line.strip())
    )


def test_stemming_matches_everyday_word_forms():
    assert stem("branches") == stem("branch")
    assert stem("damaged") == stem("damage")
    assert stem("trees") == stem("tree")
    assert tokens("What does the policy say?") == ["policy", "say"]


# --- W2-03: never another policy's documents ----------------------------------------------


@pytest.mark.parametrize("question", QUESTIONS)
def test_every_policy_only_ever_returns_its_own_document(search, question):
    for document in DOCUMENTS:
        loss_date = document.effective_from
        result = search.search(document.policy_number, loss_date, question, limit=10)
        assert result.document is not None
        assert result.document.policy_number == document.policy_number
        for hit in result.hits:
            assert hit.passage.doc_id == result.document.doc_id


def test_identical_wording_still_names_the_claims_own_document(search):
    first = search.search("JVM-HO-20481", date(2026, 10, 24), "tree branch garage")
    elsewhere = _document("JVM-DOC-HO-19307-2025")
    other = search.search(elsewhere.policy_number, elsewhere.effective_from, "tree branch garage")
    assert first.hits and other.hits
    assert first.hits[0].passage.text == other.hits[0].passage.text
    assert {hit.passage.doc_id for hit in first.hits} == {"JVM-DOC-HO-20481-2026"}
    assert {hit.passage.doc_id for hit in other.hits} == {other.document.doc_id}
    assert other.document.doc_id != "JVM-DOC-HO-20481-2026"


def test_a_policy_with_no_document_on_file_shows_nothing_from_another(search):
    result = search.search("JVM-HO-22118", date(2026, 10, 28), "roof damage")
    assert result.status == "no_document"
    assert result.hits == () and result.passages == () and result.document is None


# --- W2-04: the version in force on the loss date -----------------------------------------


def test_claim_260014_reads_the_original_not_the_later_amendment(search):
    result = search.search("JVM-HO-20481", date(2026, 10, 24), "tree branch garage")
    assert result.document.doc_id == "JVM-DOC-HO-20481-2026"
    assert [later.doc_id for later in result.later] == ["JVM-DOC-HO-20481-2026-A1"]
    labels = [hit.passage.label for hit in result.hits]
    assert "JV-HO 3 (01/24) Homeowners Special Form · Section I: Property coverages" in labels
    assert all(hit.passage.doc_id == "JVM-DOC-HO-20481-2026" for hit in result.hits)


def test_claim_250871_reads_the_0719_form_roof_wording(search):
    # Before levels: this checks which wording is searched, not how strong a match it is.
    result = search.search(
        "JVM-HO-17254", date(2025, 7, 19), "how is the roof paid out", apply_levels=False
    )
    assert result.document.doc_id == "JVM-DOC-HO-17254-2024"
    assert all(hit.passage.form_number == "JV-HO 3 (07/19)" for hit in result.hits)
    texts = " ".join(hit.passage.text for hit in result.hits)
    assert "Roof surfaces are settled at replacement cost." in texts
    assert "actual cash value" not in texts


@pytest.mark.parametrize(
    ("policy", "before", "after", "amendment"),
    [
        ("JVM-HO-61247", date(2026, 5, 30), date(2026, 5, 31), "JVM-DOC-HO-61247-2026-A1"),
        ("JVM-HO-49333", date(2026, 10, 5), date(2026, 10, 6), "JVM-DOC-HO-49333-2026-A1"),
    ],
)
def test_the_later_version_would_have_won_if_versions_were_ignored(
    search, policy, before, after, amendment
):
    question = "water backed up from the drain into the basement"
    early = search.search(policy, before, question)
    assert early.document.doc_id != amendment
    assert amendment in [later.doc_id for later in early.later]
    assert not [hit for hit in early.hits if hit.passage.form_number == "JV-HO 208 (01/24)"]

    # Ignoring versions, the amendment's water backup clause would have been the top answer.
    ignored = build_passages(_document(amendment))
    would_win = next(p for p in ignored if p.form_number == "JV-HO 208 (01/24)")
    assert would_win.passage_id.startswith(amendment)

    late = search.search(policy, after, question)
    assert late.document.doc_id == amendment
    assert late.hits[0].passage == would_win
    assert late.later == ()


def _same_wording(amendment) -> bool:
    original = _document(amendment.replaces)
    return [s.text for s in original.sections] == [s.text for s in amendment.sections]


def test_declarations_only_amendments_name_the_version_in_force(search):
    amendments = [document for document in DOCUMENTS if document.replaces]
    assert len(amendments) == 11
    declarations_only = [amendment for amendment in amendments if _same_wording(amendment)]
    assert len(declarations_only) == 8
    # The other three change the wording: two add the water backup endorsement mid-term and one
    # reorders its endorsements.
    assert {a.doc_id for a in amendments if not _same_wording(a)} >= {
        "JVM-DOC-HO-61247-2026-A1",
        "JVM-DOC-HO-49333-2026-A1",
    }
    for amendment in declarations_only:
        day_before = date.fromordinal(amendment.effective_from.toordinal() - 1)
        before = search.search(amendment.policy_number, day_before, "roof hail windstorm")
        after = search.search(amendment.policy_number, amendment.effective_from, "roof hail")
        assert before.document.doc_id == amendment.replaces
        assert before.hits and {hit.passage.doc_id for hit in before.hits} == {amendment.replaces}
        assert after.document.doc_id == amendment.doc_id
        assert after.hits and {hit.passage.doc_id for hit in after.hits} == {amendment.doc_id}


def test_later_versions_only_lists_the_same_term():
    original = _document("JVM-DOC-HO-20481-2026")
    assert [doc.doc_id for doc in later_versions(original)] == ["JVM-DOC-HO-20481-2026-A1"]
    assert later_versions(_document("JVM-DOC-HO-20481-2026-A1")) == ()
    assert document_for_loss("JVM-HO-20481", date(2026, 10, 28)).doc_id.endswith("-A1")


# --- W2-06: names and addresses stay out of the search -----------------------------------


def test_search_text_is_redacted_before_it_is_used(search):
    redact = Redactor(holder_name="Avery Holloway", property_address="418 Lantern Pine Road, OR")
    result = search.search(
        "JVM-HO-20481",
        date(2026, 10, 24),
        "Avery Holloway garage at 418 Lantern Pine Road",
        redact=redact,
    )
    assert result.query_redacted is True
    assert "Avery" not in result.query and "Lantern" not in result.query
    assert result.hits
    clean = search.search("JVM-HO-20481", date(2026, 10, 24), "garage", redact=redact)
    assert clean.query_redacted is False


def test_placeholders_never_match_policy_words():
    assert tokens("[policyholder] [property address] garage") == ["garag"]


# --- The page --------------------------------------------------------------------------------


def _row_counts(database_path) -> dict[str, int]:
    tables = ("claims", "evidence", "claim_events", "audit_log", "payment_instructions")
    with sqlite3.connect(database_path) as connection:
        return {t: connection.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables}  # noqa: S608


@pytest.mark.parametrize("actor_id", ["maya.chen", "eli.brooks", "priya.nair", "theo.martin"])
def test_every_role_can_search_and_nothing_changes(app, client, actor_id):
    choose_role(client, actor_id)
    page = client.get("/claims/JVM-CL-260014")
    assert "Search this claim's policy" in page.text
    assert "JV-HO 3 (01/24) Homeowners Special Form" in page.text
    assert "JVM-DOC-HO-20481-2026-A1" in page.text  # listed as not in force
    before = _row_counts(app.state.settings.database_path)
    response = client.post(
        "/claims/JVM-CL-260014/policy-search",
        data={"query": "tree branch garage", "csrf": csrf_from(page)},
    )
    assert response.status_code == 200
    assert 'data-passage-id="JVM-DOC-HO-20481-2026#section-i-property-coverages"' in response.text
    assert "<mark>garage</mark>" in response.text
    assert "Found by keyword search" in response.text
    assert _row_counts(app.state.settings.database_path) == before


def test_search_route_requires_a_role_and_csrf(client):
    response = client.post("/claims/JVM-CL-260014/policy-search", data={"query": "x", "csrf": "b"})
    assert response.status_code == 401
    choose_role(client, "maya.chen")
    response = client.post("/claims/JVM-CL-260014/policy-search", data={"query": "x", "csrf": "b"})
    assert response.status_code == 403


def test_search_page_says_when_details_were_removed(client):
    choose_role(client, "eli.brooks")
    page = client.get("/claims/JVM-CL-260014")
    response = client.post(
        "/claims/JVM-CL-260014/policy-search",
        data={"query": "Avery Holloway garage", "csrf": csrf_from(page)},
    )
    assert "Personal details removed from your search" in response.text
    assert 'value="[policyholder] garage"' in response.text


def test_search_page_says_when_nothing_matches(client):
    choose_role(client, "eli.brooks")
    page = client.get("/claims/JVM-CL-260014")
    response = client.post(
        "/claims/JVM-CL-260014/policy-search",
        data={"query": "zeppelin", "csrf": csrf_from(page)},
    )
    assert "No passage in this policy matches your search" in response.text
    assert "This policy's forms and sections" in response.text


def test_search_text_is_escaped(client):
    choose_role(client, "eli.brooks")
    page = client.get("/claims/JVM-CL-260014")
    response = client.post(
        "/claims/JVM-CL-260014/policy-search",
        data={"query": "<script>alert(1)</script> roof", "csrf": csrf_from(page)},
    )
    assert "<script>alert(1)</script>" not in response.text


def test_search_is_sent_in_the_background_so_reload_never_resends_it(client):
    """The page script swaps in only the search section; the form still posts without it."""
    choose_role(client, "eli.brooks")
    page = client.get("/claims/JVM-CL-260014")
    form = re.search(r'<form[^>]*action="[^"]*/policy-search[^"]*"[^>]*>', page.text)
    assert form is not None
    assert "data-background-search" in form.group(0)
    assert 'method="post"' in form.group(0)  # works without the script, too
    script = client.get("/static/js/app.js").text
    assert "[data-background-search]" in script
    assert "[data-policy-search]" in script
    response = client.post(
        "/claims/JVM-CL-260014/policy-search",
        data={"query": "tree branch garage", "csrf": csrf_from(page)},
    )
    assert response.text.count("data-policy-search") == 1  # the one section the script swaps
    reloaded = client.get("/claims/JVM-CL-260014")
    assert "tree branch garage" not in reloaded.text  # nothing about the search is kept


@pytest.mark.parametrize("claim_number", SEEDED_CLAIMS)
def test_every_seeded_claim_page_shows_its_own_policy(client, claim_number):
    choose_role(client, "eli.brooks")
    page = client.get(f"/claims/{claim_number}")
    assert page.status_code == 200
    assert "Search this claim's policy" in page.text
