# W3-10 · Week 3 demo and read-out

**Status:** Approved by Luis Ortega, 12/23 · **For:** Dana, Luis Ortega, program reviewers · **Size:** S · **Depends on:** all Week 3 tickets

## Who it helps

Dana, who walks through the first version with us on Monday 12/28, and the reviewers of the pull request.

## On a busy morning

Not a desk feature. It's how the week's work is shown and handed over.

## What the user sees

A demo on four claims:

1. `JVM-CL-260016`: no evidence yet. Draft, edit, approve.
2. `JVM-CL-260015`: the next step is ours, so it drafts an internal note.
3. `JVM-CL-260017`: an overnight partner claim, with no person recorded and a second version.
4. `JVM-CL-250902`: decided before the move, amounts unknown, no draft.

Each one shows what the assistant looked at. Then the test results, and our answer on sending by itself (W3-06).

## Acceptance criteria

- [x] The new panels use the page width and are easy to scan, with no long empty column. This follows the Week 2 demo feedback.
- [x] Demo script, spec and user stories saved under `docs/week-3/`.
- [x] The answer on sending by itself is one page, in business language, with what would change our mind.
- [x] Open questions for Dana are listed, each with our working assumption.
- [ ] Pull request to the fork's main by **Thursday 12/24 at noon**, with all tests passing. It goes to the program's Codex review and the trainer's review. Nobody at Juniper Vale signs off a pull request.

## How to check

Follow the demo script on a fresh database: `uv run python -m scripts.reset_db`, then `uv run python -m scripts.pressure surge`.

Files: [demo script and results](../week-3/demo.md), [spec and user stories](../week-3/spec.md), [should it send by itself?](../week-3/sending-by-itself.md), [open questions for Dana](../week-3/questions-for-dana.md).
