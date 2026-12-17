"""Strong and weak matches, and saying when nothing is found (Week 2: W2-05; ADR 0008).

Nothing here calls Titan or Claude: a fake embedder and fake re-rankers stand in for them, and
levels are set per test where the exact numbers matter.
"""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest

from app.modernization import policy_levels, prompts
from app.modernization.policy_levels import LEVELS, WEAK_NOTE, Levels, levels_for
from app.modernization.policy_rerank import ORDER_SCHEMA
from app.modernization.policy_search import COMBINED, KEYWORD, PolicySearch
from tests.conftest import choose_role, csrf_from
from tests.test_policy_meaning import HOME, FakeEmbedder, FakeReranker, _search

TREE = "a tree branch fell on the roof"


def _hit(similarity=None, keyword=None):
    return SimpleNamespace(similarity=similarity, keyword_score=keyword)


# --- The levels themselves ----------------------------------------------------------------------


def test_a_level_is_met_by_either_measure_it_names():
    levels = Levels("combined", show_similarity=0.2, show_keyword=2.0, strong_similarity=0.4)
    assert levels.shown(_hit(0.25, 0.0))
    assert levels.shown(_hit(0.05, 2.5)), "a strong keyword match is shown on its own"
    assert not levels.shown(_hit(0.1, 1.0))
    assert not levels.shown(_hit(None, None))
    assert levels.strength(_hit(0.45, 0.0)) == "strong"
    assert levels.strength(_hit(0.3, 9.0)) == "weak", "strong is set by meaning only here"


def test_no_show_level_shows_everything_and_no_strong_level_marks_nothing_strong():
    levels = Levels("reranked")
    assert levels.shown(_hit(0.0, 0.0))
    assert levels.strength(_hit(0.99, 99.0)) == "weak"
    assert levels.describe() == "shown if always; strong if never"


def test_every_method_has_levels_and_re_ranked_results_have_their_own():
    assert set(LEVELS) == {"keyword", "meaning", "combined", "reranked"}
    assert levels_for(KEYWORD) is LEVELS["keyword"]
    assert levels_for(COMBINED) is LEVELS["combined"]
    assert levels_for(COMBINED, reranked=True) is LEVELS["reranked"]
    for name, levels in LEVELS.items():
        assert levels.method == name
        assert levels.strong_similarity is not None or levels.strong_keyword is not None


def test_the_rules_for_choosing_levels_are_written_down():
    assert len(policy_levels.CHOICE_RULES) == 2
    assert "at most 3" in policy_levels.CHOICE_RULES[0]
    assert "1 in 10" in policy_levels.CHOICE_RULES[1]
    assert policy_levels.MAX_RIGHT_HIDDEN == 3 and policy_levels.MAX_STRONG_WRONG_SHARE == 0.1


# --- Searching with levels ----------------------------------------------------------------------


def test_results_below_the_show_level_are_not_shown_and_the_rest_are_marked(tmp_path, monkeypatch):
    search = _search(tmp_path, FakeEmbedder())
    every = search.search(*HOME, TREE, apply_levels=False, limit=50).hits
    similarities = sorted({hit.similarity for hit in every}, reverse=True)
    top, second = similarities[0], similarities[1]
    monkeypatch.setitem(
        LEVELS,
        "combined",
        Levels("combined", show_similarity=second, strong_similarity=top),
    )
    result = search.search(*HOME, TREE)
    assert result.status == "ok" and result.hits
    assert all(hit.similarity >= second for hit in result.hits)
    assert {hit.strength for hit in result.hits} <= {"strong", "weak"}
    assert result.hits[0].strength == "strong" and result.hits[0].strength_label == "Strong match"
    weak = [hit for hit in result.hits if hit.strength == "weak"]
    assert all(hit.weak_note == WEAK_NOTE for hit in weak)
    assert result.hits[0].weak_note == ""


def test_when_every_result_is_below_the_show_level_nothing_is_found(tmp_path, monkeypatch):
    monkeypatch.setitem(LEVELS, "combined", Levels("combined", show_similarity=1.01))
    result = _search(tmp_path, FakeEmbedder()).search(*HOME, TREE)
    assert result.status == "no_match" and result.hits == ()
    assert result.document is not None and result.passages, "the forms are still listed"


def test_levels_are_not_applied_only_when_asked_for_the_raw_candidates(tmp_path, monkeypatch):
    monkeypatch.setitem(LEVELS, "combined", Levels("combined", show_similarity=1.01))
    search = _search(tmp_path, FakeEmbedder())
    raw = search.search(*HOME, TREE, apply_levels=False)
    assert raw.hits and all(hit.strength == "" for hit in raw.hits)


