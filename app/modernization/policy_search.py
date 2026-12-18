"""Search one claim's policy wording, read-only (Week 2, ADR 0008).

Keyword search (BM25) always runs. Search by meaning (Titan embeddings, W2-02) runs when it is
set up, and the two rankings are combined with reciprocal rank fusion. Optional re-ranking by
Claude Haiku can then only reorder the combined top results, and leave out the ones that do not
answer. Whenever meaning or re-ranking is unavailable, the result says so in plain words and
keyword or combined results still come back.

Every result is then checked against the levels for its method (W2-05, ``policy_levels``):
results below the show level are not shown at all, the rest are marked strong or weak. When
nothing is left the status is "no_match", which the page shows as "nothing matches".

A search is always scoped *before* ranking: first the claim's policy, then the document version
in force on the loss date (``policy_documents.document_for_loss``). Only that document's passages
are scored, so a result can never come from another policy or from a later amendment.

Passages are cut from the policy *wording* only, never the declarations page, so names,
addresses and amounts are never indexed. Each passage is labelled form number first, with the
label read from the document's own forms list and headings. Passage text is kept word for word.

Nothing here writes anything or logs search text, passages or results.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date
from functools import cached_property
from pathlib import Path

from app.modernization.policy_documents import (
    POLICY_DOCUMENTS_DIR,
    PolicyDocument,
    document_for_loss,
    later_versions,
    load_documents,
)
from app.modernization.policy_embeddings import (
    EmbeddingUnavailable,
    MeaningIndex,
    meaning_index_from_settings,
    similarity,
)
from app.modernization.policy_levels import WEAK, WEAK_NOTE, levels_for
from app.modernization.policy_rerank import (
    RERANK_TOP,
    Candidate,
    Reranker,
    RerankUnavailable,
    reranker_from_settings,
)

ENDORSEMENTS_HEADING = "Endorsements attached"
ENDORSEMENT_SECTION = "Endorsement"
MAX_QUERY_CHARS = 300

_FORM_RE = re.compile(r"^(?P<number>JV-[A-Z]{2} [A-Z0-9 ]+? \(\d{2}/\d{2}\)) (?P<name>.+)$")
_ENDORSEMENT_RE = re.compile(r"^- \*\*(?P<form>[^*]+?):\*\* (?P<text>.+)$")
_CHANGES_MAIN_FORM_RE = re.compile(r"\bin place of [^.;,]+", re.IGNORECASE)
_PLACEHOLDER_RE = re.compile(r"\[[a-z ]+\]")
_WORD_RE = re.compile(r"[A-Za-z0-9']+")
_PIECE_RE = re.compile(r"[A-Za-z0-9']+|[^A-Za-z0-9']+")
_BOLD_RE = re.compile(r"(\*\*[^*]+\*\*)")
_LIST_PREFIX_RE = re.compile(r"^(?P<prefix>- |\d+\. )")

STOP_WORDS = frozenset(
    """
    the and for with that this from was were are our you your any not but has have had what
    when where which who whom how does did its can will would could should there their they
    them then than into out all also been being about after before because just get got
    """.split()
)

# BM25 parameters: the usual defaults.
_K1 = 1.2
_B = 0.75
# Reciprocal rank fusion constant (the usual default). Both whole rankings are fused, whatever
# ``limit`` asks for, so the page and the test-question report rank the same way.
_RRF_K = 60

KEYWORD = "keyword"
MEANING = "meaning"
COMBINED = "combined"
BOTH = "both"
METHODS = ("auto", KEYWORD, MEANING, COMBINED)
FOUND_BY = {
    KEYWORD: "Found by keyword search",
    MEANING: "Found by meaning",
    BOTH: "Found by keyword and by meaning",
}


class PassageLabelError(ValueError):
    """A passage's label could not be read from its own document."""


