"""The Week 2 data findings (W2-09) match the files in this repository.

``scripts.policy_data_findings`` recomputes every figure; these tests fail if the note in
``docs/week-2/data-findings.md`` says something the files no longer support.
"""

from __future__ import annotations

import re

import pytest

from app.config import PROJECT_ROOT
from scripts.policy_data_findings import NEW_EDITION, OLD_EDITION, compute, report

NOTE = (PROJECT_ROOT / "docs" / "week-2" / "data-findings.md").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def found():
    return compute()


def _row(label: str) -> str:
    match = re.search(rf"^\| {re.escape(label)} \| (.+?) \|$", NOTE, re.M)
    assert match, label
    return match[1]


def test_document_and_policy_counts(found):
    assert _row("Policy documents") == (
        f"{found.documents} ({found.first_terms} first terms, {found.renewals} renewals, "
        f"{len(found.amendments)} mid-term amendments)"
    )
    assert _row("Policies they cover").startswith(
        f"{found.policies} ({found.policies_by_line['homeowners']} homeowners, "
        f"{found.policies_by_line['personal auto']} personal auto)"
    )
    assert found.files == found.documents == 215


def test_the_contractors_questions_never_search_policy_wording(found):
    assert f"holds **{found.rag_cases}** questions" in NOTE
    assert found.rag_cases_searching_policy_wording == 0
    assert f"They cover {len(found.rag_claims)} of the 5 seeded claims." in NOTE


def test_polaris_policies_without_a_document(found):
    assert found.desk_policies_without_document == ["JVM-HO-22118"]
    assert _row("Policies the desk knows (seed + Polaris extracts)") == str(
        len(found.desk_policies)
    )
    assert _row("Of those, with **no** policy document").startswith("1: `JVM-HO-22118`")
    unknown_policies = found.policies - (
        len(found.desk_policies) - len(found.desk_policies_without_document)
    )
    assert _row("Policies the desk doesn't know, but with a document") == (
        f"{unknown_policies} ({found.documents_for_unknown_policies} documents)"
    )


def test_editions_clauses_and_the_seeded_claim_on_the_old_form(found):
    old, new = found.editions[OLD_EDITION], found.editions[NEW_EDITION]
    assert f"{old} documents still use the 07/19 edition. The other {new} use 01/24." in NOTE
    assert f"All {found.homeowners_documents} homeowners documents" in NOTE
    assert found.homeowners_with_core_sections == found.homeowners_documents
    assert found.distinct_core_texts == 2
    for clause, counts in found.clause_counts.items():
        assert counts == (old, new), clause
        assert f"| {clause} |" in NOTE
    assert found.seeded_claims_on_old_edition == [("JVM-CL-250871", "JVM-DOC-HO-17254-2024")]
    assert "`JVM-CL-250871` is on the **07/19** edition (`JVM-DOC-HO-17254-2024`)" in NOTE


def test_every_amendment_is_listed_with_its_effective_date(found):
    assert f"There are {len(found.amendments)} amended versions" in NOTE
    for amendment in found.amendments:
        assert (
            f"| `{amendment.doc_id}` | {amendment.effective_from:%m/%d/%Y} | "
            f"`{amendment.replaces}` | {amendment.term} |"
        ) in NOTE
    rows = re.findall(r"^\| `JVM-DOC-[A-Z0-9-]+-A1` \|", NOTE, re.M)
    assert len(rows) == len(found.amendments)
    in_2027 = sum(1 for a in found.amendments if a.effective_from.year == 2027)
    assert f"The last {in_2027} take effect in 2027" in NOTE


def test_declarations_endorsements_and_what_is_consistent(found):
    assert found.documents_with_declarations_first == found.documents
    assert f"- {found.documents_with_endorsements_heading} documents list every" in NOTE
    assert found.duplicate_ids == 0
    assert found.endorsement_mismatches == 0
    assert found.state_endorsement_mismatches == 0
    assert found.term_gaps_or_overlaps == 0
    assert found.dangling_amendments == 0


def test_the_report_prints_no_names_addresses_or_amounts(found):
    text = report(found)
    assert "$" not in text
    assert "Named insured" not in text
    for name in ("Holloway", "Stillwater", "Okafor", "Bell", "Lantern Pine", "Quarry Lane"):
        assert name not in text
    assert "4. Homeowners editions: 07/19 = 13, 01/24 = 151" in text
    assert "python -m scripts.policy_data_findings" in NOTE
