# W2-07 · Our own test questions, with every miss shown

**Status:** Approved by Tomás Reyes, 12/16 · **For:** Policy Library, Claims Operations · **Size:** M · **Depends on:** W2-01

## Who it helps

Gareth and Dana, who need to judge for themselves whether the search finds the right thing.

## On a busy morning

Not a desk feature. This is how we know the desk feature works, and where it doesn't.

## What the user sees

A report, run with one command, that lists every test question:

- the claim and the question as a caller would say it
- the passage that should come back
- what came back from keyword, meaning and combined search, and combined with re-ranking on, marked right, wrong or missing

**Every miss is shown side by side:** the page that should have come back next to the page that did. Both are labelled form number first and quoted exactly from the documents.

A separate section, **"Marked strong, but wrong"**, lists every case where a wrong page was marked a strong match, with a count.

Totals come after the list, never instead of it.

## Acceptance criteria

- [ ] About 30 to 40 labelled questions in `training/evaluation/`, covering every seeded claim.
- [ ] Questions are written in callers' everyday words, built from the loss types on our claims: wind, a falling branch, hail, water, collision. For example, "water came through the ceiling" and "a tree hit the garage".
- [ ] The same questions are also asked in the policy's own words, to show the gap between the two.
- [ ] They include: an amendment before and after its effective date; the 07/19 form; state endorsements; individual endorsements; questions with no answer; and wording that appears in other policies.
- [ ] Each question names the expected passage id and any passages that must never come back.
- [ ] The report shows every case side by side, then the "Marked strong, but wrong" section.
- [ ] Then the totals per method: found first, found in the top 3, wrong document (must be zero), honest "nothing found", and strong-but-wrong.
- [ ] The report states the levels used for strong and weak (W2-05), separately for re-ranking off and on.
- [ ] Re-ranking off and on are compared side by side for every question, with a list of the misses re-ranking fixed and any it caused.
- [ ] The report says the questions have not yet been reviewed by the Policy Library, until they are.
- [ ] The contractor's 3 cases also run, labelled as evidence tests.
- [ ] It runs offline with keyword search. Meaning-based search and re-ranking run only when asked for, because they use the gateway.

Confirmed with Gareth Holloway on 12/15: misses side by side, and a section showing misses marked strong.

## How to check

Run the evaluation command (to be added to the README) and read the misses, side by side.

Tests (planned): a test that the evaluation set is well-formed and every expected passage id exists.
