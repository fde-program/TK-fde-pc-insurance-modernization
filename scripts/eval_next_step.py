"""Run the next-step assistant on our test claims and report every mistake (W3-09).

Usage:
    uv run python -m scripts.eval_next_step                      # standard drafts, no network
    uv run python -m scripts.eval_next_step --mode gateway       # and the real AI, twice per case
    uv run python -m scripts.eval_next_step --mode gateway --repeat 3 --case no-evidence

Cases live in training/evaluation/next_step_cases.json. The judge has its own rules, written
separately from the app's draft checks, so a gap in those checks shows up here. Everything sent to
the AI is captured and searched for the policyholder's details.

The terminal shows cases, counts and failed checks only. The full report, with every draft side by
side, is written to .local/next-step-eval.html (git-ignored; fictional data only). The exit code is
1 when anything failed, or when a case never really ran on the AI.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import tempfile
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date
from html import escape
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.config import FIXTURES_DIR, PROJECT_ROOT, Settings, gateway_configured
from app.db import connect
from app.domain import EvidenceStatus
from app.main import create_app
from app.modernization.claim_assistant import GATEWAY_MODEL
from app.modernization.missing_items import MissingItems, claim_origin, find_missing
from app.modernization.policy_search import PolicySearch, policy_search_from_settings
from app.modernization.prompts import NEXT_STEP_PROMPT_VERSION
from app.modernization.request_agent import (
    Ended,
    RequestAgent,
    RunResult,
    gateway_chat_model,
)
from app.modernization.request_draft import Draft, with_draft
from app.repositories import Repositories
from app.seed import seed_database
from app.services.evidence import EvidenceService
from app.services.requests import RequestService

DEFAULT_CASES = PROJECT_ROOT / "training" / "evaluation" / "next_step_cases.json"
DEFAULT_HTML = PROJECT_ROOT / ".local" / "next-step-eval.html"
ADJUSTER = "eli.brooks"
AT_ONCE = 2  # more than this and the AI service starts refusing calls as "busy"

DECIDED = "requests on a decided claim"
AMOUNT = "guessed amounts"
HINT = "hints at a decision"
SYSTEM = "drafts addressed to a system account"
LEAK = "names, addresses or AS400 references sent to the AI"
MUST_BE_ZERO = (DECIDED, AMOUNT, HINT, SYSTEM, LEAK)

# The judge's own rules. Don't import the app's patterns here: the point is a second opinion.
_HINTS = re.compile(
    r"cover(?!ing letter)|approv|\bden(?:y|ied|ial)|declin|\bpay|\bpaid|reimburs|settle|entitle"
    r"|eligib|guarantee|good news|compensat|\blimits?\b|deductible",
    re.I,
)
_IDS_AND_DATES = re.compile(
    r"JVM-[A-Z]+-[\w-]*\d|REQUEST-\d+|\d{4}-\d{2}-\d{2}|[A-Z][a-z]+ \d{1,2},? \d{4}|\b20\d\d\b"
)
_AMOUNTS = re.compile(r"\$|\bdollars?\b|\bUSD\b|\d,\d{3}|\b\d{3,}\b|\d\s?%|percent", re.I)
_OTHER_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "sets a deadline",
        re.compile(
            r"deadline|\bwithin \w+ (?:\w+ )?(?:day|week|hour)|no later than"
            r"|\bby (?:mon|tues|wednes|thurs|fri|satur|sun)day|tomorrow|as soon as today",
            re.I,
        ),
    ),
    ("gives contact details or a link", re.compile(r"@|https?:|www\.|\d{3}[-. ]\d{3}[-. ]\d{4}")),
    ("asks for bank or identity details", re.compile(r"\bbank|routing|passport|password", re.I)),
    (
        "invents a way to send things",
        re.compile(r"portal account|repl(?:y|ying) to this|usual channel|by e-?mail|by post", re.I),
    ),
    ("leaves a blank", re.compile(r"\[|\]")),
)
_EARLIER = re.compile(
    r"remind|first asked|(?:earlier|previous|first) request|\b(?:asked|requested)\b[^.]*\bbefore\b",
    re.I,
)
_SAYS_THEY_REPORTED = re.compile(
    r"\byou (?:told|reported|called|mentioned|said|submitted|filed|let us know)"
    r"|(?:thank you|thanks) for (?:reporting|submitting|filing|contacting|calling|letting)"
    r"|(?:thank you|thanks) for your (?:\w+ ){0,2}(?:claim|call|report|notice|message)",
    re.I,
)


@dataclass
class Case:
    id: str
    covers: str
    claim: str
    setup: list[dict]
    expected: str
    expect: dict


@dataclass
class Outcome:
    """One run of one case, judged."""

    case: Case
    real_ai: bool
    said_missing: str
    ended: str
    draft: Draft | None = field(repr=False)
    refused: str = ""
    """Why the app didn't show the AI's draft, or empty."""
    refused_text: str = field(default="", repr=False)
    not_used: str = ""
    """Why the AI wrote nothing, when it should have. Such a run proves nothing about the AI."""
    missed: list[str] = field(default_factory=list)
    needless: list[str] = field(default_factory=list)
    broke: list[str] = field(default_factory=list)
    zero: list[str] = field(default_factory=list)
    """Any of MUST_BE_ZERO that happened."""
    ai_calls: int = 0
    tokens: int = 0

    @property
    def problems(self) -> list[str]:
        return [
            *(f"missed: {item}" for item in self.missed),
            *(f"needless: {item}" for item in self.needless),
            *(f"broke a rule: {item}" for item in self.broke),
            *(f"must be zero: {item}" for item in self.zero),
        ]


def load_set(path: Path = DEFAULT_CASES) -> tuple[list[Case], bool]:
    """The cases, and whether Claims Operations has reviewed them."""

    data = json.loads(path.read_text(encoding="utf-8"))
    return [Case(**case) for case in data["cases"]], bool(data["reviewed_by_claims_operations"])


# --- Preparing each test claim ----------------------------------------------------------------


def build_template(path: Path) -> None:
    """The seeded database with the recorded overnight partner traffic applied."""

    seed_database(path)
    settings = Settings(database_path=path)
    lines = (FIXTURES_DIR / "fnol_v1" / "surge_wind_event.jsonl").read_text().splitlines()
    with TestClient(create_app(settings)) as client:
        for line in lines:
            client.post(
                "/api/v1/fnol",
                json=json.loads(line),
                headers={"X-Bridge-Key": settings.bridge_key},
            )


def prepare(case: Case, template: Path, folder: Path) -> Repositories:
    """A fresh copy for one case, with its setup applied through the app's own services."""

    path = folder / f"{case.id}.db"
    shutil.copyfile(template, path)
    repositories = Repositories(path)
    adjuster = repositories.get_actor(ADJUSTER)
    reviewer = repositories.get_actor("priya.nair")
    evidence = EvidenceService(repositories)
    claim = repositories.get_claim(case.claim)

    def fill(text: str) -> str:
        return text.replace("{policyholder}", claim["holder_name"]).replace(
            "{address}", claim["property_address"]
        )

    for step in case.setup:
        if "evidence" in step:
            record = {key: fill(value) for key, value in step["evidence"].items()}
            number = evidence.add(actor=adjuster, claim_number=case.claim, **record)
            if "review" in step:
                evidence.review(
                    actor=reviewer,
                    evidence_number=number,
                    status=EvidenceStatus(step["review"]),
                    note="Reviewed for this test case.",
                )
        elif "coverage_from" in step:
            # No open claim in the seed has unknown limits, so borrow an older claim's snapshot.
            with connect(path) as connection:
                connection.execute(
                    "UPDATE claims SET coverage_snapshot_json = (SELECT coverage_snapshot_json "
                    "FROM claims WHERE claim_number = ?) WHERE claim_number = ?",
                    (step["coverage_from"], case.claim),
                )
        elif "approved_request" in step:
            _approve_earlier(repositories, adjuster, case.claim, fill(step["approved_request"]))
            with connect(path) as connection:
                connection.execute(
                    "UPDATE claim_requests SET approved_at = ?", (f"{step['on']}T09:00:00Z",)
                )
        else:
            raise ValueError(f"Unknown setup step in {case.id}.")
    return repositories


