# ADR 0008: Policy passage search: keyword plus Titan embeddings, cached, scoped to one claim

- **Status:** Accepted for Week 2
- **Date:** 2026-12-16
- **Tickets:** [W2-01](../tickets/W2-01-search-this-claims-policy.md) to [W2-08](../tickets/W2-08-answers-cite-the-exact-policy-passage.md)

## Context

Adjusters need to find the right part of a claim's policy from a caller's everyday words ("a tree hit the garage"). The policy library under `fixtures/policy_documents` has 215 documents, but only 22 distinct wording texts across them, because most policies share the same forms. The program gateway gives us Titan text embeddings (`amazon.titan-embed-text-v2:0`, InvokeModel on `{FDE_GATEWAY_BASE_URL}/bedrock`); the key lives only in `.env`. The stipulation for the week: if we embed with a hosted model, embed the corpus once and cache it.

Three things must never happen: a result from another policy, a result from a version that wasn't in force on the loss date, and a policyholder's name or address reaching the index or a model.

## Decision

- **Passages.** `app/modernization/policy_search.py` splits each document's *wording* into passages: one per section of the main form, one per state amendatory endorsement, and one per attached endorsement. The declarations page is never a passage. Every passage is labelled form number first, read from the document's own forms list and headings. The text is kept word for word.
- **Scope before ranking.** A search first picks the claim's document in force on the loss date (`policy_documents.document_for_loss`). Only that document's passages are scored. Later amendments are listed as not in force and never searched. A policy with no document returns "no policy document on file".
- **Keyword ranking (always on).** BM25 over the passages, with a light suffix stemmer and term statistics taken from the distinct passage texts of the whole library. It needs no key and is the fallback whenever meaning-based search is unavailable.
- **Meaning ranking (when configured).** Titan Text Embeddings V2, 1,024 dimensions, normalized, through the FDE gateway. No vector database: each distinct passage text is embedded once and cached in `.local/` under a key of `sha256(text) + model + dimensions`, so a second run sends no requests for the documents. The search text is redacted first and embedded per request; it is never stored or logged.
- **Combining.** Keyword and meaning results are merged with reciprocal rank fusion. Each result says which method found it.
- **Re-ranking (optional, off by default).** `LOSS_DESK_POLICY_RERANK` = `off` (default) or `on`. When on, the top 8 combined results go to Claude Haiku 5.5 through the FDE gateway, which only puts them in order of how well each answers the search:
  - It sees only the redacted search text and the candidate passages, which are policy wording (no names, addresses or amounts from the declarations).
  - It may only reorder the candidates it was given. Any id it returns that wasn't in the list is dropped. A candidate it leaves out is not shown (since W2-05), so an empty list means no passage answers the search and the page says nothing matches. It can't add a passage, change a label or change any text.
  - Every result still comes from the claim's own document, in the version in force on the loss date, because scoping happens before ranking and re-ranking can't change that.
  - If the call fails, times out, hits the rate limit or replies in an unexpected shape, the combined order is shown, and the page says re-ranking was not used.
  - The prompt lives in `app/modernization/prompts.py`; re-rank requests and replies are never logged, only counts, timings and token usage.
  - Tests and the default `local` assistant mode never call it.
- **Strong and weak.** The levels for "strong match", "weak match" and "nothing found" are set from our own test questions (W2-07) and written in the report, not chosen by eye. They are set separately for re-ranking on and off.
- **Read-only.** Searching never writes to the claim, its evidence, its history or the audit log. Only counts, timings and ids may be logged.

## Consequences

- With ~22 distinct texts, the whole library costs a few dozen embedding calls once, which fits the gateway's per-minute limit.
- A claim with no document, or a gateway failure, still gets keyword results, and the page says when meaning-based search was not used.
- Section-level passages keep labels simple and match how the Policy Library talks about the documents. If the test report shows long sections hiding the right sentence, we can split further without changing labels.
- Limits and deductibles still come only from the claim's frozen snapshot, never from a policy document.
- Re-ranking is a switch, not a dependency. The test report (W2-07) runs each question with re-ranking off and on, side by side, so Claims Operations can see whether it fixes real misses before turning it on for the desk. When on, it adds one model call per search, and that counts against the gateway's per-minute limit.
- Swapping Titan for another embedding model changes the cache key, so old vectors are never mixed with new ones.
