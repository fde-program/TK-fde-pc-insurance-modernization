# W3-01 · See what's missing on a claim

**Status:** Approved by Luis Ortega, 12/23 · **For:** the desk (adjusters) · **Size:** M · **Depends on:** none

## Who it helps

Adjusters who compare coverage, evidence and claim status by hand before every request.

## On a busy morning

They open a claim and see the one item to deal with next, without working it out.

## What the user sees

A **What's missing** panel on the claim page. The next item comes first and stands out; anything else is listed below it. Each line says what is missing, why it matters, and which record shows it. For example, on `JVM-CL-260015`:

> **One more verified evidence record is needed, after this one is checked.** The driver statement `JVM-EV-260043` is received but not verified. Two verified records are required before decision review.

Each line also says who acts next: the customer, our evidence reviewer, or the adjuster.

## Acceptance criteria

- [x] The list comes from fixed rules in code, not from the AI, so the same claim always gives the same list.
- [x] Exactly one item is marked as next, and the order is a fixed, written rule.
- [x] It uses the app's existing rule of two verified evidence records. It never invents a new rule.
- [x] Evidence we already hold but haven't verified is a job for our reviewer. It is never something to ask the customer for again.
- [x] Rejected evidence doesn't count, and the list says so.
- [x] Every line cites the claim, coverage or evidence record behind it.
- [x] A claim with nothing missing says "Nothing is missing for decision review". It never says or suggests "approve".
- [x] It works on every seeded claim and on the partner claims created by the recorded overnight traffic.

## How to check

- `JVM-CL-260014`: two verified records, so nothing is missing for decision review.
- `JVM-CL-260015`: one record waiting for our reviewer, and one more needed.
- `JVM-CL-260016`: no evidence at all, so two records are needed.

## Working assumption

**Two verified evidence records are enough, whatever the type of loss.** This is the app's existing rule. There is no list of which documents each type of loss needs: Kwame Asante confirmed on 12/23 that he has none, and asked us to record this assumption and carry on. The panel may suggest a type of evidence, marked as a suggestion. If Claims Operations writes a list later, it replaces this rule.

Tests: [test_missing_items.py](../../tests/test_missing_items.py).
