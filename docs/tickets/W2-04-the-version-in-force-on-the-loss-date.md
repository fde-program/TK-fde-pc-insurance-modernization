# W2-04 · The version in force on the loss date

**Status:** Approved by Tomás Reyes, 12/15 · **For:** the desk (adjusters) · **Size:** S · **Depends on:** W2-01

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
- [ ] Test questions where the later version *would have won* if versions were ignored. Two amendments in the documents add the water backup endorsement (JV-HO 208) partway through the term: `JVM-DOC-HO-61247-2026-A1`, effective 05/31/2026, and `JVM-DOC-HO-49333-2026-A1`, effective 10/06/2026. For each:
  - A water backup question with a loss date **before** the amendment returns no JV-HO 208 passage ("nothing matches"). The report shows, side by side, the JV-HO 208 clause that would have come back if versions were ignored.
  - The same question with a loss date **after** the amendment returns the JV-HO 208 clause, labelled with the amended document.
- [ ] Most amendments change only the declarations (limits or deductibles), not the wording. For those, the test checks that the result names the version in force, not the amended document.
- [ ] Limits and deductibles are never read from a policy document. They still come from the claim's frozen snapshot.

Confirmed with Gareth Holloway (Policy Library) on 12/15, at Tomás's request: "for a loss before the change, the adjuster reads the version that was in force on the loss date, and the later amendment shows only as listed, marked not in force."

## How to check

On `JVM-CL-250871`, search "how is the roof paid out". Check that the result:

- is labelled "JV-HO 3 (07/19)"
- says roof surfaces are settled at replacement cost, not the current form's actual cash value rule

Tests (planned): `tests/test_policy_search.py`, plus the existing `document_for_loss` tests in [test_claim_assistant.py](../../tests/test_claim_assistant.py).
