"""Read-only lookup of the policy wording that applied on a loss date.

The policy documents under ``fixtures/policy_documents`` hold one policy term each: a
declarations page (named insured, premises address, limits) followed by the policy wording.
Amended versions (``-A1``) replace an earlier version from an effective date inside the term.

Only the *wording* sections are exposed. The declarations page is never returned because it
carries the policyholder's name and address, and because coverage amounts for a claim must come
from the claim's frozen snapshot, never from a policy document.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path

from app.config import FIXTURES_DIR

POLICY_DOCUMENTS_DIR = FIXTURES_DIR / "policy_documents"

_DOC_ID_RE = re.compile(r"^- \*\*Document:\*\* (?P<doc_id>JVM-DOC-[A-Z0-9-]+)\s*$", re.MULTILINE)
_POLICY_RE = re.compile(r"^\| Policy number \| (?P<policy>JVM-[A-Z]{2}-\d+) \|", re.MULTILINE)
_PERIOD_RE = re.compile(
    r"^\| Policy period \| (?P<start>\d{2}/\d{2}/\d{4}) to (?P<end>\d{2}/\d{2}/\d{4})",
    re.MULTILINE,
)
_REPLACES_RE = re.compile(r"^- \*\*Replaces:\*\* (?P<doc_id>JVM-DOC-[A-Z0-9-]+)", re.MULTILINE)
_EFFECTIVE_RE = re.compile(r"effective (?P<date>\d{2}/\d{2}/\d{4})")
_POLICY_FORM_RE = re.compile(r"^\| Policy form \| (?P<form>[^|]+?) \|", re.MULTILINE)
# A form line in the declarations' forms list, e.g. "- JV-HO 208 (01/24) Water Backup and ...".
# Indented sub-bullets (limits) and plain-language notes are not forms and are skipped.
_FORM_LINE_RE = re.compile(r"^- (?P<form>JV-[A-Z]{2} [A-Z0-9 ]+? \(\d{2}/\d{2}\) .+?)\s*$")
_FORMS_HEADING = "### Forms and endorsements"
_WORDING_HEADING = "## Policy wording"


@dataclass(frozen=True, slots=True)
class PolicySection:
    source_id: str
    heading: str
    text: str


@dataclass(frozen=True, slots=True)
class PolicyDocument:
    doc_id: str
    policy_number: str
    term_start: date
    term_end: date
    effective_from: date
    replaces: str | None
    sections: tuple[PolicySection, ...]
    # Form numbers and names only, read from the declarations. No names, addresses or amounts.
    policy_form: str = ""
    forms: tuple[str, ...] = ()


def _us_date(value: str) -> date:
    return datetime.strptime(value, "%m/%d/%Y").date()


def _slug(heading: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", heading.lower()).strip("-")


def _wording_sections(doc_id: str, text: str) -> tuple[PolicySection, ...]:
    _, marker, wording = text.partition(_WORDING_HEADING)
    if not marker:
        return ()
    sections: list[PolicySection] = []
    for chunk in re.split(r"^### ", wording, flags=re.MULTILINE)[1:]:
        heading, _, body = chunk.partition("\n")
        heading = heading.strip()
        body = body.strip()
        if heading and body:
            sections.append(PolicySection(f"{doc_id}#{_slug(heading)}", heading, body))
    return tuple(sections)


def _forms_list(text: str) -> tuple[str, ...]:
    declarations, _, _ = text.partition(_WORDING_HEADING)
    _, marker, block = declarations.partition(_FORMS_HEADING)
    if not marker:
        return ()
    forms = []
    for line in block.splitlines():
        match = _FORM_LINE_RE.match(line)
        if match:
            forms.append(match["form"])
    return tuple(forms)


def parse_policy_document(text: str) -> PolicyDocument | None:
    doc_id = _DOC_ID_RE.search(text)
    policy = _POLICY_RE.search(text)
    period = _PERIOD_RE.search(text)
    if not (doc_id and policy and period):
        return None
    term_start = _us_date(period["start"])
    policy_form = _POLICY_FORM_RE.search(text)
    replaces = _REPLACES_RE.search(text)
    effective_from = term_start
    if replaces:
        effective = _EFFECTIVE_RE.search(text)
        if effective:
            effective_from = _us_date(effective["date"])
    return PolicyDocument(
        doc_id=doc_id["doc_id"],
        policy_number=policy["policy"],
        term_start=term_start,
        term_end=_us_date(period["end"]),
        effective_from=effective_from,
        replaces=replaces["doc_id"] if replaces else None,
        sections=_wording_sections(doc_id["doc_id"], text),
        policy_form=policy_form["form"].strip() if policy_form else "",
        forms=_forms_list(text),
    )


@lru_cache(maxsize=4)
def load_documents(root: Path) -> tuple[PolicyDocument, ...]:
    documents = []
    for path in sorted(root.rglob("JVM-DOC-*.md")):
        parsed = parse_policy_document(path.read_text(encoding="utf-8"))
        if parsed is not None:
            documents.append(parsed)
    return tuple(documents)


def document_for_loss(
    policy_number: str, loss_date: date, *, root: Path = POLICY_DOCUMENTS_DIR
) -> PolicyDocument | None:
    """Return the document version in force for ``policy_number`` on ``loss_date``.

    An amended version only applies from its effective date, so a loss before the amendment
    reads the original version even though the amendment is newer.
    """

    candidates = [
        document
        for document in load_documents(root)
        if document.policy_number == policy_number
        and document.term_start <= loss_date <= document.term_end
        and document.effective_from <= loss_date
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda document: (document.effective_from, document.doc_id))


def later_versions(
    document: PolicyDocument, *, root: Path = POLICY_DOCUMENTS_DIR
) -> tuple[PolicyDocument, ...]:
    """Versions of the same policy term that take effect after ``document``.

    They exist, but they were not in force on a loss date that selected ``document``: the page
    lists them as "not in force on the loss date" and they are never searched.
    """

    return tuple(
        sorted(
            (
                other
                for other in load_documents(root)
                if other.policy_number == document.policy_number
                and other.term_start == document.term_start
                and other.effective_from > document.effective_from
            ),
            key=lambda other: (other.effective_from, other.doc_id),
        )
    )
