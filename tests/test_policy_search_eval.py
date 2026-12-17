"""Our own test questions for policy search, with every miss shown (Week 2: W2-07)."""

from __future__ import annotations

import sqlite3
from datetime import date

import pytest

from app.modernization.policy_search import PolicySearch, SearchHit
from app.seed import seed_database
from scripts import eval_policy_search as evaluation

SEARCH = PolicySearch()
PASSAGES = evaluation.all_passages(SEARCH)
RAW = evaluation.load_set()
SEEDED_CLAIMS = {
    "JVM-CL-250871",
    "JVM-CL-250902",
    "JVM-CL-260014",
    "JVM-CL-260015",
    "JVM-CL-260016",
}
REQUIRED_COVERS = {
    "seeded-claim",
    "amendment-before",
    "amendment-after",
    "form-07-19",
    "state-endorsement",
    "endorsement",
    "no-answer",
    "shared-wording",
}


@pytest.fixture(scope="module")
def database(tmp_path_factory):
    path = tmp_path_factory.mktemp("eval") / "eval.db"
    seed_database(path)
    return path


@pytest.fixture(scope="module")
def cases(database):
    return evaluation.build_cases(RAW["cases"], evaluation.claim_policies(database))


def _case(cases, case_id):
    return next(case for case in cases if case.case_id == case_id)


def _hit(passage_id: str, score: float = 1.0) -> SearchHit:
    return SearchHit(PASSAGES[passage_id], score, frozenset())


# --- The question set is well-formed ------------------------------------------------------------


def test_the_set_is_well_formed_and_every_expected_passage_exists(cases):
    assert evaluation.case_set_problems(cases, PASSAGES) == []
    assert 30 <= len(cases) <= 40


def test_the_set_covers_every_seeded_claim_and_every_kind_of_case(cases):
    assert {case.claim for case in cases if case.claim} == SEEDED_CLAIMS
    covered = {tag for case in cases for tag in case.covers}
    assert REQUIRED_COVERS <= covered


def test_every_case_names_its_expected_passages_and_some_name_what_must_never_return(cases):
    for case in cases:
        assert case.wants_nothing == ("no-answer" in case.covers), case.case_id
    assert any(case.must_not for case in cases)


def test_questions_are_asked_in_both_callers_and_policy_words(cases):
    pairs = [case for case in cases if case.pair]
    assert sum(case.words == "caller" for case in pairs) >= 5
    assert sum(case.words == "policy" for case in pairs) >= 5


def test_amendments_are_asked_before_and_after_their_effective_date(cases):
    for policy in ("JVM-HO-61247", "JVM-HO-49333"):
        mine = [case for case in cases if case.policy == policy]
        before = [case for case in mine if "amendment-before" in case.covers]
        after = [case for case in mine if "amendment-after" in case.covers]
        assert before and after
        assert {case.question for case in before} == {case.question for case in after}
        assert all(case.document.endswith("-A1") for case in after)
        assert not any(case.document.endswith("-A1") for case in before)


def test_no_question_holds_a_name_address_or_legacy_reference(database):
    with sqlite3.connect(database) as connection:
        rows = connection.execute("SELECT holder_name, property_address FROM policies").fetchall()
    sensitive = {value for row in rows for value in row}
    sensitive |= {address.split(",")[0] for _, address in rows}
    sensitive |= {
        part for name, _ in rows for part in name.replace(",", " ").split() if len(part) > 3
    }
    for item in RAW["cases"]:
        text = f"{item['question']} {item.get('note', '')}"
        assert "AS400" not in text
        for value in sensitive:
            assert value.lower() not in text.lower(), item["id"]