def stem(word: str) -> str:
    """A deliberately small suffix stemmer: "branches" -> "branch", "damaged" -> "damag"."""

    word = word.lower().strip("'")
    for suffix in ("ings", "ing", "ed", "es", "s"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            word = word[: -len(suffix)]
            break
    if word.endswith("e") and len(word) > 3:
        word = word[:-1]
    return word


def tokens(text: str) -> list[str]:
    words = (word.lower() for word in _WORD_RE.findall(_PLACEHOLDER_RE.sub(" ", text)))
    return [stem(word) for word in words if len(word) >= 3 and word not in STOP_WORDS]


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")


@dataclass(frozen=True, slots=True)
class PolicyPassage:
    passage_id: str
    doc_id: str
    form: str
    """Form number and name, exactly as in the document's forms list."""
    section: str
    """The section heading for main-form passages, "Endorsement", or "" for a state form."""
    heading: str
    """The document heading this passage sits under."""
    text: str
    """Word for word from the document."""
    note: str = ""
    """Where an endorsement changes the main form: the endorsement's own words, quoted."""

    @property
    def form_number(self) -> str:
        match = _FORM_RE.match(self.form)
        return match["number"] if match else self.form

    @property
    def label(self) -> str:
        return f"{self.form} · {self.section}" if self.section else self.form

    @property
    def anchor(self) -> str:
        """Page anchor for this passage, e.g. ``passage-jvm-doc-ho-20481-2026-agreement``."""

        return f"passage-{_slug(self.passage_id)}"

    @property
    def lines(self) -> tuple[DisplayLine, ...]:
        return display_lines(self.text)


def _form_parts(form: str) -> tuple[str, str]:
    match = _FORM_RE.match(form)
    if not match:
        raise PassageLabelError(f"Unreadable form line: {form!r}")
    return match["number"], match["name"]


def build_passages(document: PolicyDocument) -> tuple[PolicyPassage, ...]:
    """Cut a document's wording into labelled passages.

    One passage per main-form section, one per state amendatory endorsement and one per
    attached endorsement. Raises ``PassageLabelError`` rather than guess a label.
    """

    if not document.policy_form or document.policy_form not in document.forms:
        raise PassageLabelError(f"{document.doc_id}: policy form is not in its forms list")
    by_name = {_form_parts(form)[1].lower(): form for form in document.forms}
    by_number = {_form_parts(form)[0]: form for form in document.forms}
    passages: list[PolicyPassage] = []
    for section in document.sections:
        heading = section.heading
        if heading == ENDORSEMENTS_HEADING:
            for line in section.text.splitlines():
                match = _ENDORSEMENT_RE.match(line.strip())
                if not match:
                    continue
                form = match["form"].strip()
                if form not in document.forms:
                    raise PassageLabelError(f"{document.doc_id}: {form!r} is not in its forms")
                number, _ = _form_parts(form)
                text = match["text"].strip()
                note = _CHANGES_MAIN_FORM_RE.search(text)
                passages.append(
                    PolicyPassage(
                        passage_id=f"{document.doc_id}#{_slug(number)}",
                        doc_id=document.doc_id,
                        form=by_number[number],
                        section=ENDORSEMENT_SECTION,
                        heading=heading,
                        text=text,
                        note=note.group(0) if note else "",
                    )
                )
            continue
        if heading.lower().endswith("amendatory endorsement"):
            form = by_name.get(heading.lower())
            if form is None:
                raise PassageLabelError(f"{document.doc_id}: no form named {heading!r}")
            section_label = ""
        else:
            form = document.policy_form
            section_label = heading
        passages.append(
            PolicyPassage(
                passage_id=section.source_id,
                doc_id=document.doc_id,
                form=form,
                section=section_label,
                heading=heading,
                text=section.text,
            )
        )
    return tuple(passages)


@dataclass(frozen=True, slots=True)
class Segment:
    text: str
    strong: bool = False
    mark: bool = False


@dataclass(frozen=True, slots=True)
class DisplayLine:
    prefix: str
    segments: tuple[Segment, ...]


def display_lines(text: str, terms: frozenset[str] = frozenset()) -> tuple[DisplayLine, ...]:
    """Split passage text into lines for the page, marking words that matched the search.

    Only the Markdown markers (``**`` and the ``- `` bullet) are turned into formatting; every
    word is kept exactly. Highlighting is the only other change.
    """

    lines: list[DisplayLine] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        prefix = ""
        match = _LIST_PREFIX_RE.match(line)
        if match:
            prefix = "•" if match["prefix"] == "- " else match["prefix"].strip()
            line = line[match.end() :]
        segments: list[Segment] = []
        for part in _BOLD_RE.split(line):
            if not part:
                continue
            strong = part.startswith("**") and part.endswith("**") and len(part) > 4
            body = part[2:-2] if strong else part
            for piece in _PIECE_RE.findall(body):
                marked = bool(terms) and _WORD_RE.fullmatch(piece) is not None
                marked = marked and stem(piece) in terms and piece.lower() not in STOP_WORDS
                if segments and segments[-1].strong == strong and segments[-1].mark == marked:
                    last = segments.pop()
                    segments.append(Segment(last.text + piece, strong, marked))
                else:
                    segments.append(Segment(piece, strong, marked))
        lines.append(DisplayLine(prefix, tuple(segments)))
    return tuple(lines)


@dataclass(frozen=True, slots=True)
class SearchHit:
    passage: PolicyPassage
    score: float
    """The score this list was ranked by: BM25, similarity, or the fused score."""
    matched: frozenset[str]
    method: str = KEYWORD
    """Which method found it: "keyword", "meaning" or "both"."""
    keyword_score: float | None = None
    similarity: float | None = None
    moved: int = 0
    """Places re-ranking moved it: positive is up, negative is down."""
    strength: str = ""
    """"strong" or "weak" once the levels are applied (W2-05); empty before."""

    @property
    def lines(self) -> tuple[DisplayLine, ...]:
        return display_lines(self.passage.text, self.matched)

    @property
    def found_by(self) -> str:
        return FOUND_BY.get(self.method, FOUND_BY[KEYWORD])

    @property
    def moved_note(self) -> str:
        if self.moved > 0:
            return f"Moved up {self.moved} by re-ranking"
        if self.moved < 0:
            return f"Moved down {-self.moved} by re-ranking"
        return ""

    @property
    def strength_label(self) -> str:
        return {"strong": "Strong match", "weak": "Weak match"}.get(self.strength, "")

    @property
    def weak_note(self) -> str:
        return WEAK_NOTE if self.strength == WEAK else ""


@dataclass(frozen=True, slots=True)
class PolicySearchResult:
    status: str
    """"ok", "no_match", "no_document" or "empty"."""
    query: str = ""
    query_redacted: bool = False
    document: PolicyDocument | None = None
    passages: tuple[PolicyPassage, ...] = ()
    later: tuple[PolicyDocument, ...] = ()
    hits: tuple[SearchHit, ...] = ()
    method: str = KEYWORD
    """The method that produced ``hits``: "keyword", "meaning" or "combined"."""
    reranked: bool = False
    notices: tuple[str, ...] = ()
    """Plain-language notes for the page, e.g. why search by meaning was not used."""


@dataclass
class PolicySearch:
    """Search over one claim's policy wording: keyword, by meaning, combined, re-ranked."""

    root: Path = POLICY_DOCUMENTS_DIR
    meaning: MeaningIndex | None = None
    meaning_off_reason: str = "search by meaning is not set up on this server"
    reranker: Reranker | None = None
    _passages: dict[str, tuple[PolicyPassage, ...]] = field(default_factory=dict, repr=False)

    def passages(self, document: PolicyDocument) -> tuple[PolicyPassage, ...]:
        if document.doc_id not in self._passages:
            self._passages[document.doc_id] = build_passages(document)
        return self._passages[document.doc_id]

    @cached_property
    def _stats(self) -> tuple[int, float, Counter[str]]:
        # Term statistics come from the library's *distinct* passage texts, so a clause that
        # appears in 150 policies counts once. Only the claim's own passages are ever scored.
        texts = {
            passage.text
            for document in load_documents(self.root)
            for passage in self.passages(document)
        }
        frequency: Counter[str] = Counter()
        total = 0
        for text in texts:
            words = tokens(text)
            total += len(words)
            frequency.update(set(words))
        count = max(len(texts), 1)
        return count, total / count, frequency

    def _idf(self, term: str) -> float:
        count, _, frequency = self._stats
        df = frequency.get(term, 0)
        return math.log(1 + (count - df + 0.5) / (df + 0.5))

    def context(self, policy_number: str, loss_date: date) -> PolicySearchResult:
        """The claim's document and its passages, without searching."""

        document = document_for_loss(policy_number, loss_date, root=self.root)
        if document is None:
            return PolicySearchResult(status="no_document")
        return PolicySearchResult(
            status="empty",
            document=document,
            passages=self.passages(document),
            later=later_versions(document, root=self.root),
        )

    def search(
        self,
        policy_number: str,
        loss_date: date,
        query: str,
        *,
        redact: Callable[[str], str] | None = None,
        limit: int = 5,
        method: str = "auto",
        rerank: bool | None = None,
        apply_levels: bool = True,
    ) -> PolicySearchResult:
        """Search the claim's own document. ``method`` "auto" combines when meaning is set up.

        ``rerank`` None follows the server setting (re-rank when a re-ranker is configured).
        ``apply_levels`` False returns every candidate unmarked; only the test-question report
        uses it, to try candidate levels. The page always applies them.
        """

        if method not in METHODS:
            raise ValueError(f"method must be one of {METHODS}")
        raw = query.strip()[:MAX_QUERY_CHARS]
        cleaned = redact(raw) if redact else raw
        base = self.context(policy_number, loss_date)
        base = replace(base, query=cleaned, query_redacted=cleaned != raw)
        if base.document is None or not cleaned.strip():
            return base
        notices: list[str] = []
        if method == "auto":
            method = COMBINED if self.meaning else KEYWORD
            if self.meaning is None:
                notices.append(
                    f"Search by meaning wasn't used ({self.meaning_off_reason}), so these "
                    "results come from keyword search only."
                )
        keyword = self._keyword(base.passages, cleaned)
        ranked = [hit for hit in keyword.values() if hit.score > 0]
        ranked.sort(key=lambda hit: -hit.score)  # stable: ties keep document order
        if method in (MEANING, COMBINED):
            meaning = self._by_meaning(base.passages, cleaned, keyword, notices)
            if meaning is not None:
                ranked = meaning if method == MEANING else _fuse(ranked, meaning)
            else:
                method = KEYWORD
        reranked = False
        if rerank is None:
            rerank = self.reranker is not None
        if rerank and ranked:
            if self.reranker is None:
                notices.append("Re-ranking wasn't used: it is not set up on this server.")
            else:
                try:
                    ranked = _rerank(self.reranker, cleaned, ranked)
                    reranked = True
                except RerankUnavailable as exc:
                    notices.append(
                        f"Re-ranking wasn't used ({exc.plain_reason}), so results are in the "
                        "combined order."
                    )
        if apply_levels:
            levels = levels_for(method, reranked)
            ranked = [
                replace(hit, strength=levels.strength(hit)) for hit in ranked if levels.shown(hit)
            ]
        hits = tuple(ranked[:limit])
        return replace(
            base,
            status="ok" if hits else "no_match",
            hits=hits,
            method=method,
            reranked=reranked,
            notices=tuple(notices),
        )

    def _keyword(self, passages: tuple[PolicyPassage, ...], query: str) -> dict[str, SearchHit]:
        """A keyword hit (score 0 when nothing matched) for every passage, in document order."""

        terms = Counter(tokens(query))
        _, average, _ = self._stats
        result: dict[str, SearchHit] = {}
        for passage in passages:
            words = Counter(tokens(passage.text))
            length = sum(words.values()) or 1
            score = 0.0
            matched = set()
            for term in terms:
                tf = words.get(term, 0)
                if not tf:
                    continue
                matched.add(term)
                norm = tf + _K1 * (1 - _B + _B * length / average)
                score += self._idf(term) * tf * (_K1 + 1) / norm
            score = round(score, 4)
            result[passage.passage_id] = SearchHit(
                passage, score, frozenset(matched), KEYWORD, keyword_score=score
            )
        return result

    def _by_meaning(
        self,
        passages: tuple[PolicyPassage, ...],
        query: str,
        keyword: dict[str, SearchHit],
        notices: list[str],
    ) -> list[SearchHit] | None:
        """Every passage ranked by similarity to the (already redacted) query, or None."""

        if self.meaning is None:
            notices.append(
                f"Search by meaning wasn't used ({self.meaning_off_reason}), so these results "
                "come from keyword search only."
            )
            return None
        try:
            vectors = self.meaning.passage_vectors([passage.text for passage in passages])
            query_vector = self.meaning.query_vector(query)
        except EmbeddingUnavailable as exc:
            notices.append(
                f"Search by meaning wasn't used ({exc.plain_reason}), so these results come "
                "from keyword search only."
            )
            return None
        hits = []
        for passage in passages:
            score = round(similarity(query_vector, vectors[passage.text]), 4)
            words = keyword[passage.passage_id]
            hits.append(
                SearchHit(
                    passage,
                    score,
                    words.matched,
                    MEANING,
                    keyword_score=words.keyword_score,
                    similarity=score,
                )
            )
        hits.sort(key=lambda hit: -hit.score)
        return hits


def policy_search_from_settings(meaning_mode: str, rerank_mode: str) -> PolicySearch:
    """The search the page and the claim assistant share, set up from the two switches."""

    meaning, meaning_off_reason = meaning_index_from_settings(meaning_mode)
    reranker, _ = reranker_from_settings(rerank_mode)
    return PolicySearch(meaning=meaning, meaning_off_reason=meaning_off_reason, reranker=reranker)


def _fuse(keyword: list[SearchHit], meaning: list[SearchHit]) -> list[SearchHit]:
    """Reciprocal rank fusion of both whole rankings.

    The depth never depends on how many results the caller wants: the page asks for 5 and the
    test-question report for every candidate, and both must judge the same combined order.
    """

    scores: dict[str, float] = {}
    found: dict[str, set[str]] = {}
    hits: dict[str, SearchHit] = {}
    for name, ranked in ((KEYWORD, keyword), (MEANING, meaning)):
        for rank, hit in enumerate(ranked, start=1):
            key = hit.passage.passage_id
            scores[key] = scores.get(key, 0.0) + 1 / (_RRF_K + rank)
            found.setdefault(key, set()).add(name)
            hits.setdefault(key, hit)
    similarities = {hit.passage.passage_id: hit.similarity for hit in meaning}
    fused = []
    for key, score in scores.items():
        hit = hits[key]
        method = BOTH if len(found[key]) == 2 else next(iter(found[key]))
        fused.append(
            replace(
                hit,
                score=round(score, 6),
                method=method,
                similarity=similarities.get(key),
            )
        )
    order = {hit.passage.passage_id: index for index, hit in enumerate(meaning)}
    fused.sort(key=lambda hit: (-hit.score, order.get(hit.passage.passage_id, 0)))
    return fused


def _rerank(reranker: Reranker, query: str, ranked: list[SearchHit]) -> list[SearchHit]:
    """Let the re-ranker order the top candidates. It can only reorder what it was given.

    Passages it leaves out were judged not to answer the search and are not returned (W2-05);
    an empty order means none of them does. Candidates below the top ``RERANK_TOP`` were never
    shown to it, so they are not returned either.
    """

    top = ranked[:RERANK_TOP]
    by_short = {f"P{index}": hit for index, hit in enumerate(top, start=1)}
    candidates = [
        Candidate(short, hit.passage.label, hit.passage.text) for short, hit in by_short.items()
    ]
    chosen: list[SearchHit] = []
    for short in reranker.order(query, candidates):
        hit = by_short.get(short.strip()) if isinstance(short, str) else None
        if hit is not None and hit not in chosen:  # unknown ids and repeats are dropped
            chosen.append(hit)
    old = {hit.passage.passage_id: index for index, hit in enumerate(top)}
    return [
        replace(hit, moved=old[hit.passage.passage_id] - index) for index, hit in enumerate(chosen)
    ]
