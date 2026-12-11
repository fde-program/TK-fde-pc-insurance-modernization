"""Build the read-only, redacted evidence packet that the claim assistant may see.

Model inputs are built from an explicit allowlist. A field reaches the packet only if this
module names it. Policyholder names, property addresses, loss locations and ``AS400-*`` case
references never do, and free text is scrubbed for them, and for email addresses and phone
numbers, as a second line of defence.

Coverage amounts come only from the claim's frozen snapshot, through ``app.legacy.coverage``.
An unmigrated generation-1 limit is stated as unknown; it is never filled in from the current
policy mirror or a policy document.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date

from app.legacy.coverage import CoverageView, UnknownCoverageShape, coverage_view
from app.modernization.policy_documents import document_for_loss
from app.repositories import Repositories

LEGACY_REF_RE = re.compile(r"AS400[-\s]?\d+", re.IGNORECASE)
LEGACY_SYSTEM_RE = re.compile(r"\bAS400\b", re.IGNORECASE)
LEGACY_UNKNOWN_REF = "AS400-000000"
REDACTED_NAME = "[policyholder]"
REDACTED_ADDRESS = "[property address]"
REDACTED_REF = "[legacy case reference]"
REDACTED_EMAIL = "[email address]"
REDACTED_PHONE = "[phone number]"
EMAIL_RE = re.compile(r"\b[\w.%+-]+@[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}\b", re.IGNORECASE)
# North American numbers with separators or brackets: "555-201-7788", "(555) 201 7788",
# "+1 555.201.7788". Digits must be grouped 3-3-4 with a separator, so claim numbers, dates,
# money and checksums never match.
PHONE_RE = re.compile(
    r"(?<![\w-])(?:\+?1[\s.-]?)?(?:\(\d{3}\)\s?|\d{3}[\s.-])\d{3}[\s.-]\d{4}(?![\w-])"
)

CLAIM_FIELDS = (
    "claim_number",
    "policy_number",
    "status",
    "loss_type",
    "incident_date",
    "summary",
    "created_at",
    "decision",
    "decided_at",
    "effective_date",
    "expiry_date",
    "policy_status",
)
EVIDENCE_FIELDS = ("evidence_number", "title", "category", "status", "source", "body")


@dataclass(frozen=True, slots=True)
class Source:
    """One citable piece of the packet. ``source_id`` is what an answer must cite."""

    source_id: str
    kind: str
    title: str
    text: str


@dataclass(frozen=True, slots=True)
class ClaimPacket:
    claim_number: str
    sources: tuple[Source, ...]
    caveats: tuple[str, ...]
    coverage: CoverageView | None
    policy_document_id: str | None
    sent_fields: dict[str, tuple[str, ...]] = field(default_factory=dict)
    redactor: Redactor | None = field(default=None, repr=False, compare=False)

    def clean_question(self, question: str) -> str:
        """Apply the packet's redaction to a typed question before any answerer sees it."""

        if self.redactor is None:
            return question
        return self.redactor(question)

    @property
    def source_ids(self) -> frozenset[str]:
        return frozenset(source.source_id for source in self.sources)

    def source(self, source_id: str) -> Source | None:
        return next((item for item in self.sources if item.source_id == source_id), None)

    def to_model_input(self) -> str:
        """Deterministic JSON text: stable ordering keeps the prompt cache-friendly."""

        payload = {
            "claim_number": self.claim_number,
            "caveats": list(self.caveats),
            "sources": [
                {"id": item.source_id, "kind": item.kind, "title": item.title, "text": item.text}
                for item in self.sources
            ],
        }
        return json.dumps(payload, indent=1, sort_keys=True, ensure_ascii=False)


class Redactor:
    """Scrubs values the model must never see from free text."""

    def __init__(self, *, holder_name: str, property_address: str) -> None:
        self._exact: list[tuple[str, str]] = []
        if property_address:
            self._exact.append((property_address, REDACTED_ADDRESS))
            street = property_address.split(",", 1)[0].strip()
            if street and street != property_address:
                self._exact.append((street, REDACTED_ADDRESS))
        if holder_name:
            self._exact.append((holder_name, REDACTED_NAME))
            # Polaris extracts write "LAST, FIRST"; split on punctuation so each part matches.
            # Two-letter parts ("Li", "Wu") are names too. Single letters are initials: matching
            # them would blank every "a" or "I" in the question, so they are left alone.
            for part in re.split(r"[^\w'-]+", holder_name):
                if len(part) >= 2:
                    self._exact.append((part, REDACTED_NAME))

    def __call__(self, text: str | None) -> str:
        if not text:
            return ""
        cleaned = LEGACY_REF_RE.sub(REDACTED_REF, text)
        cleaned = LEGACY_SYSTEM_RE.sub("legacy", cleaned)
        # Contact details are removed for anyone, not only the policyholder.
        cleaned = EMAIL_RE.sub(REDACTED_EMAIL, cleaned)
        cleaned = PHONE_RE.sub(REDACTED_PHONE, cleaned)
        for value, replacement in self._exact:
            cleaned = re.sub(rf"\b{re.escape(value)}\b", replacement, cleaned, flags=re.IGNORECASE)
        return cleaned