def test_mistakes_in_the_set_are_caught(cases):
    good = _case(cases, "260014-tree-garage-caller")
    broken = [
        good.__class__(**{**_fields(good), "case_id": "a", "expect": ("JVM-DOC-NOPE#x",)}),
        good.__class__(
            **{
                **_fields(good),
                "case_id": "b",
                "expect": ("JVM-DOC-HO-19307-2025#section-i-perils-insured-against",),
            }
        ),
        good.__class__(**{**_fields(good), "case_id": "c", "document": "JVM-DOC-HO-20481-2026-A1"}),
        good.__class__(**{**_fields(good), "case_id": "d", "pair": "nobody"}),
        good.__class__(**{**_fields(good), "case_id": "d", "words": "lawyer"}),
    ]
    problems = "\n".join(evaluation.case_set_problems(broken, PASSAGES))
    assert "a: no passage JVM-DOC-NOPE#x" in problems
    assert "b: JVM-DOC-HO-19307-2025#section-i-perils-insured-against is not in" in problems
    assert "c: document in force is JVM-DOC-HO-20481-2026, not" in problems
    assert "d: pair nobody does not point back" in problems
    assert "duplicate id d" in problems
    assert "words must be" in problems


def _fields(case) -> dict:
    return {name: getattr(case, name) for name in case.__slots__}


# --- Judging one result -------------------------------------------------------------------------


KEYWORD = evaluation.Method("keyword", lambda *_: ())


def test_judging_found_first_top_three_wrong_and_missing(cases):
    case = _case(cases, "260014-tree-garage-policy")
    right = "JVM-DOC-HO-20481-2026#section-i-perils-insured-against"
    other = "JVM-DOC-HO-20481-2026#section-i-conditions"
    third = "JVM-DOC-HO-20481-2026#agreement"
    fourth = "JVM-DOC-HO-20481-2026#section-i-exclusions"
    assert evaluation.judge(case, KEYWORD, (_hit(right),)).verdict == evaluation.FOUND_FIRST
    second = evaluation.judge(case, KEYWORD, (_hit(other), _hit(right)))
    assert second.verdict == evaluation.FOUND_TOP and second.right
    assert second.strong_but_wrong, "a wrong first result counts as strong until W2-05"
    late = evaluation.judge(case, KEYWORD, (_hit(other), _hit(third), _hit(fourth), _hit(right)))
    assert late.verdict == evaluation.WRONG and not late.right
    assert evaluation.judge(case, KEYWORD, ()).verdict == evaluation.MISSING


def test_judging_a_question_whose_honest_answer_is_nothing(cases):
    case = _case(cases, "260014-drain-backup-none")
    assert evaluation.judge(case, KEYWORD, ()).verdict == evaluation.HONEST_NOTHING
    loose = evaluation.judge(case, KEYWORD, (_hit("JVM-DOC-HO-20481-2026#section-i-exclusions"),))
    assert loose.verdict == evaluation.NOT_NOTHING and loose.strong_but_wrong


def test_judging_flags_wrong_documents_and_passages_that_must_never_return(cases):
    case = _case(cases, "250871-roof-payout-caller")
    later = "JVM-DOC-HO-20481-2026#section-i-conditions"
    outcome = evaluation.judge(case, KEYWORD, (_hit(later),))
    assert outcome.wrong_documents == (later,)
    assert outcome.forbidden == (later,)


def test_once_levels_exist_only_strong_wrong_results_are_strong_but_wrong(cases):
    case = _case(cases, "260014-tree-garage-policy")
    wrong = (_hit("JVM-DOC-HO-20481-2026#agreement", score=0.2),)
    weak = evaluation.Method("keyword", lambda *_: (), strength=lambda hit: "weak")
    strong = evaluation.Method("keyword", lambda *_: (), strength=lambda hit: "strong")
    assert not evaluation.judge(case, weak, wrong).strong_but_wrong
    assert evaluation.judge(case, strong, wrong).strong_but_wrong


# --- The keyword run ----------------------------------------------------------------------------


@pytest.fixture(scope="module")
def report(cases, database):
    methods = [evaluation.keyword_method(SEARCH)]
    return evaluation.Report(
        name=RAW["name"],
        version=RAW["version"],
        reviewed=False,
        methods=methods,
        outcomes=evaluation.run(cases, methods),
        passages=PASSAGES,
        evidence=evaluation.run_evidence_cases(database),
        not_run=["meaning-based and combined search (W2-02)"],
    )


def test_keyword_search_never_returns_another_document_or_a_forbidden_passage(report):
    for outcome in report.outcomes["keyword"]:
        assert not outcome.wrong_documents, outcome.case.case_id
        assert not outcome.forbidden, outcome.case.case_id
        for hit in outcome.hits:
            assert hit.passage.doc_id == outcome.case.document


