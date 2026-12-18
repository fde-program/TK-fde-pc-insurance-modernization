# W2-02 · Find it in the caller's words

**Status:** Approved by Tomás Reyes, 12/15 · **For:** the desk (adjusters) · **Size:** M · **Depends on:** W2-01

## Who it helps

Adjusters whose callers describe a loss in everyday words that never appear in the policy.

## On a busy morning

"Water came through the ceiling" finds the passage about sudden and accidental discharge of water, and the seepage exclusion, on the first search.

## What the user sees

The same search box as W2-01. Results now match on meaning, not only on shared words. A small label says which method found each result: keyword, meaning, or both.

## Acceptance criteria

- [ ] Search by meaning uses Titan embeddings through the FDE gateway, with the key read only from `.env`.
- [ ] Each distinct passage is embedded once and cached in `.local/`, never in the repository. A second run sends no embedding requests for the documents.
- [ ] Keyword and meaning results are combined into one ranked list.
- [ ] The caller's words are redacted before they are sent to the embedding model (W2-06).
- [ ] With no key, or if the gateway fails, keyword search still answers and the page says so.
- [ ] The evaluation (W2-07) reports keyword, meaning and combined side by side.

**Added 12/16, after approval (optional, off by default; [ADR 0008](../adr/0008-policy-passage-search.md)):**

- [ ] Re-ranking can be switched on or off with `LOSS_DESK_POLICY_RERANK` (`off` by default). When on, Claude Haiku 5.5 through the FDE gateway puts the top 8 combined results in order. It only reorders them. It can't add a passage or change a label or any text.
- [ ] Re-ranking sees only the redacted search text and policy wording, never the declarations page.
- [ ] If re-ranking fails, times out or hits the rate limit, the combined order is shown and the page says re-ranking was not used.
- [ ] Each result's label says whether re-ranking moved it.

## How to check

On `JVM-CL-250902`, search "water came through the ceiling from upstairs". The water discharge wording should be in the top 3. Run the evaluation and compare the three methods, then the combined results with re-ranking off and on.

Tests (planned): `tests/test_policy_search.py`, with a fake embedding client and a fake re-ranker (including one that returns ids that aren't in the list).