def test_keyword_fallback_uses_the_keyword_levels(tmp_path, monkeypatch):
    monkeypatch.setitem(LEVELS, "keyword", Levels("keyword", show_keyword=99.0))
    result = _search(tmp_path, FakeEmbedder(fail=True)).search(*HOME, TREE)
    assert result.method == KEYWORD and result.status == "no_match"
    assert "keyword search only" in result.notices[0]


# --- Re-ranking: what Haiku leaves out is not shown --------------------------------------------


def test_when_the_re_ranker_says_nothing_answers_nothing_is_found(tmp_path):
    search = _search(tmp_path, FakeEmbedder(), FakeReranker(reply=[]))
    result = search.search(*HOME, TREE)
    assert result.reranked and result.status == "no_match" and result.hits == ()


def test_re_ranked_results_are_marked_with_the_re_ranked_levels(tmp_path, monkeypatch):
    monkeypatch.setitem(LEVELS, "reranked", Levels("reranked", strong_similarity=1.01))
    monkeypatch.setitem(LEVELS, "combined", Levels("combined", strong_similarity=0.0))
    reranker = FakeReranker(reply=lambda candidates: [c.short_id for c in candidates[:2]])
    result = _search(tmp_path, FakeEmbedder(), reranker).search(*HOME, TREE)
    assert result.reranked and len(result.hits) == 2
    assert {hit.strength for hit in result.hits} == {"weak"}


def test_the_re_rank_prompt_asks_it_to_leave_out_what_does_not_answer():
    assert prompts.RERANK_PROMPT_VERSION == "policy-rerank/v2"
    assert "Leave out every passage that does not answer" in prompts.RERANK_SYSTEM_PROMPT
    assert "empty list" in prompts.RERANK_SYSTEM_PROMPT
    assert "empty if none does" in ORDER_SCHEMA["properties"]["passage_ids"]["description"]


# --- The page -----------------------------------------------------------------------------------


def _page(client, claim: str, query: str):
    choose_role(client, "eli.brooks")
    page = client.get(f"/claims/{claim}")
    return client.post(
        f"/claims/{claim}/policy-search", data={"query": query, "csrf": csrf_from(page)}
    )


def test_the_page_marks_strong_and_weak_matches_and_explains_weak_ones(client, monkeypatch):
    monkeypatch.setitem(LEVELS, "keyword", Levels("keyword", show_keyword=0.1, strong_keyword=4.0))
    response = _page(client, "JVM-CL-260014", "tree branch garage windstorm")
    assert 'data-strength="strong"' in response.text and "Strong match" in response.text
    assert 'data-strength="weak"' in response.text and "Weak match" in response.text
    assert WEAK_NOTE in response.text
    assert response.text.count("data-weak-note") == response.text.count('data-strength="weak"')


def test_the_tickets_check_an_auto_policy_has_nothing_about_a_flooded_basement(client):
    """W2-05 "How to check": JVM-CL-260015 is an auto policy."""

    response = _page(client, "JVM-CL-260015", "flood damage to the basement")
    assert "No passage in this policy matches your search" in response.text
    assert "This policy's forms and sections" in response.text
    assert "data-passage-id" not in response.text
    assert "No policy document on file" not in response.text


def test_nothing_matches_and_no_document_are_different_messages():
    search = PolicySearch()
    nothing = search.search("JVM-PA-18732", date(2026, 10, 26), "flood damage to the basement")
    missing = search.search("JVM-HO-22118", date(2026, 10, 26), "flood damage to the basement")
    assert nothing.status == "no_match" and nothing.document is not None
    assert missing.status == "no_document" and missing.document is None


@pytest.mark.parametrize("query", ["zeppelin", "flood damage to the basement"])
def test_nothing_found_never_shows_another_policys_wording(client, query):
    response = _page(client, "JVM-CL-260015", query)
    assert "JVM-DOC-HO-" not in response.text


def test_when_re_ranking_finds_nothing_the_note_says_so_not_these_results(app, client, tmp_path):
    app.state.policy_search = _search(tmp_path, FakeEmbedder(), FakeReranker(reply=[]))
    response = _page(client, "JVM-CL-260014", TREE)
    assert "No passage in this policy matches your search" in response.text
    assert "data-reranked-none" in response.text
    assert "found none that answers your search" in response.text
    assert "These results were put in order" not in response.text


def test_when_re_ranking_keeps_results_the_note_says_they_were_put_in_order(app, client, tmp_path):
    reranker = FakeReranker(reply=lambda candidates: [candidates[0].short_id])
    app.state.policy_search = _search(tmp_path, FakeEmbedder(), reranker)
    response = _page(client, "JVM-CL-260014", TREE)
    assert "These results were put in order by Claude Haiku" in response.text
    assert "data-reranked-none" not in response.text
