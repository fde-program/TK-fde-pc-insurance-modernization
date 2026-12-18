"""Strong and weak match levels for policy search (Week 2, W2-05, ADR 0008).

Every result is checked against two levels for the method that produced it:

- the *show* level: a result below it is not shown at all. If nothing is left, the page says
  "No passage in this policy matches your search" and lists the policy's forms;
- the *strong* level: a result at or above it is marked "Strong match", anything between the
  two is a "Weak match" that tells the adjuster it may not answer the question.

A level is met by either measure that has one: the passage's similarity to the search (search
by meaning) or its BM25 keyword score. ``None`` means that measure is not used.

The numbers are not chosen by eye. They come from our own test questions with the rules in
``CHOICE_RULES``: ``uv run python -m scripts.eval_policy_search --mode titan --rerank`` tries
every candidate level, prints which ones the rules pick, and warns when the numbers below
differ. The report shows the whole table. Change a number only by re-running that and copying
what it picked.

With re-ranking on, Claude Haiku has already left out the passages it judged do not answer the
search; those are never shown, and the remaining ones are marked with the re-ranked levels.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

STRONG = "strong"
WEAK = "weak"

WEAK_NOTE = "This may not answer your question. Check the other results or the full policy."

CHOICE_RULES = (
    "Show level: of the levels that hide at most 3 of the right answers the method would "
    "otherwise show, the one with the most honest 'nothing found', then the most right answers "
    "still shown, then the stricter level.",
    "Strong level: the lowest level, never below the show level, at which at most 1 in 10 "
    "first results marked strong is wrong, with at least one right first result still marked "
    "strong. If no level manages that, nothing is marked strong.",
)

MAX_RIGHT_HIDDEN = 3
MAX_STRONG_WRONG_SHARE = 0.10


class Scored(Protocol):
    similarity: float | None
    keyword_score: float | None


@dataclass(frozen=True, slots=True)
class Levels:
    method: str
    show_similarity: float | None = None
    show_keyword: float | None = None
    strong_similarity: float | None = None
    strong_keyword: float | None = None

    def shown(self, hit: Scored) -> bool:
        if self.show_similarity is None and self.show_keyword is None:
            return True
        return _meets(hit, self.show_similarity, self.show_keyword)

    def strength(self, hit: Scored) -> str:
        if self.strong_similarity is None and self.strong_keyword is None:
            return WEAK
        return STRONG if _meets(hit, self.strong_similarity, self.strong_keyword) else WEAK

    def describe(self) -> str:
        return (
            f"shown if {_describe(self.show_similarity, self.show_keyword) or 'always'}; "
            f"strong if {_describe(self.strong_similarity, self.strong_keyword) or 'never'}"
        )


def _meets(hit: Scored, similarity: float | None, keyword: float | None) -> bool:
    if similarity is not None and hit.similarity is not None and hit.similarity >= similarity:
        return True
    return keyword is not None and (hit.keyword_score or 0.0) >= keyword


def _describe(similarity: float | None, keyword: float | None) -> str:
    parts = []
    if similarity is not None:
        parts.append(f"meaning similarity >= {similarity:g}")
    if keyword is not None:
        parts.append(f"keyword score >= {keyword:g}")
    return " or ".join(parts)


# Picked from the test questions (policy-search-cases v1, 40 questions) on 12/17 by
# ``scripts.eval_policy_search --mode titan --rerank`` with ``CHOICE_RULES``. With them, on those
# questions: keyword shows the right answer for 25/35 and finds nothing for 4/5 no-answer
# questions; meaning and combined show it for 34/35 and 1/5; re-ranked 35/35 and 2/5.
# Keys are the method that produced the results.
LEVELS: dict[str, Levels] = {
    "keyword": Levels("keyword", show_keyword=1.5, strong_keyword=3.5),
    "meaning": Levels("meaning", show_similarity=0.075, strong_similarity=0.4),
    "combined": Levels("combined", show_similarity=0.075, strong_similarity=0.425),
    # Haiku has already left out what does not answer, so no show level is needed.
    "reranked": Levels("reranked", strong_similarity=0.05),
}


def levels_for(method: str, reranked: bool = False) -> Levels:
    return LEVELS["reranked" if reranked else method]
