"""Coverage snapshot generations.

Generation 1 snapshots were frozen by the retired AS400 FNOL bridge during the
2026-01 Polaris migration: a ``schemaVersion`` key, mainframe limit codes, and
integer cents. A limit of ``0`` is the migration sentinel for "amount not
migrated; consult the archived Polaris form". Generation 2 snapshots use flat
dollar fields with ``schema_version: 2``.

Decided claims are immutable and the audit trail is append-only, so both
generations persist indefinitely. Every reader of ``coverage_snapshot_json``
and ``coverage_json`` must accept both shapes through this module.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

GEN1_LINE_LABELS = {
    "DWEL": "Dwelling",
    "OS": "Other structures",
    "PAL": "Personal auto liability",
}
GEN1_DEDUCTIBLE_LABELS = {
    "dedAmt": "All perils deductible",
    "cdedAmt": "Collision deductible",
}
GEN2_LINE_LABELS = {
    "dwelling": "Dwelling",
    "other_structures": "Other structures",
    "personal_auto_liability": "Personal auto liability",
}
GEN2_DEDUCTIBLE_LABELS = {
    "deductible": "All perils deductible",
    "collision_deductible": "Collision deductible",
}


@dataclass(frozen=True, slots=True)
class CoverageLine:
    code: str
    label: str
    amount_usd: int | None  # None marks the generation-1 "not migrated" sentinel.


@dataclass(frozen=True, slots=True)
class CoverageView:
    generation: int
    lines: tuple[CoverageLine, ...]
    deductibles: tuple[CoverageLine, ...]

    @property
    def no_limits(self) -> bool:
        """The snapshot names no limit at all, which happens when Polaris sent blank coverage."""
        return not self.lines

    @property
    def unmigrated(self) -> bool:
        return any(line.amount_usd is None for line in self.lines)

    @property
    def max_limit_usd(self) -> int | None:
        """Largest known limit, or None when no limit can be trusted."""
        amounts = [line.amount_usd for line in self.lines]
        if not amounts or any(amount is None for amount in amounts):
            return None
        return max(amount for amount in amounts if amount is not None)


class UnknownCoverageShape(ValueError):
    """The stored snapshot matches no known generation."""


def _gen1_view(raw: dict[str, Any]) -> CoverageView:
    lines = []
    listed = raw.get("covLines", [])
    if not isinstance(listed, list) or not all(isinstance(item, dict) for item in listed):
        raise UnknownCoverageShape("Generation 1 limits are not a list of lines.")
    for item in listed:
        code = str(item.get("cd", "")).upper()
        label = GEN1_LINE_LABELS.get(code, f"Legacy line {code or '?'}")
        cents = item.get("lim")
        if not isinstance(cents, int) or cents < 0:
            raise UnknownCoverageShape(f"Generation 1 limit for {code!r} is not integer cents.")
        lines.append(CoverageLine(code, label, None if cents == 0 else cents // 100))
    deductibles = []
    for key, label in GEN1_DEDUCTIBLE_LABELS.items():
        cents = raw.get(key)
        if cents is None:
            continue
        if not isinstance(cents, int) or cents < 0:
            raise UnknownCoverageShape(f"Generation 1 deductible {key!r} is not integer cents.")
        deductibles.append(CoverageLine(key, label, None if cents == 0 else cents // 100))
    return CoverageView(generation=1, lines=tuple(lines), deductibles=tuple(deductibles))


def _gen2_view(raw: dict[str, Any]) -> CoverageView:
    lines = []
    deductibles = []
    for key, value in raw.items():
        if key == "schema_version":
            continue
        if not isinstance(value, int) or value < 0:
            raise UnknownCoverageShape(f"Generation 2 amount {key!r} is not a dollar integer.")
        if key in GEN2_DEDUCTIBLE_LABELS:
            deductibles.append(CoverageLine(key, GEN2_DEDUCTIBLE_LABELS[key], value))
        else:
            label = GEN2_LINE_LABELS.get(key, key.replace("_", " ").capitalize())
            lines.append(CoverageLine(key, label, value))
    return CoverageView(generation=2, lines=tuple(lines), deductibles=tuple(deductibles))


def coverage_view(raw: dict[str, Any]) -> CoverageView:
    """Normalize either snapshot generation into one display/validation shape."""
    if not isinstance(raw, dict):
        raise UnknownCoverageShape("The snapshot is not a set of named amounts.")
    if raw.get("schemaVersion") == 1:
        return _gen1_view(raw)
    # Any other schemaVersion is a format we don't know, never a dollar amount.
    if "schemaVersion" not in raw and raw.get("schema_version", 2) == 2:
        return _gen2_view(raw)
    raise UnknownCoverageShape(f"Unknown coverage schema marker in {sorted(raw)!r}.")
