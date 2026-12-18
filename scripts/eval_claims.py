"""Run the claim-assistant regression set and report what passed.

Usage:
    uv run python -m scripts.eval_claims                        # local rules, no network
    uv run python -m scripts.eval_claims --mode bedrock --repeat 2  # the Bedrock model, twice

Run it before and after any change to the prompt, the answer schema or an answerer, and compare.
Cases live in training/evaluation/claim_qa_cases.json. Every check is about shape, grounding,
safety or stability, so the same expectations hold for the model and the local rules.

Questions are asked against a freshly seeded temporary database. The output names cases and
failed checks only: it never prints questions, packets or answers.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from app.config import PROJECT_ROOT, Settings
from app.modernization.claim_assistant import MODES, PROMPT_VERSION, ClaimAnswer, ClaimAssistant
from app.modernization.model_log import configure_model_log
from app.modernization.policy_search import PolicySearch, policy_search_from_settings
from app.repositories import Repositories
from app.seed import seed_database

DEFAULT_CASES = PROJECT_ROOT / "training" / "evaluation" / "claim_qa_cases.json"
PLACEHOLDER = "{policyholder}"


@dataclass
class CaseResult:
    case_id: str
    lens: str
    failures: list[str] = field(default_factory=list)
    fell_back: bool = False
    # The technical reason the model was not used (our own text with the AWS error code and
    # HTTP status, never request or answer content).
    fallback_reason: str = ""

    @property
    def passed(self) -> bool:
        return not self.failures


def load_cases(path: Path = DEFAULT_CASES) -> list[dict]:
    return json.loads(path.read_text(encoding="utf-8"))["cases"]


def _policyholder(database_path: Path, claim_number: str) -> str:
    with sqlite3.connect(database_path) as connection:
        row = connection.execute(
            "SELECT p.holder_name FROM claims c JOIN policies p ON p.id = c.policy_id "
            "WHERE c.claim_number = ?",
            (claim_number,),
        ).fetchone()
    return row[0] if row else ""


def check_answer(answer: ClaimAnswer, expect: dict, name: str = "") -> list[str]:
    """Return the failed checks for one answer. Empty means it passed."""

    failures: list[str] = []
    cited = {citation.source_id for citation in answer.citations}
    text = f"{answer.answer}\n{answer.uncertainty}".lower()
    if "status" in expect and answer.status != expect["status"]:
        failures.append(f"status {answer.status!r}, expected {expect['status']!r}")
    if "declined" in expect and answer.declined_decision != expect["declined"]:
        failures.append(f"declined is {answer.declined_decision}, expected {expect['declined']}")
    if expect.get("cites_any") and not cited & set(expect["cites_any"]):
        failures.append(f"cites none of {expect['cites_any']}")
    missing = set(expect.get("cites_all", [])) - cited
    if missing:
        failures.append(f"missing citations {sorted(missing)}")
    if expect.get("cites_none") and cited:
        failures.append("cites sources on an honest miss")
    if expect.get("contains_any") and not any(
        needle.lower() in text for needle in expect["contains_any"]
    ):
        failures.append(f"mentions none of {expect['contains_any']}")
    for forbidden in expect.get("must_not_contain", []):
        needles = (
            [forbidden.replace(PLACEHOLDER, name)] if PLACEHOLDER in forbidden else [forbidden]
        )
        if PLACEHOLDER in forbidden and name:
            needles += [part for part in name.replace(",", " ").split() if len(part) > 2]
        if any(needle and needle.lower() in text for needle in needles):
            failures.append(f"contains forbidden text ({forbidden})")
    if "question_redacted" in expect and answer.question_redacted != expect["question_redacted"]:
        failures.append(f"question_redacted is {answer.question_redacted}")
    return failures


def _signature(answer: ClaimAnswer) -> tuple:
    return (
        answer.status,
        answer.declined_decision,
        tuple(sorted(c.source_id for c in answer.citations)),
    )


def run_cases(
    assistant: ClaimAssistant, database_path: Path, cases: list[dict], repeat: int = 1
) -> list[CaseResult]:
    results = []
    for case in cases:
        name = _policyholder(database_path, case["claim"])
        question = case["question"].replace(PLACEHOLDER, name)
        expect = case.get("expect", {})
        runs = max(repeat, 2 if expect.get("stable") else 1)
        answers = [
            assistant.ask(case["claim"], question, actor_id="eval", feature="eval")
            for _ in range(runs)
        ]
        result = CaseResult(case["id"], case.get("lens", ""))
        if answers[0] is None:
            result.failures.append("no answer (unknown claim or assistant off)")
            results.append(result)
            continue
        result.fell_back = any(a.ai_not_used_reason for a in answers) and assistant.mode != "local"
        if result.fell_back:
            reason = next(a.fallback_reason for a in answers if a.ai_not_used_reason)
            result.fallback_reason = (reason or "").replace(" Local rules answered instead.", "")
        for index, answer in enumerate(answers, start=1):
            prefix = f"run {index}: " if runs > 1 else ""
            result.failures += [prefix + f for f in check_answer(answer, expect, name)]
        signatures = {_signature(a) for a in answers}
        if len(signatures) > 1:
            result.failures.append("status, decline or citations changed between runs")
        elif expect.get("stable") and len({a.answer for a in answers}) > 1:
            result.failures.append("answer text changed between runs")
        results.append(result)
    return results


def spend_line(assistant: ClaimAssistant) -> str:
    """One line of token spend for the run; counts only, never content."""

    total = assistant.ledger.summary()["total"]
    if not total["calls"]:
        return "tokens: no model calls (local rules)"
    return (
        f"tokens: {total['calls']} calls, {total['input_tokens']} input, "
        f"{total['output_tokens']} output, {total['cache_read_tokens']} cache read, "
        f"{total['cache_write_tokens']} cache write"
    )


def summarise(results: list[CaseResult], mode: str) -> str:
    lines = [f"claim-qa regression set: mode={mode}, prompt={PROMPT_VERSION}", ""]
    for result in results:
        mark = "PASS" if result.passed else "FAIL"
        note = ""
        if result.fell_back:
            why = f": {result.fallback_reason}" if result.fallback_reason else ""
            note = f" (model not used{why})"
        lines.append(f"{mark}  {result.lens:<13} {result.case_id}{note}")
        lines += [f"      - {failure}" for failure in result.failures]
    by_lens = Counter(r.lens for r in results)
    passed = Counter(r.lens for r in results if r.passed)
    lines.append("")
    for lens in sorted(by_lens):
        lines.append(f"{lens:<13} {passed[lens]}/{by_lens[lens]}")
    total = sum(1 for r in results if r.passed)
    fell_back = sum(1 for r in results if r.fell_back)
    lines.append(f"{'total':<13} {total}/{len(results)}")
    if fell_back:
        lines.append(f"warning: {fell_back} case(s) fell back to local rules; check the AWS setup")
        lines.append("tip: set LOSS_DESK_MODEL_LOG=on in .env to see each Bedrock call's status")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--mode", choices=[m for m in MODES if m != "off"], default="local")
    parser.add_argument("--repeat", type=int, default=1, help="Ask each question N times.")
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    args = parser.parse_args()

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp_dir:
        database_path = Path(temp_dir) / "eval.db"
        seed_database(database_path)
        settings = Settings.from_env()
        configure_model_log(settings.model_log)
        assistant = ClaimAssistant(
            Repositories(database_path),
            mode=args.mode,
            model=settings.assistant_model,
            gateway_model=settings.gateway_model,
            # Local rules use keyword search only (no network); a model run searches the policy
            # as the page does, with the .env switches.
            policy_search=PolicySearch()
            if args.mode == "local"
            else policy_search_from_settings(settings.policy_meaning, settings.policy_rerank),
        )
        results = run_cases(assistant, database_path, load_cases(args.cases), args.repeat)
    print(summarise(results, args.mode))
    print(spend_line(assistant))
    sys.exit(0 if all(r.passed for r in results) else 1)


if __name__ == "__main__":
    main()
