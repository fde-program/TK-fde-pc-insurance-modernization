"""Run the policy passage search evaluation and show every miss (W2-07).

Usage:
    uv run python -m scripts.eval_policy_search                       # keyword only, no network
    uv run python -m scripts.eval_policy_search --mode titan          # + meaning and combined
    uv run python -m scripts.eval_policy_search --mode titan --rerank # + re-ranking off vs on
    uv run python -m scripts.eval_policy_search --html out.html       # where the report goes

Every question in training/evaluation/policy_search_cases.json is asked of one policy on one loss
date, exactly as the claim page would ask it. The terminal gets one line per question and the
totals; the full report, with every miss side by side and both passages quoted word for word,
is written to .local/policy-search-eval.html (git-ignored).

The contractor's three evidence cases (training/evaluation/rag_cases.json) run too, labelled as
evidence tests: they search a claim's evidence, not its policy.

Questions in the set are fictional and hold no names or addresses. Keyword search needs no
network. ``--mode titan`` embeds the questions with Titan through the gateway (passages come from
the .local cache after the first run); ``--rerank`` adds one Claude Haiku call per question, so
run it sparingly: it counts against the gateway's daily allowance.

Strong and weak levels (W2-05): every method is judged with the levels the page uses
(``app/modernization/policy_levels.py``), so results below the show level are not shown and the
first result counts as "strong" only if it meets the strong level. "Marked strong, but wrong"
lists every shown result marked strong that is not an expected passage, wherever it sits on the
page, not only the first. The run also tries every candidate level, picks levels with the
written rules in ``policy_levels.CHOICE_RULES`` (they judge the first result), prints the table,
and warns when the levels in the app differ from what the rules pick.

Each search asks for every candidate, but the combined ranking is the same one the page gets:
keyword and meaning are always fused whole, whatever the number of results asked for.

Exit code 1 if any result came from the wrong document or a passage that must never come back
did; misses alone do not fail the run, because the point is to see them.
"""

from __future__ import annotations

import argparse
import json
import math
import sqlite3
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path

from jinja2 import Environment

from app.config import PROJECT_ROOT, Settings, bedrock_setup_problem, gateway_setup_problem
from app.modernization.local_baseline import KeywordEvidenceRetriever
from app.modernization.policy_documents import document_for_loss, load_documents
from app.modernization.policy_embeddings import meaning_index_from_settings
from app.modernization.policy_levels import (
    CHOICE_RULES,
    LEVELS,
    MAX_RIGHT_HIDDEN,
    MAX_STRONG_WRONG_SHARE,
    STRONG,
    Levels,
)
from app.modernization.policy_rerank import HaikuReranker
from app.modernization.policy_search import (
    COMBINED,
    KEYWORD,
    MEANING,
    PolicyPassage,
    PolicySearch,
    SearchHit,
)
from app.repositories import Repositories
from app.seed import seed_database

EVALUATION_DIR = PROJECT_ROOT / "training" / "evaluation"
DEFAULT_CASES = EVALUATION_DIR / "policy_search_cases.json"
EVIDENCE_CASES = EVALUATION_DIR / "rag_cases.json"
DEFAULT_HTML = PROJECT_ROOT / ".local" / "policy-search-eval.html"
TOP = 3
SHOWN = 5
"""How many results the page shows."""
CANDIDATES = 50
"""How many unmarked candidates each search returns, so levels can be tried after the search."""

FOUND_FIRST = "found first"
FOUND_TOP = f"found in top {TOP}"
WRONG = "wrong"
MISSING = "missing"
HONEST_NOTHING = "nothing found (right)"
NOT_NOTHING = "found something (should be nothing)"
RIGHT_OUTCOMES = (FOUND_FIRST, FOUND_TOP, HONEST_NOTHING)

Searcher = Callable[[str, date, str], tuple[SearchHit, ...]]