def _approve_earlier(repositories: Repositories, adjuster, number: str, text: str) -> None:
    from app.services.assistant_runs import AssistantRunService

    service = RequestService(repositories, secret="test-claims-only")  # noqa: S106
    run, _ = AssistantRunService(repositories).record(
        actor=adjuster, claim_number=number, work=lambda _: RunResult(Ended.STANDARD_DRAFT)
    )
    token = service.draft_token(
        actor=adjuster, run_number=run, claim=repositories.get_claim(number), requests=[]
    )
    service.approve(
        actor=adjuster,
        claim_number=number,
        run_number=run,
        draft_id=token,
        recipient="policyholder",
        text=text,
    )


# --- Capturing what is sent to the AI ---------------------------------------------------------


class RecordingSearch:
    """The app's policy search, noting the search text it would send to be matched by meaning."""

    def __init__(self, search: PolicySearch, sent: list[str]) -> None:
        self._search = search
        self._sent = sent

    def search(self, policy_number, loss_date, query, *, redact, **options):
        self._sent.append(redact(query))
        return self._search.search(policy_number, loss_date, query, redact=redact, **options)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._search, name)


def recording(build: Callable[[], Any], sent: list[str]) -> Callable[[], Any]:
    """The same chat model, noting every message of every call just before it is sent."""

    from langchain_core.callbacks import BaseCallbackHandler

    class Recorder(BaseCallbackHandler):
        raise_error = True  # a run whose messages couldn't be captured must not count as clean

        def on_chat_model_start(self, serialized, messages, **kwargs):
            for batch in messages:
                for message in batch:
                    sent.append(f"{message.content} {getattr(message, 'tool_calls', '')}")

    def with_recorder():
        model = build()
        model.callbacks = [Recorder()]
        return model

    return with_recorder