def test_keyword_search_finds_the_later_wording_only_after_the_amendment(report):
    verdicts = {o.case.case_id: o for o in report.outcomes["keyword"]}
    for case_id in ("61247-drain-after-amendment", "49333-sewage-after-amendment"):
        assert verdicts[case_id].verdict == evaluation.FOUND_FIRST
    for case_id in ("61247-drain-before-amendment", "49333-sewage-before-amendment"):
        returned = [h.passage.form_number for h in verdicts[case_id].hits]
        assert "JV-HO 208 (01/24)" not in returned


def test_the_contractors_evidence_cases_run_as_evidence_tests(report):
    assert [item.case_id for item in report.evidence] == ["rag-001", "rag-002", "rag-003"]
    assert all(item.claim.startswith("JVM-CL-") for item in report.evidence)


def test_totals_count_every_kind_of_result(report):
    numbers = evaluation.totals(report.outcomes["keyword"])
    answered = sum(not o.case.wants_nothing for o in report.outcomes["keyword"])
    assert numbers["found first"].endswith(f"/{answered}")
    assert numbers["honest 'nothing found'"].endswith("/5")
    assert numbers["wrong document (must be 0)"] == "0"
    assert numbers["must-never-return came back (must be 0)"] == "0"
    strong = sum(o.strong_but_wrong for o in report.outcomes["keyword"])
    assert numbers["marked strong, but wrong"] == str(strong)


def test_terminal_summary_lists_every_question_then_the_strong_but_wrong_then_totals(report):
    text = evaluation.summarise(report)
    assert text.index("NOT YET REVIEWED") < text.index("== keyword search ==")
    for outcome in report.outcomes["keyword"]:
        assert outcome.case.case_id in text
    assert text.index("Marked strong, but wrong") < text.index("Totals:")
    assert text.index("260014-tree-garage-caller") < text.index("Totals:")
    assert "levels: not set yet (W2-05)" in text
    assert "evidence tests" in text and "not run: meaning-based" in text
    assert "\u00b7" not in text


def test_the_html_report_puts_every_miss_side_by_side_quoted_word_for_word(report, cases):
    page = evaluation.render_html(report, cases)
    assert "Not yet reviewed by the Policy Library" in page
    misses = [o for o in report.outcomes["keyword"] if not o.right]
    assert misses
    assert page.count("Should have come back") == len(misses)
    assert page.count("Came back first") == len(misses)
    for outcome in misses:
        for passage_id in outcome.case.expect:
            passage = PASSAGES[passage_id]
            assert passage.label in page
            assert passage_id in page
    assert page.index("Marked strong, but wrong") < page.index("Totals")
    assert page.rindex('class="case') < page.index("Marked strong, but wrong")


def test_the_html_report_escapes_question_text(report, cases):
    case = cases[0]
    hostile = case.__class__(**{**_fields(case), "question": "<script>alert(1)</script>"})
    outcome = evaluation.judge(hostile, KEYWORD, ())
    page = evaluation.render_html(
        evaluation.Report("set", 1, False, [KEYWORD], {"keyword": [outcome]}, PASSAGES),
        [hostile],
    )
    assert "<script>alert" not in page
    assert "&lt;script&gt;" in page


def test_the_command_runs_offline_and_writes_the_report(tmp_path, monkeypatch, capsys):
    out = tmp_path / "report.html"
    monkeypatch.setattr("sys.argv", ["eval_policy_search", "--html", str(out)])
    with pytest.raises(SystemExit) as exit_info:
        evaluation.main()
    assert exit_info.value.code == 0
    printed = capsys.readouterr().out
    assert "found first" in printed and "wrong document (must be 0)" in printed
    assert out.read_text(encoding="utf-8").startswith("<!doctype html>")


def test_a_loss_date_outside_every_term_is_reported_as_a_set_mistake(cases):
    case = _case(cases, "61247-drain-after-amendment")
    moved = case.__class__(**{**_fields(case), "loss_date": date(2020, 1, 1)})
    assert evaluation.case_set_problems([moved], PASSAGES) == [
        "61247-drain-after-amendment: document in force is none, not JVM-DOC-HO-61247-2026-A1"
    ]