@dataclass(frozen=True, slots=True)
class Method:
    """One way of searching, e.g. keyword.

    ``search`` returns unmarked candidates, best first; ``levels_key`` names the levels in
    ``policy_levels.LEVELS`` the page applies to them ("keyword", "meaning", "combined",
    "reranked"). ``levels`` overrides them (tests only).
    """

    name: str
    search: Searcher
    levels_key: str = "keyword"
    levels: Levels | None = None
    fallbacks: list[str] = field(default_factory=list)
    """Plain reasons, one per question where this method could not run and fell back."""

    @property
    def anchor(self) -> str:
        return self.name.replace(" + ", "-").replace(" ", "-")

    @property
    def page_levels(self) -> Levels:
        return self.levels or LEVELS[self.levels_key]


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
    strong_wrong: tuple[str, ...] = ()
    """Every shown result marked strong that is not an expected passage, in page order (any
    strong result, on a question whose honest answer is nothing)."""
    candidates: tuple[SearchHit, ...] = ()
    """Every candidate before levels were applied, for trying other levels."""

    @property
    def strong_but_wrong(self) -> bool:
        return bool(self.strong_wrong)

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
    usage: list[str] = field(default_factory=list)
    choices: dict[str, LevelChoice] = field(default_factory=dict)
    """Method name -> the levels the written rules pick from this run's candidates."""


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


def apply_levels(levels: Levels, candidates: tuple[SearchHit, ...]) -> tuple[SearchHit, ...]:
    """What the page shows: candidates meeting the show level, marked, at most ``SHOWN``."""

    shown = [replace(hit, strength=levels.strength(hit)) for hit in candidates if levels.shown(hit)]
    return tuple(shown[:SHOWN])


