# W2-08 · Answers cite the exact policy passage

**Status:** Proposed · **For:** the desk (supervisors and adjusters) · **Size:** M · **Depends on:** W2-02, W2-05

## Who it helps

Anyone using the Week 1 **Ask about this claim** box for a question about the policy.

## On a busy morning

The answer cites the exact passage, and one click shows it. They don't have to trust a summary.

## What the user sees

Under the answer, **Sources used** lists policy passages by document and section, next to the evidence records, e.g. `JVM-DOC-HO-20481-2026#section-i-perils-insured-against`. Each opens the passage text.

## Acceptance criteria

- [ ] The assistant receives the top passages found by the search, instead of the whole wording.
- [ ] Every answer about the policy cites at least one passage id from this claim's document. Citations that aren't in the packet are dropped, as in Week 1.
- [ ] If the search finds nothing, the assistant says the policy doesn't cover the question in the passages found. It doesn't guess.
- [ ] All Week 1 rules still hold: read-only, no approve or deny advice, unknown limits stay unknown, no names or addresses sent.
- [ ] The Week 1 regression set still passes.

## How to check

On `JVM-CL-260014`, ask "Is the garage covered for the branch damage?" and check the sources list the Coverage B passage and the windstorm passage from `JVM-DOC-HO-20481-2026`.

Tests (planned): [test_claim_assistant.py](../../tests/test_claim_assistant.py), extended.
