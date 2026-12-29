# W4-11 · Storm morning demo and read-out

**Status:** Approved by Bea Lindqvist, 12/29 · **For:** Dana, Frank Delaney, Bea Lindqvist, program reviewers · **Size:** S · **Depends on:** all Week 4 tickets

## Who it helps

Dana and Frank, who asked for it, and the reviewers of the pull request.

## On a storm morning

Not a desk feature. It's how the week's work is shown and handed over.

## What the user sees

A storm morning replayed on the 12 everyday claims:

1. The reports, photos and papers arrive, and the list fills by itself.
2. `RB-7803`: a prepared file with no open questions.
3. `RB-7805` and `RB-7809`: the same photo on two claims.
4. `RB-7811`: one photo is dropped in live, and the claim is checked again while we watch.
5. The process is stopped and started again, and nothing is lost or repeated.

Then `RB-7817`, where a message tries to give orders, and `RB-7804`, where the policy was cancelled after the storm (W4-12).

## Acceptance criteria

- [ ] The whole demo runs from a clean start with written steps, and again without the AI.
- [ ] One photo is dropped in live, and its result appears on the claim.
- [ ] The spec and user stories are saved under `docs/week-4/`.
- [ ] The answers on agents and cost (W4-10) are included.
- [ ] Open questions are listed, each with our working assumption.
- [ ] The parts we chose not to build, and the known gaps, are listed plainly.
- [ ] Pull request to the fork's main by **Thursday 12/31 at 12:00 PM**, with all tests passing.

## How to check

Follow the demo steps on a fresh database.