def judge(case: Case, method: Method, candidates: tuple[SearchHit, ...]) -> Outcome:
    hits = apply_levels(method.page_levels, candidates)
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
    return Outcome(
        case=case,
        method=method.name,
        hits=hits,
        verdict=verdict,
        wrong_documents=tuple(
            hit.passage.passage_id for hit in hits if hit.passage.doc_id != case.document
        ),
        forbidden=tuple(passage_id for passage_id in returned if passage_id in case.must_not),
        strong_wrong=tuple(
            hit.passage.passage_id
            for hit in hits
            if hit.strength == STRONG and hit.passage.passage_id not in case.expect
        ),
        candidates=candidates,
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
        "results marked strong, but wrong (any position)": str(
            sum(len(o.strong_wrong) for o in outcomes)
        ),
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


# --- Choosing the levels (W2-05) ---------------------------------------------------------------

_SIMILARITIES = tuple(round(0.05 + 0.025 * step, 3) for step in range(23))  # 0.05 .. 0.60
_KEYWORD_SCORES = tuple(round(0.5 * step, 1) for step in range(1, 17))  # 0.5 .. 8.0
_KEYWORD_ESCAPES = (None, 1.5, 2.0, 2.5, 3.0, 4.0)


@dataclass(frozen=True, slots=True)
class LevelTry:
    """How one candidate level did over the whole question set."""

    levels: Levels
    right_shown: int
    """Answerable questions whose right passage is still among the results shown."""
    right_hidden: int
    """Of those the method found with no levels, how many this level hides."""
    honest_nothing: int
    strong_right: int
    strong_wrong: int
    """First results marked strong: right, and wrong (or anything, on a no-answer question)."""

    @property
    def strong_wrong_share(self) -> float:
        marked = self.strong_right + self.strong_wrong
        return self.strong_wrong / marked if marked else 0.0


@dataclass(slots=True)
class LevelChoice:
    method: str
    levels_key: str
    picked: Levels | None
    page: Levels
    show_tries: list[LevelTry]
    strong_tries: list[LevelTry]
    answerable: int
    no_answer: int

    @property
    def matches_page(self) -> bool:
        return self.picked == self.page


def try_levels(outcomes: list[Outcome], levels: Levels) -> LevelTry:
    right_shown = right_hidden = honest = strong_right = strong_wrong = 0
    for outcome in outcomes:
        expect = set(outcome.case.expect)
        hits = apply_levels(levels, outcome.candidates)
        if outcome.case.wants_nothing:
            honest += not hits
        else:
            found = {hit.passage.passage_id for hit in outcome.candidates[:SHOWN]} & expect
            shown = {hit.passage.passage_id for hit in hits} & expect
            right_shown += bool(shown)
            right_hidden += bool(found) and not shown
        if hits and hits[0].strength == STRONG:
            if hits[0].passage.passage_id in expect:
                strong_right += 1
            else:
                strong_wrong += 1
    return LevelTry(levels, right_shown, right_hidden, honest, strong_right, strong_wrong)


def _show_candidates(key: str) -> list[Levels]:
    if key == "keyword":
        return [Levels(key, show_keyword=k) for k in _KEYWORD_SCORES]
    if key == "meaning":
        return [Levels(key, show_similarity=s) for s in _SIMILARITIES]
    tries = [
        Levels(key, show_similarity=s, show_keyword=k)
        for s in _SIMILARITIES
        for k in _KEYWORD_ESCAPES
    ]
    if key == "reranked":  # Haiku has already left out what does not answer
        tries.insert(0, Levels(key))
    return tries


def _with_strong(show: Levels, key: str) -> list[Levels]:
    """Strong levels to try with the chosen show level: never below it.

    A strong level below the show level would read as laxer than what is shown at all, and
    (for combined) would mark results that are shown only by the keyword escape as strong.
    """

    if key == "keyword":
        floor = show.show_keyword or 0.0
        return [replace(show, strong_keyword=k) for k in _KEYWORD_SCORES if k >= floor]
    floor = show.show_similarity or 0.0
    return [replace(show, strong_similarity=s) for s in _SIMILARITIES if s >= floor]


def choose_levels(method: Method, outcomes: list[Outcome]) -> LevelChoice:
    """Pick the show level, then the strong level, with the rules in ``CHOICE_RULES``.

    Show level: of the levels that hide at most ``MAX_RIGHT_HIDDEN`` right answers, the one
    with the most honest "nothing found", then the most right answers shown, then the higher
    level. Strong level: the lowest, at or above the show level, at which at most
    ``MAX_STRONG_WRONG_SHARE`` of the first results marked strong are wrong and at least one
    right first result is marked strong.
    """

    key = method.levels_key
    show_tries = [try_levels(outcomes, levels) for levels in _show_candidates(key)]
    allowed = [t for t in show_tries if t.right_hidden <= MAX_RIGHT_HIDDEN]
    picked = None
    strong_tries: list[LevelTry] = []
    if allowed:
        best = max(
            allowed,
            key=lambda t: (
                t.honest_nothing,
                t.right_shown,
                t.levels.show_similarity or 0.0,
                math.inf if t.levels.show_keyword is None else t.levels.show_keyword,
            ),
        )
        strong_tries = [try_levels(outcomes, levels) for levels in _with_strong(best.levels, key)]
        good = [
            t
            for t in strong_tries
            if t.strong_right and t.strong_wrong_share <= MAX_STRONG_WRONG_SHARE
        ]
        picked = good[0].levels if good else best.levels
    return LevelChoice(
        method=method.name,
        levels_key=key,
        picked=picked,
        page=method.page_levels,
        show_tries=show_tries,
        strong_tries=strong_tries,
        answerable=sum(not o.case.wants_nothing for o in outcomes),
        no_answer=sum(o.case.wants_nothing for o in outcomes),
    )


RERANK_OFF = "combined"
RERANK_ON = "combined + re-ranking"


@dataclass(frozen=True, slots=True)
class RerankChange:
    case_id: str
    off: str
    on: str
    first_off: str
    first_on: str


def rerank_changes(report: Report) -> tuple[list[RerankChange], list[RerankChange]]:
    """(misses re-ranking fixed, misses it caused), comparing combined with re-ranking off/on."""

    if RERANK_OFF not in report.outcomes or RERANK_ON not in report.outcomes:
        return [], []
    fixed, caused = [], []
    for off, on in zip(report.outcomes[RERANK_OFF], report.outcomes[RERANK_ON], strict=True):
        change = RerankChange(
            off.case.case_id,
            off.verdict,
            on.verdict,
            off.first.passage.label if off.first else "nothing",
            on.first.passage.label if on.first else "nothing",
        )
        if not off.right and on.right:
            fixed.append(change)
        elif off.right and not on.right:
            caused.append(change)
    return fixed, caused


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
        lines.append(f"levels the page uses: {method.page_levels.describe()}")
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
            f"  - {o.case.case_id}: {_label(report.passages, passage_id)}"
            for o in strong
            for passage_id in o.strong_wrong
        ]
        lines += ["", "Totals:"]
        lines += [
            f"  {key:<52} {value}" for key, value in totals(report.outcomes[method.name]).items()
        ]
    if len(report.methods) > 1:
        lines += ["", "== side by side =="]
        names = [method.name for method in report.methods]
        lines.append(f"{'question':<34} " + " | ".join(f"{name:<22}" for name in names))
        for index, outcome in enumerate(report.outcomes[names[0]]):
            cells = [report.outcomes[name][index].verdict for name in names]
            lines.append(f"{outcome.case.case_id:<34} " + " | ".join(f"{c:<22}" for c in cells))
        lines += ["", "Totals side by side:"]
        table = {name: totals(report.outcomes[name]) for name in names}
        for key in table[names[0]]:
            lines.append(f"  {key:<52} " + " | ".join(f"{table[n][key]:<8}" for n in names))
    lines += level_lines(report)
    fixed, caused = rerank_changes(report)
    if RERANK_ON in report.outcomes:
        lines += ["", "== re-ranking off vs on =="]
        lines.append(f"misses re-ranking fixed: {len(fixed)}")
        lines += [f"  + {c.case_id}: {c.off} -> {c.on}" for c in fixed]
        lines.append(f"misses re-ranking caused: {len(caused)}")
        lines += [f"  - {c.case_id}: {c.off} -> {c.on}" for c in caused]
    for method in report.methods:
        if method.fallbacks:
            lines.append(
                f"WARNING: {method.name} fell back on {len(method.fallbacks)} question(s): "
                f"{method.fallbacks[0]}"
            )
    if report.evidence:
        lines += [
            "",
            "== evidence tests (contractor's cases: claim evidence, not policy wording) ==",
        ]
        for item in report.evidence:
            lines.append(f"{'PASS' if item.passed else 'FAIL'}  {item.case_id}")
    lines += [""] + [f"not run: {item}" for item in report.not_run]
    lines += report.usage
    return "\n".join(lines)


