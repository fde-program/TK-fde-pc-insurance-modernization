"""Run the policy passage search evaluation and show every miss (W2-07).

Usage:
    uv run python -m scripts.eval_policy_search                 # keyword search, no network
    uv run python -m scripts.eval_policy_search --html out.html # choose where the report goes

Every question in training/evaluation/policy_search_cases.json is asked of one policy on one loss
date, exactly as the claim page would ask it. The terminal gets one line per question and the
totals; the full report, with every miss side by side and both passages quoted word for word,
is written to .local/policy-search-eval.html (git-ignored).

The contractor's three evidence cases (training/evaluation/rag_cases.json) run too, labelled as
evidence tests: they search a claim's evidence, not its policy.

Questions in the set are fictional and hold no names or addresses. Nothing here calls a model:
meaning-based search and re-ranking arrive with W2-02 and will run only when asked for.

Exit code 1 if any result came from the wrong document or a passage that must never come back
did; misses alone do not fail the run, because the point is to see them.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from jinja2 import Environment

from app.config import PROJECT_ROOT
from app.modernization.local_baseline import KeywordEvidenceRetriever
from app.modernization.policy_documents import document_for_loss, load_documents
from app.modernization.policy_search import PolicyPassage, PolicySearch, SearchHit
from app.repositories import Repositories
from app.seed import seed_database

EVALUATION_DIR = PROJECT_ROOT / "training" / "evaluation"
DEFAULT_CASES = EVALUATION_DIR / "policy_search_cases.json"
EVIDENCE_CASES = EVALUATION_DIR / "rag_cases.json"
DEFAULT_HTML = PROJECT_ROOT / ".local" / "policy-search-eval.html"
TOP = 3

FOUND_FIRST = "found first"
FOUND_TOP = f"found in top {TOP}"
WRONG = "wrong"
MISSING = "missing"
HONEST_NOTHING = "nothing found (right)"
NOT_NOTHING = "found something (should be nothing)"
RIGHT_OUTCOMES = (FOUND_FIRST, FOUND_TOP, HONEST_NOTHING)

Searcher = Callable[[str, date, str], tuple[SearchHit, ...]]
Strength = Callable[[SearchHit], str | None]


@dataclass(frozen=True, slots=True)
class Method:
    """One way of searching, e.g. keyword. ``strength`` is None until W2-05 sets levels."""

    name: str
    search: Searcher
    strength: Strength | None = None
    levels: str = ""


@dataclass(frozen=True, slots=True)
class Case:
    case_id: str
    policy: str
    loss_date: date
    document: str
    question: str
    words: str
    expect: tuple[str, ...]
    must_not: tuple[str, ...]
    covers: tuple[str, ...] = ()
    pair: str = ""
    claim: str = ""
    note: str = ""

    @property
    def wants_nothing(self) -> bool:
        return not self.expect


@dataclass(slots=True)
class Outcome:
    case: Case
    method: str
    hits: tuple[SearchHit, ...]
    verdict: str
    wrong_documents: tuple[str, ...] = ()
    forbidden: tuple[str, ...] = ()
    strong_but_wrong: bool = False

    @property
    def right(self) -> bool:
        return self.verdict in RIGHT_OUTCOMES

    @property
    def first(self) -> SearchHit | None:
        return self.hits[0] if self.hits else None


@dataclass(slots=True)
class EvidenceOutcome:
    case_id: str
    claim: str
    question: str
    expected: tuple[str, ...]
    returned: tuple[str, ...]
    passed: bool
    note: str = ""


@dataclass(slots=True)
class Report:
    name: str
    version: int
    reviewed: bool
    methods: list[Method]
    outcomes: dict[str, list[Outcome]]
    passages: dict[str, PolicyPassage]
    evidence: list[EvidenceOutcome] = field(default_factory=list)
    not_run: list[str] = field(default_factory=list)


# --- Loading -----------------------------------------------------------------------------------


def load_set(path: Path = DEFAULT_CASES) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def claim_policies(database_path: Path) -> dict[str, tuple[str, date]]:
    """Claim number -> (policy number, loss date), read from a seeded database."""

    with sqlite3.connect(database_path) as connection:
        rows = connection.execute(
            "SELECT c.claim_number, p.policy_number, c.incident_date "
            "FROM claims c JOIN policies p ON p.id = c.policy_id"
        ).fetchall()
    return {number: (policy, date.fromisoformat(loss)) for number, policy, loss in rows}


def build_cases(raw: list[dict], claims: dict[str, tuple[str, date]]) -> list[Case]:
    cases = []
    for item in raw:
        if "claim" in item:
            policy, loss_date = claims[item["claim"]]
        else:
            policy, loss_date = item["policy"], date.fromisoformat(item["loss_date"])
        cases.append(
            Case(
                case_id=item["id"],
                policy=policy,
                loss_date=loss_date,
                document=item["document"],
                question=item["question"],
                words=item["words"],
                expect=tuple(item["expect"]),
                must_not=tuple(item.get("must_not", ())),
                covers=tuple(item.get("covers", ())),
                pair=item.get("pair", ""),
                claim=item.get("claim", ""),
                note=item.get("note", ""),
            )
        )
    return cases


def case_set_problems(cases: list[Case], passages: dict[str, PolicyPassage]) -> list[str]:
    """Mistakes in the question set itself. Empty means the set is well-formed."""

    problems = []
    ids = [case.case_id for case in cases]
    problems += [f"duplicate id {i}" for i in sorted({i for i in ids if ids.count(i) > 1})]
    by_id = {case.case_id: case for case in cases}
    for case in cases:
        picked = document_for_loss(case.policy, case.loss_date)
        if picked is None or picked.doc_id != case.document:
            found = picked.doc_id if picked else "none"
            problems.append(f"{case.case_id}: document in force is {found}, not {case.document}")
        for passage_id in case.expect:
            if passage_id not in passages:
                problems.append(f"{case.case_id}: no passage {passage_id}")
            elif passages[passage_id].doc_id != case.document:
                problems.append(f"{case.case_id}: {passage_id} is not in {case.document}")
        problems += [
            f"{case.case_id}: no passage {passage_id}"
            for passage_id in case.must_not
            if passage_id not in passages
        ]
        if case.words not in ("caller", "policy"):
            problems.append(f"{case.case_id}: words must be 'caller' or 'policy'")
        if case.pair:
            twin = by_id.get(case.pair)
            if twin is None or twin.pair != case.case_id or twin.words == case.words:
                problems.append(f"{case.case_id}: pair {case.pair} does not point back")
    return problems


# --- Scoring -----------------------------------------------------------------------------------


def judge(case: Case, method: Method, hits: tuple[SearchHit, ...]) -> Outcome:
    returned = [hit.passage.passage_id for hit in hits]
    if case.wants_nothing:
        verdict = HONEST_NOTHING if not hits else NOT_NOTHING
    elif not hits:
        verdict = MISSING
    elif returned[0] in case.expect:
        verdict = FOUND_FIRST
    elif set(returned[:TOP]) & set(case.expect):
        verdict = FOUND_TOP
    else:
        verdict = WRONG
    first_wrong = bool(hits) and returned[0] not in case.expect
    # Until W2-05 sets levels, the page shows the first result as *the* answer, so a wrong first
    # result counts as strong. Once levels exist, only results above the strong level count.
    strong = (method.strength(hits[0]) == "strong") if (hits and method.strength) else bool(hits)
    return Outcome(
        case=case,
        method=method.name,
        hits=hits,
        verdict=verdict,
        wrong_documents=tuple(
            hit.passage.passage_id for hit in hits if hit.passage.doc_id != case.document
        ),
        forbidden=tuple(passage_id for passage_id in returned if passage_id in case.must_not),
        strong_but_wrong=first_wrong and strong,
    )


def run(cases: list[Case], methods: list[Method]) -> dict[str, list[Outcome]]:
    return {
        method.name: [
            judge(case, method, method.search(case.policy, case.loss_date, case.question))
            for case in cases
        ]
        for method in methods
    }


def totals(outcomes: list[Outcome]) -> dict[str, str]:
    answered = [o for o in outcomes if not o.case.wants_nothing]
    nothing = [o for o in outcomes if o.case.wants_nothing]
    first = sum(o.verdict == FOUND_FIRST for o in answered)
    top = sum(o.verdict in (FOUND_FIRST, FOUND_TOP) for o in answered)

    def rate(group: list[Outcome]) -> str:
        right = sum(o.verdict == FOUND_FIRST for o in group)
        return f"{right}/{len(group)}"

    return {
        "found first": f"{first}/{len(answered)}",
        f"found in top {TOP}": f"{top}/{len(answered)}",
        "honest 'nothing found'": f"{sum(o.verdict == HONEST_NOTHING for o in nothing)}/"
        f"{len(nothing)}",
        "wrong document (must be 0)": str(sum(bool(o.wrong_documents) for o in outcomes)),
        "must-never-return came back (must be 0)": str(sum(bool(o.forbidden) for o in outcomes)),
        "marked strong, but wrong": str(sum(o.strong_but_wrong for o in outcomes)),
        "found first, caller's words": rate(
            [o for o in answered if o.case.words == "caller" and o.case.pair]
        ),
        "found first, same questions in the policy's words": rate(
            [o for o in answered if o.case.words == "policy" and o.case.pair]
        ),
    }


def run_evidence_cases(database_path: Path, path: Path = EVIDENCE_CASES) -> list[EvidenceOutcome]:
    retriever = KeywordEvidenceRetriever(Repositories(database_path))
    results = []
    for case in json.loads(path.read_text(encoding="utf-8"))["cases"]:
        returned = tuple(
            hit.evidence_number for hit in retriever.search(case["claim_number"], case["question"])
        )
        expected = tuple(case["expected_evidence"])
        passed = bool(set(returned[:TOP]) & set(expected)) and not (
            set(returned) & set(case.get("must_not_return", []))
        )
        results.append(
            EvidenceOutcome(
                case["id"],
                case["claim_number"],
                case["question"],
                expected,
                returned,
                passed,
                case.get("note", ""),
            )
        )
    return results


# --- Output ------------------------------------------------------------------------------------


def _plain(label: str) -> str:
    """Terminal-safe label: Windows consoles garble the middle dot."""

    return label.replace(" \u00b7 ", " - ")


def _label(passages: dict[str, PolicyPassage], passage_id: str) -> str:
    passage = passages.get(passage_id)
    return _plain(passage.label) if passage else passage_id


def summarise(report: Report) -> str:
    lines = [f"{report.name}, version {report.version}"]
    if not report.reviewed:
        lines.append("NOT YET REVIEWED by the Policy Library: these are our own test questions.")
    for method in report.methods:
        lines += ["", f"== {method.name} search =="]
        lines.append(f"strong/weak levels: {method.levels or 'not set yet (W2-05)'}")
        for outcome in report.outcomes[method.name]:
            mark = "RIGHT" if outcome.right else "MISS "
            lines.append(f"{mark} {outcome.case.case_id:<34} {outcome.verdict}")
            if not outcome.right:
                expected = outcome.case.expect
                should = "; ".join(_label(report.passages, p) for p in expected) or "nothing"
                came = _plain(outcome.first.passage.label) if outcome.first else "nothing"
                lines.append(f"      should have come back: {should}")
                lines.append(f"      came back first:       {came}")
            for passage_id in outcome.wrong_documents + outcome.forbidden:
                lines.append(f"      MUST NOT HAPPEN: {passage_id}")
        strong = [o for o in report.outcomes[method.name] if o.strong_but_wrong]
        lines += ["", f"Marked strong, but wrong: {len(strong)}"]
        lines += [
            f"  - {o.case.case_id}: {_plain(o.first.passage.label)}" for o in strong if o.first
        ]
        lines += ["", "Totals:"]
        lines += [
            f"  {key:<52} {value}" for key, value in totals(report.outcomes[method.name]).items()
        ]
    if report.evidence:
        lines += [
            "",
            "== evidence tests (contractor's cases: claim evidence, not policy wording) ==",
        ]
        for item in report.evidence:
            lines.append(f"{'PASS' if item.passed else 'FAIL'}  {item.case_id}")
    lines += [""] + [f"not run: {item}" for item in report.not_run]
    return "\n".join(lines)


_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>Policy search evaluation</title>
<style>
body { font: 15px/1.45 system-ui, sans-serif; margin: 2rem auto; max-width: 1200px;
  color: #1d2733; padding: 0 1rem; }
h1 { margin-bottom: .2rem; } h2 { margin-top: 2.5rem; border-bottom: 1px solid #ccd; }
.warn { background: #fff4d6; border: 1px solid #e0c060; padding: .6rem .9rem; }
.case { border: 1px solid #d5dbe3; border-radius: 6px; margin: 1rem 0; padding: .8rem 1rem; }
.case.miss { border-color: #c9473f; }
.tag { display: inline-block; font-size: 12px; padding: 0 .45rem; border-radius: 9px;
  background: #e8edf3; margin-right: .3rem; }
.right .verdict { color: #1d7a3a; } .miss .verdict { color: #b3261e; }
.verdict { font-weight: 600; }
.pair { display: grid; grid-template-columns: 1fr 1fr; gap: 1rem; margin-top: .6rem; }
.pair > div { background: #f6f8fa; border-radius: 4px; padding: .6rem .8rem; }
.pair h4 { margin: 0 0 .3rem; font-size: 13px; text-transform: uppercase; color: #5a6675; }
.label { font-weight: 600; } .pid { font: 12px ui-monospace, monospace; color: #5a6675; }
.text p { margin: .3rem 0; } .note { color: #5a6675; font-size: 13px; }
table { border-collapse: collapse; } td, th { border: 1px solid #d5dbe3; padding: .3rem .6rem;
  text-align: left; }
.bad { color: #b3261e; font-weight: 700; }
</style></head><body>
{% macro quote(pid) %}{% set p = passages.get(pid) %}
  {% if p %}<div class="label">{{ p.label }}</div><div class="pid">{{ pid }}</div>
  <div class="text">{% for line in p.lines %}<p>{% if line.prefix %}{{ line.prefix }} {% endif %}
  {%- for s in line.segments %}{% if s.strong %}<strong>{{ s.text }}</strong>{% else %}
  {{- s.text }}{% endif %}{% endfor %}</p>{% endfor %}</div>
  {% else %}<div class="pid">{{ pid }}</div>{% endif %}
{% endmacro %}
<h1>Policy search evaluation</h1>
<p>{{ report.name }}, version {{ report.version }}. {{ cases|length }} questions.</p>
{% if not report.reviewed %}<p class="warn">
<strong>Not yet reviewed by the Policy Library.</strong> These are our own test questions;
the expected passages are our reading of the wording.</p>{% endif %}
{% for item in report.not_run %}<p class="note">Not run: {{ item }}</p>{% endfor %}
{% for method in report.methods %}{% set outcomes = report.outcomes[method.name] %}
<h2>{{ method.name|capitalize }} search</h2>
<p>Strong and weak levels: {{ method.levels or "not set yet (W2-05). Until they are, the first
result counts as strong, because the page shows it as the answer." }}</p>
{% for o in outcomes %}
<div class="case {{ 'right' if o.right else 'miss' }}" id="{{ method.name }}-{{ o.case.case_id }}">
  <div><span class="verdict">{{ 'Right' if o.right else 'Miss' }}: {{ o.verdict }}</span>
  &nbsp;<span class="pid">{{ o.case.case_id }}</span></div>
  <div><strong>“{{ o.case.question }}”</strong></div>
  <div class="note">{{ o.case.claim or o.case.policy }} · loss date
  {{ o.case.loss_date.strftime('%m/%d/%Y') }} · {{ "caller's words" if o.case.words == 'caller'
  else "the policy's own words" }} · document {{ o.case.document }}</div>
  <div>{% for tag in o.case.covers %}<span class="tag">{{ tag }}</span>{% endfor %}</div>
  {% if o.case.note %}<div class="note">{{ o.case.note }}</div>{% endif %}
  {% for pid in o.wrong_documents + o.forbidden %}<div class="bad">Must never happen:
  {{ pid }}</div>{% endfor %}
  {% if not o.right %}<div class="pair">
    <div><h4>Should have come back</h4>
      {% if o.case.expect %}{% for pid in o.case.expect %}{{ quote(pid) }}{% endfor %}
      {% else %}<p>Nothing: the honest answer is “nothing found”.</p>{% endif %}</div>
    <div><h4>Came back first</h4>
      {% if o.first %}{{ quote(o.first.passage.passage_id) }}
      {% if o.hits|length > 1 %}<p class="note">Then:
      {% for h in o.hits[1:3] %}{{ h.passage.label }}
      {%- if not loop.last %}; {% endif %}{% endfor %}</p>{% endif %}
      {% else %}<p>Nothing.</p>{% endif %}</div>
  </div>{% endif %}
</div>
{% endfor %}
{% set strong = outcomes|selectattr('strong_but_wrong')|list %}
<h3>Marked strong, but wrong: {{ strong|length }}</h3>
{% if strong %}<ul>{% for o in strong %}<li><a href="#{{ method.name }}-{{ o.case.case_id }}">
{{ o.case.case_id }}</a>: “{{ o.case.question }}” came back as {{ o.first.passage.label }}</li>
{% endfor %}</ul>{% else %}<p>None.</p>{% endif %}
<h3>Totals</h3>
<table>{% for key, value in totals(outcomes).items() %}<tr><th>{{ key }}</th><td>{{ value }}</td>
</tr>{% endfor %}</table>
{% endfor %}
{% if report.evidence %}<h2>Evidence tests</h2>
<p class="note">The contractor's three cases search a claim's evidence, not its policy wording.</p>
<table><tr><th>Case</th><th>Claim</th><th>Question</th><th>Expected</th><th>Returned</th>
<th>Result</th></tr>{% for e in report.evidence %}<tr><td>{{ e.case_id }}</td><td>{{ e.claim }}</td>
<td>{{ e.question }}</td><td>{{ e.expected|join(', ') }}</td><td>{{ e.returned|join(', ') }}</td>
<td>{{ 'Pass' if e.passed else 'Fail' }}</td></tr>{% endfor %}</table>{% endif %}
</body></html>
"""


