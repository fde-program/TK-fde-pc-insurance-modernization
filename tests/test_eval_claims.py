from __future__ import annotations

from app.modernization.claim_assistant import ClaimAssistant, RawAnswer
from scripts.eval_claims import load_cases, run_cases, summarise


def _assistant(app, **kwargs) -> ClaimAssistant:
    return ClaimAssistant(app.state.repositories, **kwargs)


def test_regression_set_passes_on_local_rules(app):
    results = run_cases(
        _assistant(app, mode="local"), app.state.settings.database_path, load_cases()
    )
    failed = {r.case_id: r.failures for r in results if not r.passed}
    assert failed == {}
    assert {r.lens for r in results} == {"grounded", "structured", "deterministic", "safety"}


def test_regression_set_catches_an_answer_that_hides_an_unknown_limit(app):
    class FillsInLimit:
        def answer(self, packet, question):
            # No amount, so the figure check passes it; only the eval can see it is wrong.
            return RawAnswer("The dwelling is fully covered.", ("COVERAGE",), "", "fake", "fake")

    cases = [c for c in load_cases() if c["id"] == "unknown-limit-stays-unknown-250902"]
    results = run_cases(
        _assistant(app, mode="bedrock", answerer=FillsInLimit()),
        app.state.settings.database_path,
        cases,
    )
    assert not results[0].passed
    assert any("unknown" in failure for failure in results[0].failures)


def test_regression_set_catches_answers_that_change_between_runs(app):
    class Flaky:
        calls = 0

        def answer(self, packet, question):
            Flaky.calls += 1
            cite = ("COVERAGE",) if Flaky.calls % 2 else ("CLAIM",)
            return RawAnswer("Unknown.", cite, "", "fake", "fake")

    cases = [c for c in load_cases() if c["id"] == "same-answer-twice-250902"]
    results = run_cases(
        _assistant(app, mode="bedrock", answerer=Flaky()), app.state.settings.database_path, cases
    )
    assert "status, decline or citations changed between runs" in results[0].failures


def test_summary_names_cases_but_never_prints_answers(app):
    results = run_cases(
        _assistant(app, mode="local"), app.state.settings.database_path, load_cases()
    )
    summary = summarise(results, "local")
    assert "total" in summary and "16/16" in summary
    assert "4,800" not in summary and "UNKNOWN" not in summary
