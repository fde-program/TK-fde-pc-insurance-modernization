"""Reproduce every figure in the Week 2 data findings (W2-09).

    uv run python -m scripts.policy_data_findings

Reads only files in this repository: the policy documents under
``fixtures/policy_documents/``, the Polaris extracts, the seed and the contractor's test
questions. It prints counts, form numbers, document ids and dates. It never prints a name,
an address or an amount from a declarations page (a state code is read only to check the
state endorsement matches it). No network, no model calls.

``tests/test_policy_data_findings.py`` checks that the figures in
``docs/week-2/data-findings.md`` match what this script computes.
"""

from __future__ import annotations

import json
import re
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from app.config import FIXTURES_DIR, PROJECT_ROOT
from app.modernization.policy_documents import (
    POLICY_DOCUMENTS_DIR,
    PolicyDocument,
    document_for_loss,
    load_documents,
)

POLARIS_DIR = FIXTURES_DIR / "polaris"
RAG_CASES = PROJECT_ROOT / "training" / "evaluation" / "rag_cases.json"
SEED_FILE = PROJECT_ROOT / "app" / "seed.py"

HOMEOWNERS_CORE = (
    "Agreement",
    "Section I: Property coverages",
    "Section I: Perils insured against",
    "Section I: Exclusions",
    "Section I: Conditions",
    "Section II: Liability coverages",
)
ENDORSEMENTS_HEADING = "Endorsements attached"
STATE_NAMES = {"OR": "Oregon", "WA": "Washington", "PA": "Pennsylvania"}

# The clauses that differ between the two homeowners editions: (clause, 07/19 words, 01/24 words).
EDITION_CLAUSES = (
    (
        "Seepage exclusion",
        "over a period of weeks, months or years",
        "over a period of 14 days or more",
    ),
    (
        "Duties after loss",
        "notice as soon as reasonably possible",
        "notice within 60 days after the loss",
    ),
    (
        "Roof settlement",
        "Roof surfaces are settled at replacement cost",
        "Roof surfaces more than 15 years old on the date of loss are settled at actual cash value",
    ),
    (
        "Matching",
        "We do not pay to replace undamaged material to match",
        "we pay to replace the undamaged material on that elevation only",
    ),
    (
        "Suit against us",
        "within one year after the date of loss",
        "within two years after the date of loss",
    ),
)
OLD_EDITION = "JV-HO 3 (07/19) Homeowners Special Form"
NEW_EDITION = "JV-HO 3 (01/24) Homeowners Special Form"

_STATE_RE = re.compile(r"^\| (?:Residence premises|Garaging address) \| .*, ([A-Z]{2}) \|", re.M)
_ATTACHED_RE = re.compile(r"^- \*\*(JV-[A-Z]{2} [^*]+?):\*\*", re.M)
_POLICY_NUMBER_RE = re.compile(r"JVM-(?:HO|PA)-\d{5}")


@dataclass
class Amendment:
    doc_id: str
    replaces: str
    effective_from: date
    term: str


@dataclass
class Findings:
    documents: int = 0
    files: int = 0
    first_terms: int = 0
    renewals: int = 0
    amendments: list[Amendment] = field(default_factory=list)
    policies: int = 0
    policies_by_line: dict[str, int] = field(default_factory=dict)
    states: list[str] = field(default_factory=list)
    rag_cases: int = 0
    rag_claims: list[str] = field(default_factory=list)
    rag_cases_searching_policy_wording: int = 0
    desk_policies: list[str] = field(default_factory=list)
    desk_policies_without_document: list[str] = field(default_factory=list)
    documents_for_unknown_policies: int = 0
    homeowners_documents: int = 0
    homeowners_with_core_sections: int = 0
    distinct_core_texts: int = 0
    editions: dict[str, int] = field(default_factory=dict)
    clause_counts: dict[str, tuple[int, int]] = field(default_factory=dict)
    seeded_claims_on_old_edition: list[tuple[str, str]] = field(default_factory=list)
    documents_with_declarations_first: int = 0
    documents_with_endorsements_heading: int = 0
    duplicate_ids: int = 0
    endorsement_mismatches: int = 0
    state_endorsement_mismatches: int = 0
    term_gaps_or_overlaps: int = 0
    dangling_amendments: int = 0