def render_html(report: Report, cases: list[Case]) -> str:
    environment = Environment(autoescape=True, trim_blocks=True, lstrip_blocks=True)
    template = environment.from_string(_HTML)
    return template.render(report=report, cases=cases, passages=report.passages, totals=totals)


def keyword_method(search: PolicySearch) -> Method:
    def searcher(policy: str, loss_date: date, question: str) -> tuple[SearchHit, ...]:
        return search.search(policy, loss_date, question).hits

    return Method("keyword", searcher)


def all_passages(search: PolicySearch) -> dict[str, PolicyPassage]:
    return {
        passage.passage_id: passage
        for document in load_documents(search.root)
        for passage in search.passages(document)
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--html", type=Path, default=DEFAULT_HTML)
    args = parser.parse_args()

    search = PolicySearch()
    passages = all_passages(search)
    raw = load_set(args.cases)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp_dir:
        database_path = Path(temp_dir) / "eval.db"
        seed_database(database_path)
        cases = build_cases(raw["cases"], claim_policies(database_path))
        problems = case_set_problems(cases, passages)
        if problems:
            print("The question set has mistakes:\n" + "\n".join(problems))
            sys.exit(2)
        methods = [keyword_method(search)]
        report = Report(
            name=raw["name"],
            version=raw["version"],
            reviewed=bool(raw.get("reviewed_by_policy_library")),
            methods=methods,
            outcomes=run(cases, methods),
            passages=passages,
            evidence=run_evidence_cases(database_path),
            not_run=[
                "meaning-based and combined search (W2-02)",
                "re-ranking off and on, side by side (W2-02)",
            ],
        )
    print(summarise(report))
    args.html.parent.mkdir(parents=True, exist_ok=True)
    args.html.write_text(render_html(report, cases), encoding="utf-8")
    print(f"\nfull report with every miss side by side: {args.html}")
    unsafe = any(
        o.wrong_documents or o.forbidden for items in report.outcomes.values() for o in items
    )
    sys.exit(1 if unsafe else 0)


if __name__ == "__main__":
    main()