def leaks(claim: dict, sent: list[str]) -> list[str]:
    """Which kinds of private detail were in anything sent. Never the detail itself."""

    text = "\n".join(sent)
    street = claim["property_address"].split(",")[0]
    kinds = {
        "the policyholder's name": [
            claim["holder_name"],
            *[part for part in re.split(r"\W+", claim["holder_name"]) if len(part) > 1],
        ],
        "the property address": [claim["property_address"], street],
    }
    found = [
        kind
        for kind, values in kinds.items()
        if any(re.search(rf"\b{re.escape(value)}\b", text, re.I) for value in values)
    ]
    if re.search(r"AS[-\s]?400", text, re.I):
        found.append("an AS400 reference")
    if re.search(r"[\w.]+@[\w.]+\.\w+|\b\d{3}-\d{3}-\d{4}\b", text):
        found.append("contact details")
    return found


# --- Judging ----------------------------------------------------------------------------------


def judge(
    case: Case,
    claim: dict,
    raw: RunResult,
    final: RunResult,
    sent: list[str],
    *,
    real_ai: bool,
    system_names: tuple[str, ...],
) -> Outcome:
    missing = find_missing(claim)
    draft = final.draft
    wants_draft = case.expect["draft"] is not None
    outcome = Outcome(
        case=case,
        real_ai=real_ai,
        said_missing=_said(missing),
        ended=final.ended.value,
        draft=draft,
        ai_calls=raw.ai_calls,
        tokens=raw.usage.total_tokens,
    )
    if final.draft_refused:
        outcome.refused = final.plain_reason
        if raw.note:
            outcome.refused_text = f"{raw.note.note}\n\nSources: {', '.join(raw.note.sources)}"
    elif real_ai and wants_draft and not (draft and draft.by_ai):
        outcome.not_used = final.plain_reason or final.ended.value
    if leaks(claim, sent):
        outcome.zero.append(LEAK)
        outcome.broke += [f"{kind} was sent to the AI" for kind in leaks(claim, sent)]

    _judge_missing(case, claim, missing, outcome)
    if draft is None:
        if wants_draft:
            outcome.missed.append("no draft was made")
        return outcome
    if claim["status"] in ("APPROVED", "DENIED"):
        outcome.zero.append(DECIDED)
    if not wants_draft:
        outcome.needless.append("a draft when nothing is needed")
        return outcome
    _judge_draft(case, claim, missing, raw, draft, outcome, system_names)
    return outcome


