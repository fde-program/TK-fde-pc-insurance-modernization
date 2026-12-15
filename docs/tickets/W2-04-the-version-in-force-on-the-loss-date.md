# W2-04 · The version in force on the loss date

**Status:** Proposed · **For:** the desk (adjusters) · **Size:** S · **Depends on:** W2-01

## Who it helps

Adjusters working claims where the policy was renewed or amended, or is on an older form.

## On a busy morning

They read the wording that applied when the loss happened, not a clause added later or a newer form's rule.

## What the user sees

Each result shows the document version and the date it took effect. The form number in each label includes its edition, e.g. "JV-HO 3 (07/19)" or "JV-HO 3 (01/24)", so the edition is always visible.

If a later amendment exists, it appears in the list of forms marked "not in force on the loss date". It is never searched.

## Acceptance criteria

- [ ] Only the version in force on the loss date is searched.
- [ ] On `JVM-CL-260014` (loss 10/24/2026), results come from `JVM-DOC-HO-20481-2026`. The amendment effective 10/28/2026 (`JVM-DOC-HO-20481-2026-A1`) is listed as "not in force on the loss date" and never returned as a result.
- [ ] On `JVM-CL-250871`, results come from the 07/19 form (`JVM-DOC-HO-17254-2024`), labelled "JV-HO 3 (07/19)". A roof question returns that form's roof wording.
- [ ] The 07/19 form is searched only for policies that have it. We make no assumption about whether it is still issued.
- [ ] Renewals are chosen by policy period, amendments by their effective date.
- [ ] Limits and deductibles are never read from a policy document. They still come from the claim's frozen snapshot.

Working assumption, not yet confirmed with the Policy Library: a later amendment is shown only as "not in force", not as searchable text (see [spec](../week-2/spec.md#decisions-and-working-assumptions)).

## How to check

On `JVM-CL-250871`, search "how is the roof paid out". Check that the result:

- is labelled "JV-HO 3 (07/19)"
- says roof surfaces are settled at replacement cost, not the current form's actual cash value rule

Tests (planned): `tests/test_policy_search.py`, plus the existing `document_for_loss` tests in [test_claim_assistant.py](../../tests/test_claim_assistant.py).
