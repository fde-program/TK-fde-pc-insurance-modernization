# W2-07 · Our own test questions, with every miss shown

**Status:** Proposed · **For:** Policy Library, Claims Operations · **Size:** M · **Depends on:** W2-01

## Who it helps

Gareth and Dana, who need to judge for themselves whether the search finds the right thing.

## On a busy morning

Not a desk feature. This is how we know the desk feature works, and where it doesn't.

## What the user sees

A report, run with one command, that lists every test question:

- the claim and the question as a caller would say it
- the passage that should come back
- what came back from keyword, meaning and combined search, marked right, wrong or missing

Totals come after the list, never instead of it.

## Acceptance criteria

- [ ] About 30 to 40 labelled questions in `training/evaluation/`, written in callers' words, covering every seeded claim.
- [ ] They include: the same question in policy words and in caller words; an amendment before and after its effective date; the 07/19 form; state endorsements; individual endorsements; questions with no answer; and wording that appears in other policies.
- [ ] Each question names the expected passage id and any passages that must never come back.
- [ ] The report shows every case, then totals per method: found first, found in the top 3, wrong document (must be zero), and honest "nothing found".
- [ ] The contractor's 3 cases also run, labelled as evidence tests.
- [ ] Runs offline with keyword search. Meaning-based search runs only when asked for, because it uses the gateway.

## How to check

Run the evaluation command (to be added to the README) and read the list of misses.

Tests (planned): a test that the evaluation set is well-formed and every expected passage id exists.
