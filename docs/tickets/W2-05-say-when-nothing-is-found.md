# W2-05 · Say when nothing is found

**Status:** Approved by Tomás Reyes, 12/15 · **For:** the desk (adjusters) · **Size:** S · **Depends on:** W2-02

## Who it helps

Adjusters asking about something the policy doesn't cover or mention, and adjusters who land on a correctly labelled page that is the wrong one for their question.

## On a busy morning

They're told when a result may not answer their question, or that the policy has no passage about it. They're never shown the closest-looking clause as if it were the answer.

## What the user sees

- **Several results, not one**, each with its form number, so the right page is often just below a wrong one.
- **A match mark on each result:** "strong match" or "weak match". A weak match carries the note: "This may not answer your question. Check the other results or the full policy."
- **Nothing found:** "No passage in this policy matches your search", followed by the full list of the policy's forms so the adjuster can browse.
- **No document:** if the claim's policy has no document on file, e.g. `JVM-HO-22118`, the page says "No policy document on file for this policy". It shows nothing from any other policy.

## Acceptance criteria

- [ ] Results below a set level are not shown at all. Above it, each result is marked strong or weak.
- [ ] Both levels are set from the test questions (W2-07) and written down in the report, not chosen by eye.
- [ ] The test questions include questions with no answer in the policy, and the report counts how many correctly return nothing.
- [ ] "No policy document on file" and "nothing matches" are different messages.
- [ ] Every result marked "strong" but wrong is listed in the test report (W2-07).

Confirmed with Gareth Holloway on 12/15: several results, highlighted matching words, strong and weak marks that must hold up in the test report, and the list of forms to go elsewhere.

## How to check

On `JVM-CL-260015` (an auto policy), search "flood damage to the basement". The page should say nothing matches and show the policy's list of forms.

Tests (planned): `tests/test_policy_search.py`, plus test questions marked "no answer".