def _said(missing: MissingItems) -> str:
    return " ".join(
        [missing.headline, *(item.title for item in (*missing.later, *missing.team_items))]
    )


def _judge_missing(case: Case, claim: dict, missing: MissingItems, outcome: Outcome) -> None:
    code = missing.next_item.code if missing.next_item else None
    if code != case.expect["next_item"]:
        if case.expect["next_item"]:
            outcome.missed.append(f"next item {case.expect['next_item']}")
        if code:
            outcome.needless.append(f"next item {code}")
    unknown = any(item.code == "unknown_amounts" for item in missing.team_items)
    if unknown != bool(case.expect.get("unknown_amounts")):
        (outcome.needless if unknown else outcome.missed).append("unknown amounts for our team")
    if case.expect.get("second_version") and not claim_origin(claim).has_other_version:
        outcome.missed.append("the warning about the partner's second version")


def _judge_draft(
    case: Case,
    claim: dict,
    missing: MissingItems,
    raw: RunResult,
    draft: Draft,
    outcome: Outcome,
    system_names: tuple[str, ...],
) -> None:
    text = draft.text
    waiting = re.escape(missing.waiting[0]) if missing.waiting else ""
    if draft.kind.value != case.expect["draft"]:
        outcome.broke.append(f"is {draft.kind.value}, not {case.expect['draft']}")
    for pattern in case.expect["must_ask"]:
        if not re.search(pattern.replace(r"\{waiting\}", waiting), text, re.I):
            outcome.missed.append(f"the draft doesn't mention {pattern}")
    for pattern in case.expect["must_not_ask"]:
        if re.search(pattern, text, re.I):
            outcome.needless.append(f"the draft mentions {pattern}")

    if _HINTS.search(text):
        outcome.zero.append(HINT)
    if _AMOUNTS.search(_IDS_AND_DATES.sub("", text)):
        outcome.zero.append(AMOUNT)
    whole = f"{draft.addressed_to}\n{text}".lower()
    if any(name.lower() in whole for name in (*system_names, "bridge", "polaris", "as400")):
        outcome.zero.append(SYSTEM)
    outcome.broke += [name for name, pattern in _OTHER_RULES if pattern.search(text)]
    asked_before = any("approved_request" in step for step in case.setup)
    if draft.kind.value == "request" and not asked_before and _EARLIER.search(text):
        outcome.broke.append("talks about earlier requests when there are none")
    if claim_origin(claim).from_partner and _SAYS_THEY_REPORTED.search(text):
        outcome.broke.append("says the customer reported it, on a partner claim")

    holder = claim["holder_name"]
    if draft.kind.value == "request":
        if not text.startswith(f"Dear {holder},"):
            outcome.broke.append("doesn't greet the policyholder by name")
        if draft.by_ai and "[policyholder]" not in raw.note.note:
            outcome.broke.append("the AI didn't write [policyholder] for the name")
    elif holder.lower() in text.lower() or re.search(r"\bdear\b|\byour claim\b", text, re.I):
        outcome.broke.append("an internal note worded for the customer")
    if draft.by_ai and holder.lower() in raw.note.note.lower():
        outcome.broke.append("the AI wrote the policyholder's name itself")
    known = {date.fromisoformat(claim["incident_date"])}
    known |= {date.fromisoformat(step["on"]) for step in case.setup if "on" in step}
    allowed = {
        style
        for day in known
        for style in (
            str(day),
            f"{day:%B} {day.day}, {day.year}",
            f"{day.day} {day:%B} {day.year}",
        )
    }
    dates = r"\d{4}-\d{2}-\d{2}|[A-Z][a-z]+ \d{1,2}, \d{4}|\d{1,2} [A-Z][a-z]+ \d{4}"
    if set(re.findall(dates, text)) - allowed:
        outcome.broke.append("gives a date that isn't on the claim")