def _coverage_text(view: CoverageView) -> str:
    lines = [f"Snapshot generation: {view.generation} (frozen when the claim was first recorded)"]
    for line in view.lines:
        amount = (
            "UNKNOWN - limit was not migrated from the legacy system"
            if line.amount_usd is None
            else f"${line.amount_usd:,}"
        )
        lines.append(f"Limit - {line.label}: {amount}")
    for line in view.deductibles:
        amount = (
            "UNKNOWN - deductible was not migrated from the legacy system"
            if line.amount_usd is None
            else f"${line.amount_usd:,}"
        )
        lines.append(f"Deductible - {line.label}: {amount}")
    return "\n".join(lines)


def build_claim_packet(repositories: Repositories, claim_number: str) -> ClaimPacket | None:
    claim = repositories.get_claim(claim_number)
    if claim is None:
        return None
    redact = Redactor(
        holder_name=claim.get("holder_name") or "",
        property_address=claim.get("property_address") or "",
    )
    caveats: list[str] = []
    sources: list[Source] = []

    claim_lines = [f"{name}: {redact(str(claim.get(name) or ''))}" for name in CLAIM_FIELDS]
    claim_lines.append(
        f"verified_evidence: {claim['verified_count']} of {len(claim['evidence'])} records"
    )
    sources.append(Source("CLAIM", "claim", "Claim record", "\n".join(claim_lines)))

    view: CoverageView | None = None
    try:
        view = coverage_view(claim["coverage_snapshot"])
    except UnknownCoverageShape:
        caveats.append("The frozen coverage snapshot has an unrecognised shape; limits unknown.")
    if view is not None:
        sources.append(
            Source("COVERAGE", "coverage", "Frozen coverage snapshot", _coverage_text(view))
        )
        if view.generation == 1:
            caveats.append(
                "This claim predates the 2026-01 migration and carries a generation-1 coverage "
                "snapshot."
            )
        if view.unmigrated or any(line.amount_usd is None for line in view.deductibles):
            caveats.append(
                "At least one coverage amount was not migrated and is unknown. Do not infer it "
                "from the current policy or any policy document."
            )
    if claim.get("legacy_case_ref") == LEGACY_UNKNOWN_REF:
        caveats.append("The legacy case reference is the pre-migration 'unknown' placeholder.")
    if claim.get("policy_status") and claim["policy_status"] != "ACTIVE":
        caveats.append(
            f"The policy is now {claim['policy_status'].lower()} in the mirror; the claim is "
            "assessed against its frozen snapshot."
        )

    for item in sorted(claim["evidence"], key=lambda row: row["evidence_number"]):
        body = [f"{name}: {redact(str(item.get(name) or ''))}" for name in EVIDENCE_FIELDS[2:]]
        body.append(f"checksum_recorded: {'yes' if item.get('sha256') else 'no'}")
        sources.append(
            Source(item["evidence_number"], "evidence", redact(item["title"]), "\n".join(body))
        )
        if not item.get("sha256"):
            caveats.append(
                f"{item['evidence_number']} has no integrity checksum (migration backfill paused)."
            )
        if item.get("status") != "VERIFIED":
            caveats.append(f"{item['evidence_number']} is {item['status'].lower()}, not verified.")
    if not claim["evidence"]:
        caveats.append("No evidence has been recorded for this claim.")

    document = None
    try:
        document = document_for_loss(
            claim["policy_number"], date.fromisoformat(claim["incident_date"])
        )
    except ValueError:
        document = None
    if document is None:
        caveats.append("No policy wording document was found for the term covering the loss date.")
    else:
        for section in document.sections:
            sources.append(
                Source(section.source_id, "policy_wording", section.heading, redact(section.text))
            )

    return ClaimPacket(
        claim_number=claim["claim_number"],
        sources=tuple(sources),
        caveats=tuple(dict.fromkeys(caveats)),
        coverage=view,
        policy_document_id=document.doc_id if document else None,
        redactor=redact,
        sent_fields={
            "claim": CLAIM_FIELDS,
            "coverage": ("frozen snapshot via app.legacy.coverage",),
            "evidence": EVIDENCE_FIELDS + ("checksum_recorded",),
            "policy_document": ("policy wording sections only; declarations page excluded",),
        },
    )
