# W2-08 · Answers cite the exact policy passage

**Status:** Approved by Tomás Reyes, 12/16 · **For:** the desk (supervisors and adjusters) · **Size:** M · **Depends on:** W2-02, W2-05

## Who it helps

Anyone using the Week 1 **Ask about this claim** box for a question about the policy.

## On a busy morning

The answer cites the exact passage, and one click shows it. They don't have to trust a summary.

## What the user sees

Under the answer, **Sources used** lists policy passages next to the evidence records: form number first, then the section and the policy document, e.g. `JVM-DOC-HO-20481-2026`. Each one opens the exact passage text, with its document id, edition and the dates it was in force.

## Acceptance criteria

- [ ] The assistant receives the top passages found by the search, instead of the whole wording.
- [ ] Every answer about the policy cites at least one passage id from this claim's document, in the version in force on the loss date. Citations that aren't in the packet are dropped, as in Week 1.
- [ ] Clicking a citation shows the passage word for word from the policy document, labelled form number first, with its document id, edition and dates in force.
- [ ] A test checks, across all 215 documents, that every passage a citation can open matches the document word for word.
- [ ] A citation to another policy's passage is never shown, and a test proves it.
- [ ] If the search finds nothing, the assistant says the policy doesn't cover the question in the passages found. It doesn't guess.
- [ ] All Week 1 rules still hold: read-only, no approve or deny advice, unknown limits stay unknown, no names or addresses sent.
- [ ] The Week 1 regression set still passes.

## How to check

On `JVM-CL-260014`, ask "Is the garage covered for the branch damage?" Check that the sources list the Coverage B passage and the windstorm passage from `JVM-DOC-HO-20481-2026`, and that clicking each one shows the exact wording.

Tests (planned): [test_claim_assistant.py](../../tests/test_claim_assistant.py), extended; a passage-text test in `tests/test_policy_search.py`.
