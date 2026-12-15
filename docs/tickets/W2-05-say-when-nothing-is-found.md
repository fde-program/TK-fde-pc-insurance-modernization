# W2-05 · Say when nothing is found

**Status:** Proposed · **For:** the desk (adjusters) · **Size:** S · **Depends on:** W2-02

## Who it helps

Adjusters asking about something the policy doesn't cover or mention.

## On a busy morning

They're told "this policy has no passage about that", instead of being shown the closest-looking clause as if it were the answer.

## What the user sees

A plain message: "No passage in this policy matches your search." If the claim's policy has no document on file, it says that instead.

## Acceptance criteria

- [ ] A result is shown only above a relevance threshold, set from the evaluation set and recorded in the docs.
- [ ] The evaluation includes questions with no answer in the policy, and counts how many correctly return nothing.
- [ ] "No document on file" and "nothing matches" are different messages.

## How to check

On `JVM-CL-260015` (an auto policy), search "flood damage to the basement". The page should say nothing matches.

Tests (planned): `tests/test_policy_search.py`, plus evaluation cases marked "no answer".