def _texts() -> dict[str, str]:
    return {
        path.stem: path.read_text(encoding="utf-8")
        for path in sorted(POLICY_DOCUMENTS_DIR.rglob("JVM-DOC-*.md"))
    }


def _desk_policies() -> list[str]:
    """Policies the desk knows: the seed plus every policy row in the Polaris extracts."""

    known = set(_POLICY_NUMBER_RE.findall(SEED_FILE.read_text(encoding="utf-8")))
    for extract in sorted(POLARIS_DIR.glob("*.psv")):
        for line in extract.read_text(encoding="utf-8").splitlines():
            fields = line.split("|")
            if fields[0] == "P" and len(fields) > 1:
                known.add(fields[1])
    return sorted(known)


def _seeded_claims() -> list[tuple[str, str, date]]:
    from app.repositories import Repositories
    from app.seed import seed_database

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        database = Path(folder) / "findings.db"
        seed_database(database)
        repositories = Repositories(database)
        claims = [
            (row["claim_number"], row["policy_number"], date.fromisoformat(row["incident_date"]))
            for row in repositories.list_claims()
        ]
    return sorted(claims)


def _forms_attached(document: PolicyDocument) -> tuple[set[str], set[str]]:
    """Optional endorsements on the declarations, and those with wording attached."""

    listed = {
        form for form in document.forms if form != document.policy_form and "Amendatory" not in form
    }
    attached: set[str] = set()
    for section in document.sections:
        if section.heading == ENDORSEMENTS_HEADING:
            attached = set(_ATTACHED_RE.findall(section.text))
    return listed, attached


def compute() -> Findings:
    texts = _texts()
    documents = load_documents(POLICY_DOCUMENTS_DIR)
    by_id = {d.doc_id: d for d in documents}
    found = Findings(documents=len(documents), files=len(texts))
    found.duplicate_ids = len(documents) - len(by_id)

    originals = [d for d in documents if not d.replaces]
    terms = Counter(d.policy_number for d in originals)
    found.first_terms = len(terms)
    found.renewals = sum(count - 1 for count in terms.values())
    found.amendments = [
        Amendment(
            d.doc_id,
            d.replaces or "",
            d.effective_from,
            f"{d.term_start:%m/%d/%Y} to {d.term_end:%m/%d/%Y}",
        )
        for d in sorted((d for d in documents if d.replaces), key=lambda d: d.effective_from)
    ]
    found.dangling_amendments = sum(1 for a in found.amendments if a.replaces not in by_id)

    policies = {d.policy_number for d in documents}
    found.policies = len(policies)
    lines = Counter(p.split("-")[1] for p in policies)
    found.policies_by_line = {"homeowners": lines["HO"], "personal auto": lines["PA"]}

    states: set[str] = set()
    for document in documents:
        text = texts[document.doc_id]
        match = _STATE_RE.search(text)
        state = match[1] if match else ""
        states.add(state)
        expected = f"{STATE_NAMES.get(state, '?')} amendatory endorsement"
        amendatory = [s.heading for s in document.sections if "amendatory" in s.heading]
        if amendatory != [expected]:
            found.state_endorsement_mismatches += 1
        if text.index("## Declarations") < text.index("## Policy wording") and (
            "| Named insured |" in text.split("## Policy wording")[0]
        ):
            found.documents_with_declarations_first += 1
        listed, attached = _forms_attached(document)
        if listed != attached:
            found.endorsement_mismatches += 1
        if any(s.heading == ENDORSEMENTS_HEADING for s in document.sections):
            found.documents_with_endorsements_heading += 1
    found.states = sorted(STATE_NAMES.get(s, s) for s in states)

    for policy in sorted(policies):
        terms_for_policy = sorted(
            (d for d in originals if d.policy_number == policy), key=lambda d: d.term_start
        )
        for earlier, later in zip(terms_for_policy, terms_for_policy[1:], strict=False):
            if later.term_start != earlier.term_end + timedelta(days=1):
                found.term_gaps_or_overlaps += 1

    cases = json.loads(RAG_CASES.read_text(encoding="utf-8"))["cases"]
    found.rag_cases = len(cases)
    found.rag_claims = sorted({case["claim_number"] for case in cases})
    found.rag_cases_searching_policy_wording = sum(
        1
        for case in cases
        if any(not ref.startswith("JVM-EV-") for ref in case.get("expected_evidence", []))
    )

    found.desk_policies = _desk_policies()
    found.desk_policies_without_document = [p for p in found.desk_policies if p not in policies]
    found.documents_for_unknown_policies = sum(
        1 for d in documents if d.policy_number not in found.desk_policies
    )

    homeowners = [d for d in documents if d.policy_number.startswith("JVM-HO-")]
    found.homeowners_documents = len(homeowners)
    core_texts: set[str] = set()
    for document in homeowners:
        sections = {s.heading: s.text for s in document.sections}
        if all(heading in sections for heading in HOMEOWNERS_CORE):
            found.homeowners_with_core_sections += 1
            core_texts.add("\n".join(sections[h] for h in HOMEOWNERS_CORE))
    found.distinct_core_texts = len(core_texts)

    found.editions = dict(Counter(d.policy_form for d in documents))
    for clause, old_words, new_words in EDITION_CLAUSES:
        old = sum(
            1 for d in documents if d.policy_form == OLD_EDITION and old_words in texts[d.doc_id]
        )
        new = sum(
            1 for d in documents if d.policy_form == NEW_EDITION and new_words in texts[d.doc_id]
        )
        found.clause_counts[clause] = (old, new)

    for claim, policy, loss_date in _seeded_claims():
        document = document_for_loss(policy, loss_date)
        if document and document.policy_form == OLD_EDITION:
            found.seeded_claims_on_old_edition.append((claim, document.doc_id))
    return found


