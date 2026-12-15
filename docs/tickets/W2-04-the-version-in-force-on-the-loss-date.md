# W2-04 · The version in force on the loss date

**Status:** Proposed · **For:** the desk (adjusters) · **Size:** S · **Depends on:** W2-01

## Who it helps

Adjusters working claims where the policy was renewed or amended, or is on an older form.

## On a busy morning

They read the wording that applied when the loss happened, not a clause added later or a newer form's rule.

## What the user sees

Each result shows the document version and the date it took effect. If a later version exists, a note says it was not in force on the loss date.

## Acceptance criteria

- [ ] On `JVM-CL-260014` (loss 10/24/2026), results come from `JVM-DOC-HO-20481-2026`, not the amendment effective 10/28/2026.
- [ ] On `JVM-CL-250871`, results come from the 07/19 form (`JVM-DOC-HO-17254-2024`). A roof question returns that form's roof wording.
- [ ] Renewals are chosen by policy period, amendments by their effective date.
- [ ] Limits and deductibles are never read from a policy document. They still come from the claim's frozen snapshot.

## How to check

On `JVM-CL-250871`, search "how is the roof paid out" and check the result says roof surfaces are settled at replacement cost (07/19 form), not the current form's actual cash value rule.

Tests (planned): `tests/test_policy_search.py`, plus the existing `document_for_loss` tests in [test_claim_assistant.py](../../tests/test_claim_assistant.py).