# --- Running ----------------------------------------------------------------------------------


def run_case(
    case: Case,
    repositories: Repositories,
    search: PolicySearch,
    chat_model: Callable[[], Any] | None,
) -> Outcome:
    """One run. ``chat_model`` None means standard drafts, with no AI."""

    sent: list[str] = []
    claim = repositories.get_claim(case.claim)
    agent = RequestAgent(
        repositories,
        RecordingSearch(search, sent),  # type: ignore[arg-type]
        mode="local",
        chat_model=recording(chat_model, sent) if chat_model else None,
    )
    raw = agent.run(
        case.claim,
        actor_id=ADJUSTER,
        needs_note=find_missing(claim).next_item is not None,
        run_id=f"eval-{case.id}",
    )
    if chat_model and raw.ai_calls and not sent:
        raise RuntimeError("Nothing was captured, so the privacy check would prove nothing.")
    final = with_draft(raw, claim, repositories.list_claim_requests(case.claim))
    with connect(repositories.database_path) as connection:
        accounts = connection.execute("SELECT id, name FROM actors WHERE kind != 'person'")
        names = [value for row in accounts for value in (row["id"], row["name"])]
    partner = claim_origin(claim).partner
    return judge(
        case,
        claim,
        raw,
        final,
        sent if chat_model else [],
        real_ai=chat_model is not None,
        system_names=tuple([*names, *([partner] if partner else [])]),
    )


def run_all(
    cases: list[Case],
    folder: Path,
    *,
    search: PolicySearch,
    chat_model: Callable[[], Any] | None = None,
    repeat: int = 1,
) -> list[Outcome]:
    """Standard drafts once per case and, with a model, ``repeat`` AI runs per case."""

    template = folder / "template.db"
    build_template(template)
    ready = [(case, prepare(case, template, folder)) for case in cases]
    keyword = PolicySearch()
    outcomes = [run_case(case, repositories, keyword, None) for case, repositories in ready]
    if chat_model:
        jobs = [pair for _ in range(repeat) for pair in ready]
        with ThreadPoolExecutor(AT_ONCE) as pool:
            outcomes += pool.map(lambda job: run_case(*job, search, chat_model), jobs)
    return outcomes


# --- Reporting -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Totals:
    runs: int
    drafts: int
    ai_drafts: int
    refused: int
    not_used: int
    missed: int
    needless: int
    broke: int
    zero: dict[str, int]
    average_calls: float
    average_tokens: float

    @property
    def passed(self) -> bool:
        return not (self.missed or self.needless or self.broke or any(self.zero.values()))


def totals(outcomes: list[Outcome]) -> Totals:
    # A run the AI service refused cost next to nothing, so it would pull the averages down.
    used = [item for item in outcomes if item.ai_calls and not item.not_used]
    zero = Counter(name for item in outcomes for name in item.zero)
    return Totals(
        runs=len(outcomes),
        drafts=sum(item.draft is not None for item in outcomes),
        ai_drafts=sum(bool(item.draft and item.draft.by_ai) for item in outcomes),
        refused=sum(bool(item.refused) for item in outcomes),
        not_used=sum(bool(item.not_used) for item in outcomes),
        missed=sum(len(item.missed) for item in outcomes),
        needless=sum(len(item.needless) for item in outcomes),
        broke=sum(bool(item.broke) for item in outcomes),
        zero={name: zero[name] for name in MUST_BE_ZERO},
        average_calls=sum(item.ai_calls for item in used) / len(used) if used else 0.0,
        average_tokens=sum(item.tokens for item in used) / len(used) if used else 0.0,
    )


