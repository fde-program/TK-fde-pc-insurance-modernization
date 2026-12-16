"""Search one claim's policy wording, read-only (Week 2, ADR 0008).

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
    matched: frozenset[str]
    method: str = "keyword"

    @property
    def lines(self) -> tuple[DisplayLine, ...]:
        return display_lines(self.passage.text, self.matched)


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


@dataclass
class PolicySearch:
    """Keyword (BM25) search over one claim's policy wording."""

    root: Path = POLICY_DOCUMENTS_DIR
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
    ) -> PolicySearchResult:
        raw = query.strip()[:MAX_QUERY_CHARS]
        cleaned = redact(raw) if redact else raw
        base = self.context(policy_number, loss_date)
        base = replace(base, query=cleaned, query_redacted=cleaned != raw)
        if base.document is None:
            return base
        terms = Counter(tokens(cleaned))
        if not terms:
            return base
        _, average, _ = self._stats
        hits: list[tuple[float, int, SearchHit]] = []
        for order, passage in enumerate(base.passages):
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
            if score > 0:
                hit = SearchHit(passage, round(score, 4), frozenset(matched))
                hits.append((-score, order, hit))
        hits.sort(key=lambda item: (item[0], item[1]))
        ranked = tuple(item[2] for item in hits[:limit])
        return replace(base, status="ok" if ranked else "no_match", hits=ranked)