def level_lines(report: Report) -> list[str]:
    if not report.choices:
        return []
    lines = ["", "== strong and weak levels (W2-05) =="]
    lines += [f"rule: {rule}" for rule in CHOICE_RULES]
    for name, choice in report.choices.items():
        lines.append(f"{name}:")
        lines.append(f"  the page uses:   {choice.page.describe()}")
        if choice.picked is None:
            lines.append(f"  the rules pick:  nothing (no level hides {MAX_RIGHT_HIDDEN} or fewer)")
        else:
            lines.append(f"  the rules pick:  {choice.picked.describe()}")
            shown = try_levels(report.outcomes[name], choice.picked)
            lines.append(
                f"  with them: right answer shown {shown.right_shown}/{choice.answerable} "
                f"({shown.right_hidden} hidden), honest 'nothing found' "
                f"{shown.honest_nothing}/{choice.no_answer}, first result strong and right "
                f"{shown.strong_right}, strong but wrong {shown.strong_wrong}"
            )
        if not choice.matches_page:
            lines.append(
                f"  WARNING: app/modernization/policy_levels.py differs from what the rules "
                f"pick for {choice.levels_key}"
            )
    return lines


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
tr.picked td { background: #e3f4e8; font-weight: 600; }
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
{% for line in report.usage %}<p class="note">{{ line }}</p>{% endfor %}
{% for item in report.not_run %}<p class="note">Not run: {{ item }}</p>{% endfor %}
{% for method in report.methods if method.fallbacks %}<p class="bad">{{ method.name|capitalize }}
fell back on {{ method.fallbacks|length }} question(s): {{ method.fallbacks[0] }}</p>{% endfor %}
{% if report.methods|length > 1 %}
<h2>Side by side</h2>
<table><tr><th>Question</th>{% for m in report.methods %}<th>{{ m.name|capitalize }}</th>
{% endfor %}</tr>
{% for o in report.outcomes[report.methods[0].name] %}{% set i = loop.index0 %}<tr>
<td>“{{ o.case.question }}”<br><span class="pid">{{ o.case.case_id }}</span></td>
{% for m in report.methods %}{% set r = report.outcomes[m.name][i] %}
<td class="{{ 'right' if r.right else 'miss' }}"><a class="verdict"
href="#{{ m.anchor }}-{{ o.case.case_id }}">{{ r.verdict }}</a></td>{% endfor %}</tr>
{% endfor %}</table>
<h3>Totals side by side</h3>
<table><tr><th></th>{% for m in report.methods %}<th>{{ m.name|capitalize }}</th>{% endfor %}</tr>
{% set first = totals(report.outcomes[report.methods[0].name]) %}
{% for key in first %}<tr><th>{{ key }}</th>{% for m in report.methods %}
<td>{{ totals(report.outcomes[m.name])[key] }}</td>{% endfor %}</tr>{% endfor %}</table>
{% endif %}
{% if rerank %}
<h2>Re-ranking off and on</h2>
<h3>Misses re-ranking fixed: {{ rerank[0]|length }}</h3>
{% if rerank[0] %}<ul>{% for c in rerank[0] %}<li>{{ c.case_id }}: {{ c.off }} → {{ c.on }}
(first was {{ c.first_off }}, now {{ c.first_on }})</li>{% endfor %}</ul>{% endif %}
<h3>Misses re-ranking caused: {{ rerank[1]|length }}</h3>
{% if rerank[1] %}<ul>{% for c in rerank[1] %}<li>{{ c.case_id }}: {{ c.off }} → {{ c.on }}
(first was {{ c.first_off }}, now {{ c.first_on }})</li>{% endfor %}</ul>{% endif %}
{% endif %}
{% if report.choices %}
<h2 id="levels">Strong and weak levels (W2-05)</h2>
<p>Levels are picked from these test questions with written rules, not by eye:</p>
<ul>{% for rule in rules %}<li>{{ rule }}</li>{% endfor %}</ul>
<p class="note">Picked and measured on the same {{ cases|length }} questions, only
{{ (report.choices.values()|first).no_answer }} of which have no answer, so treat the levels as
a first setting to re-check as the question set grows.</p>
{% for name, c in report.choices.items() %}
<h3>{{ name|capitalize }}</h3>
<p>The page uses: <strong>{{ c.page.describe() }}</strong>.<br>
The rules pick: <strong>{{ c.picked.describe() if c.picked else "nothing" }}</strong>
{% if not c.matches_page %}<span class="bad">(differs from the app)</span>{% endif %}</p>
<details><summary>Every show level tried ({{ c.show_tries|length }})</summary>
<table><tr><th>Level</th><th>Right answer shown (of {{ c.answerable }})</th>
<th>Right answers hidden</th><th>Honest "nothing found" (of {{ c.no_answer }})</th></tr>
{% for t in c.show_tries %}<tr{% if c.picked
  and t.levels.show_similarity == c.picked.show_similarity
  and t.levels.show_keyword == c.picked.show_keyword %} class="picked"{% endif %}>
<td>{{ t.levels.describe().split(';')[0] }}</td><td>{{ t.right_shown }}</td>
<td>{{ t.right_hidden }}</td><td>{{ t.honest_nothing }}</td></tr>{% endfor %}</table></details>
{% if c.strong_tries %}<details><summary>Every strong level tried, with that show level
({{ c.strong_tries|length }})</summary>
<table><tr><th>Level</th><th>First result strong and right</th><th>Strong but wrong</th>
<th>Share wrong</th></tr>
{% for t in c.strong_tries %}<tr{% if c.picked == t.levels %} class="picked"{% endif %}>
<td>{{ t.levels.describe().split('; ')[1] }}</td><td>{{ t.strong_right }}</td>
<td>{{ t.strong_wrong }}</td><td>{{ '%.0f'|format(100 * t.strong_wrong_share) }}%</td></tr>
{% endfor %}</table></details>{% endif %}
{% endfor %}
{% endif %}
{% for method in report.methods %}{% set outcomes = report.outcomes[method.name] %}
<h2>{{ method.name|capitalize }} search</h2>
<p>Levels the page uses: {{ method.page_levels.describe() }}. Results below the show level are
not shown; the first result counts as strong only if it meets the strong level.</p>
{% for o in outcomes %}
<div class="case {{ 'right' if o.right else 'miss' }}"
  id="{{ method.anchor }}-{{ o.case.case_id }}">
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
    <div><h4>Came back first{% if o.first %} ({{ o.first.strength }} match){% endif %}</h4>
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
{% if strong %}<ul>{% for o in strong %}<li><a href="#{{ method.anchor }}-{{ o.case.case_id }}">
{{ o.case.case_id }}</a>: “{{ o.case.question }}” showed
{% for pid in o.strong_wrong %}{{ passages[pid].label }} (strong)
{%- if not loop.last %}; {% endif %}{% endfor %}</li>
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
    has_rerank = RERANK_ON in report.outcomes
    return template.render(
        report=report,
        cases=cases,
        passages=report.passages,
        totals=totals,
        rules=CHOICE_RULES,
        rerank=rerank_changes(report) if has_rerank else None,
    )


def search_method(search: PolicySearch, name: str, how: str, rerank: bool = False) -> Method:
    """A ``Method`` that asks ``search`` as the page would, with a fixed method.

    It returns unmarked candidates; ``judge`` applies the page's levels, so other levels can be
    tried on the same candidates. If meaning or re-ranking could not run for a question, the
    reason is recorded in ``fallbacks`` so the report never passes off keyword results as
    meaning results.
    """

    method = Method(name, lambda *_: ())

    def searcher(policy: str, loss_date: date, question: str) -> tuple[SearchHit, ...]:
        result = search.search(
            policy,
            loss_date,
            question,
            method=how,
            rerank=rerank,
            limit=CANDIDATES,
            apply_levels=False,
        )
        if result.method != how or (rerank and not result.reranked):
            method.fallbacks.append(result.notices[0] if result.notices else "fell back")
        return result.hits

    key = "reranked" if rerank else how
    return Method(name, searcher, levels_key=key, fallbacks=method.fallbacks)


def keyword_method(search: PolicySearch) -> Method:
    return search_method(search, "keyword", KEYWORD)


def methods_for(search: PolicySearch, *, meaning: bool, rerank: bool) -> list[Method]:
    methods = [keyword_method(search)]
    if meaning:
        methods += [
            search_method(search, "meaning", MEANING),
            search_method(search, RERANK_OFF, COMBINED),
        ]
    if rerank:
        methods.append(search_method(search, RERANK_ON, COMBINED, rerank=True))
    return methods


def usage_lines(search: PolicySearch) -> list[str]:
    """Counts only: how many model calls the run made and their tokens. Never content."""

    lines = []
    if search.meaning is not None:
        embedder = search.meaning.embedder
        lines.append(
            f"Titan: {search.meaning.passage_requests} passage embedding(s) sent (the rest came "
            f"from the .local cache), {search.meaning.query_requests} question embedding(s), "
            f"{getattr(embedder, 'input_tokens', 0)} input tokens"
        )
    if search.reranker is not None:
        reranker = search.reranker
        lines.append(
            f"Claude Haiku re-ranking: {getattr(reranker, 'calls', 0)} call(s), "
            f"{getattr(reranker, 'input_tokens', 0)} input and "
            f"{getattr(reranker, 'output_tokens', 0)} output tokens"
        )
    return lines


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
    parser.add_argument(
        "--mode",
        choices=("keyword", "titan"),
        default="keyword",
        help="keyword: no network. titan: also search by meaning and combined (uses the gateway).",
    )
    parser.add_argument(
        "--rerank",
        action="store_true",
        help="Also run combined search with Claude Haiku re-ranking (one call per question).",
    )
    args = parser.parse_args()
    if args.rerank and args.mode != "titan":
        parser.error("--rerank needs --mode titan (it re-ranks the combined results)")

    search = PolicySearch()
    if args.mode == "titan":
        Settings.from_env()  # loads .env, so the gateway settings are visible
        if problem := bedrock_setup_problem():
            parser.error(f"--mode titan needs Titan through the gateway: {problem}")
        search.meaning, _ = meaning_index_from_settings("auto")
    if args.rerank:
        if problem := gateway_setup_problem():
            parser.error(f"--rerank needs the FDE gateway: {problem}")
        search.reranker = HaikuReranker()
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
        methods = methods_for(search, meaning=args.mode == "titan", rerank=args.rerank)
        not_run = []
        if args.mode != "titan":
            not_run.append("meaning-based and combined search (add --mode titan)")
        if not args.rerank:
            not_run.append("re-ranking off and on, side by side (add --mode titan --rerank)")
        report = Report(
            name=raw["name"],
            version=raw["version"],
            reviewed=bool(raw.get("reviewed_by_policy_library")),
            methods=methods,
            outcomes=run(cases, methods),
            passages=passages,
            evidence=run_evidence_cases(database_path),
            not_run=not_run,
        )
        report.usage = usage_lines(search)
        report.choices = {
            method.name: choose_levels(method, report.outcomes[method.name]) for method in methods
        }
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