def report(found: Findings) -> str:
    old = found.editions.get(OLD_EDITION, 0)
    new = found.editions.get(NEW_EDITION, 0)
    lines = [
        "Week 2 data findings: figures from the files in this repository",
        "",
        f"Policy documents: {found.documents} ({found.first_terms} first terms, "
        f"{found.renewals} renewals, {len(found.amendments)} mid-term amendments)",
        f"Policies they cover: {found.policies} ("
        + ", ".join(f"{n} {line}" for line, n in found.policies_by_line.items())
        + f"), in {', '.join(found.states)}",
        "",
        f"1. Contractor's test questions: {found.rag_cases}, on {len(found.rag_claims)} claims "
        f"({', '.join(found.rag_claims)}); searching policy wording: "
        f"{found.rag_cases_searching_policy_wording}",
        f"2. Policies the desk knows: {len(found.desk_policies)}; with no policy document: "
        f"{', '.join(found.desk_policies_without_document) or 'none'}; documents for policies "
        f"the desk doesn't know: {found.documents_for_unknown_policies}",
        f"3. Homeowners documents: {found.homeowners_documents}; with the same six wording "
        f"sections: {found.homeowners_with_core_sections}; distinct texts of those six: "
        f"{found.distinct_core_texts}",
        f"4. Homeowners editions: 07/19 = {old}, 01/24 = {new}",
    ]
    for clause, (old_count, new_count) in found.clause_counts.items():
        lines.append(f"   {clause}: 07/19 wording in {old_count}, 01/24 wording in {new_count}")
    for claim, doc_id in found.seeded_claims_on_old_edition:
        lines.append(f"   Seeded claim on the 07/19 edition: {claim} ({doc_id})")
    lines.append(f"   Mid-term amendments: {len(found.amendments)}")
    for amendment in found.amendments:
        lines.append(
            f"   {amendment.doc_id}  effective {amendment.effective_from:%m/%d/%Y}  "
            f"replaces {amendment.replaces}  term {amendment.term}"
        )
    lines += [
        f"5. Documents that start with a declarations page (named insured): "
        f"{found.documents_with_declarations_first} of {found.documents}",
        f"6. Documents with the '{ENDORSEMENTS_HEADING}' heading: "
        f"{found.documents_with_endorsements_heading}",
        "7. Consistency:",
        f"   files {found.files}, parsed {found.documents}, duplicate ids {found.duplicate_ids}",
        f"   endorsements listed but not attached, or attached but not listed: "
        f"{found.endorsement_mismatches}",
        f"   state endorsement not matching the state: {found.state_endorsement_mismatches}",
        f"   gaps or overlaps between terms: {found.term_gaps_or_overlaps}",
        f"   amendments pointing to a missing document: {found.dangling_amendments}",
    ]
    return "\n".join(lines)


def main() -> int:
    print(report(compute()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
