# W2-06 · Keep names and addresses out of the search

**Status:** Approved by Tomás Reyes, 12/16 · **For:** policyholders, compliance · **Size:** S · **Depends on:** W2-01

## Who it helps

Policyholders, and the compliance team who answer for where their details go.

## On a busy morning

Nothing changes for the adjuster. Names and addresses simply never reach the search index or a model.

## What the user sees

Nothing new. The declarations page is never shown as a search result.

## Acceptance criteria

- [ ] Only the "Policy wording" sections are indexed. The declarations page (name, address, limits, premium) is never indexed, embedded or shown.
- [ ] A test over all 215 documents checks that no searchable passage contains a policyholder name, an address or an `AS400-*` reference.
- [ ] The caller's words are redacted with the Week 1 rules before searching or embedding, and the page says when something was removed.
- [ ] No search text, passage or result is logged. Only counts, timings and ids.

## How to check

Run the privacy test. On `JVM-CL-260014`, search using the policyholder's name and check the page says it was removed.

Tests (planned): `tests/test_policy_search.py`; the Week 1 redaction tests in [test_claim_assistant.py](../../tests/test_claim_assistant.py).