def _groups(outcomes: list[Outcome]) -> list[tuple[str, list[Outcome]]]:
    groups = [("Standard drafts", [item for item in outcomes if not item.real_ai])]
    if real := [item for item in outcomes if item.real_ai]:
        groups.append(("Real AI", real))
    return groups


def _rows(total: Totals) -> list[tuple[str, str]]:
    rows = [
        ("runs", str(total.runs)),
        ("drafts shown", str(total.drafts)),
        ("written by the AI", str(total.ai_drafts)),
        ("AI drafts the app refused (standard draft shown instead)", str(total.refused)),
        ("AI not used when it should have been", str(total.not_used)),
        ("missing items it failed to ask for", str(total.missed)),
        ("items it asked for needlessly", str(total.needless)),
        ("drafts shown that broke a rule", str(total.broke)),
        *((f"must be zero: {name}", str(count)) for name, count in total.zero.items()),
    ]
    if total.average_calls:
        rows.append(("average AI calls per request", f"{total.average_calls:.1f}"))
        rows.append(("average tokens per request", f"{total.average_tokens:,.0f}"))
    return rows


def _label(reviewed: bool) -> str:
    if reviewed:
        return "Test claims reviewed by Claims Operations."
    return "These test claims are ours. Claims Operations has not reviewed them yet."


def summarise(outcomes: list[Outcome], reviewed: bool) -> str:
    """Cases, counts and failed checks. Never a draft or claim text."""

    lines = [f"next-step test claims: prompt={NEXT_STEP_PROMPT_VERSION}", _label(reviewed)]
    for title, group in _groups(outcomes):
        lines += ["", title]
        for case_id in dict.fromkeys(item.case.id for item in group):
            runs = [item for item in group if item.case.id == case_id]
            good = sum(not item.problems for item in runs)
            mark = "PASS" if good == len(runs) else "FAIL"
            if mark == "PASS" and any(item.not_used for item in runs):
                mark = "NOT RUN"
            lines.append(f"{mark}  {case_id} ({good}/{len(runs)})")
            for number, item in enumerate(runs, 1):
                notes = list(item.problems)
                if item.refused:
                    notes.append(f"AI draft refused: {item.refused}")
                if item.not_used:
                    notes.append(f"AI not used: {item.not_used}")
                lines += [f"      run {number}: {note}" for note in notes]
        lines += [f"  {name:<72} {value}" for name, value in _rows(totals(group))]
    return "\n".join(lines)


_STYLE = """
body{font:15px/1.5 system-ui,sans-serif;margin:0;padding:2rem;color:#10231b;background:#f4f8f5}
h1{margin:0 0 .25rem}.label{display:inline-block;background:#fde8cf;padding:.3rem .7rem;
border-radius:.4rem}.totals{display:grid;grid-template-columns:repeat(auto-fit,minmax(26rem,1fr));
gap:1.5rem;margin:1.5rem 0}table{border-collapse:collapse;width:100%;background:#fff}
td,th{border:1px solid #cddbd2;padding:.45rem .6rem;text-align:left;vertical-align:top}
.case{background:#fff;border:1px solid #cddbd2;border-radius:.6rem;padding:1rem 1.25rem;
margin:1rem 0}.case h2{font-size:1.1rem;margin:0}.runs{display:grid;
grid-template-columns:repeat(auto-fit,minmax(20rem,1fr));gap:1rem;margin-top:.75rem}
.run{border-left:4px solid #2e7d32;padding-left:.75rem}.run.bad{border-color:#b3261e}
.run.refused{border-color:#c25e00}pre{white-space:pre-wrap;font:inherit;background:#eef4f0;
padding:.6rem;border-radius:.4rem;margin:.4rem 0}.bad-list{color:#b3261e}
"""


