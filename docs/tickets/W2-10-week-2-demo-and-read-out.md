# W2-10 · Week 2 demo and read-out

**Status:** Approved by Tomás Reyes, 12/16 · **For:** Dana, Gareth, sign-off reviewers · **Size:** S · **Depends on:** all Week 2 tickets

## Who it helps

Dana and Gareth, who decide whether the search is ready for adjusters.

## On a busy morning

Not a desk feature. It's how the week's work is shown and handed over.

## What the user sees

- A demo on real claims: a caller-language search, the passage it found and its document, a version case, a "nothing found" case, and an assistant answer citing a passage.
- The evaluation report with every miss shown.
- A short read-out: what works, what doesn't yet, and what we need decided.

## Acceptance criteria

- [ ] Demo script and transcript saved under `docs/week-2/`.
- [ ] Results table per search method, with the list of misses.
- [ ] Open questions for Gareth and Dana carried forward.
- [ ] Pull request to the fork's main by Friday 12/18 at noon, with all tests passing.

## How to check

Follow the demo script on a fresh database (`uv run python -m scripts.reset_db`).