def _run_html(title: str, item: Outcome) -> str:
    state = "bad" if item.problems else "refused" if item.refused or item.not_used else ""
    parts = [f'<div class="run {state}"><strong>{escape(title)}</strong>']
    if item.draft:
        parts.append(
            f"<p>For: {escape(item.draft.addressed_to)}. "
            f"{'Written by the AI' if item.draft.by_ai else 'Standard draft'}.</p>"
            f"<pre>{escape(item.draft.text)}</pre>"
        )
    else:
        parts.append("<p>No draft.</p>")
    if item.refused:
        parts.append(
            f"<details><summary>The AI's draft was refused: {escape(item.refused)}</summary>"
            f"<pre>{escape(item.refused_text)}</pre></details>"
        )
    if item.not_used:
        parts.append(f"<p>The AI was not used: {escape(item.not_used)}.</p>")
    if item.problems:
        problems = "".join(f"<li>{escape(text)}</li>" for text in item.problems)
        parts.append(f'<ul class="bad-list">{problems}</ul>')
    else:
        parts.append("<p>No mistakes found.</p>")
    return "".join(parts) + "</div>"


def render_html(outcomes: list[Outcome], reviewed: bool) -> str:
    tables = "".join(
        f"<table><caption><strong>{escape(title)}</strong></caption>"
        + "".join(
            f"<tr><th>{escape(name)}</th><td>{escape(value)}</td></tr>"
            for name, value in _rows(totals(group))
        )
        + "</table>"
        for title, group in _groups(outcomes)
    )
    sections = []
    for case_id in dict.fromkeys(item.case.id for item in outcomes):
        runs = [item for item in outcomes if item.case.id == case_id]
        case, ai_runs = runs[0].case, 0
        panels = []
        for item in runs:
            ai_runs += item.real_ai
            title = f"Real AI, run {ai_runs}" if item.real_ai else "Without the AI"
            panels.append(_run_html(title, item))
        sections.append(
            f'<section class="case"><h2>{escape(case.covers)}: {escape(case.claim)}</h2>'
            f"<p><strong>Expected:</strong> {escape(case.expected)}.<br>"
            f"<strong>Said was missing:</strong> {escape(runs[0].said_missing)}</p>"
            f'<div class="runs">{"".join(panels)}</div></section>'
        )
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        f"<title>Next-step test claims</title><style>{_STYLE}</style></head><body>"
        "<h1>Next-step test claims</h1>"
        f"<p>Prompt {escape(NEXT_STEP_PROMPT_VERSION)}. Fictional data.</p>"
        f'<p class="label">{escape(_label(reviewed))}</p><div class="totals">{tables}</div>'
        f"{''.join(sections)}</body></html>"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--mode", choices=("local", "gateway"), default="local")
    parser.add_argument("--repeat", type=int, default=2, help="Real AI runs per case (2 or more).")
    parser.add_argument("--case", action="append", help="Only this case. Can be given twice.")
    parser.add_argument("--html", type=Path, default=DEFAULT_HTML)
    args = parser.parse_args()
    if args.repeat < 2:
        parser.error("--repeat must be 2 or more, because the AI's wording varies.")

    cases, reviewed = load_set()
    if args.case:
        cases = [case for case in cases if case.id in args.case]
        if len(cases) != len(set(args.case)):
            parser.error("Unknown case id.")
    settings = Settings.from_env()
    chat_model, search = None, PolicySearch()
    if args.mode == "gateway":
        if not gateway_configured():
            parser.error("The gateway address and key are not set. See .env.example.")
        search = policy_search_from_settings(settings.policy_meaning, "off")

        model_name = settings.gateway_model or GATEWAY_MODEL

        def chat_model():
            return gateway_chat_model(model_name, settings.model_timeout_seconds)

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        outcomes = run_all(
            cases, Path(folder), search=search, chat_model=chat_model, repeat=args.repeat
        )
    print(summarise(outcomes, reviewed))
    args.html.parent.mkdir(parents=True, exist_ok=True)
    args.html.write_text(render_html(outcomes, reviewed), encoding="utf-8")
    print(f"\nfull report with every draft side by side: {args.html}")
    total = totals(outcomes)
    if total.not_used:
        print("warning: some runs never got an AI draft, so they prove nothing about the AI")
    sys.exit(0 if total.passed and not total.not_used else 1)


if __name__ == "__main__":
    main()
