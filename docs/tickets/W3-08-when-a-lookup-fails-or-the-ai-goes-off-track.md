# W3-08 · When a lookup fails or the AI goes off track

**Status:** Proposed · **For:** the desk (adjusters), Kwame Asante (AI platform) · **Size:** M · **Depends on:** W3-02

## Who it helps

Adjusters, who need to know when the assistant couldn't see something, and Kwame, who needs it to stay within limits.

## On a busy morning

If a lookup fails, the page says so. A gap in our system is never turned into a question for the customer.

## What happens

| What goes wrong | What the assistant does | What the user sees |
| --- | --- | --- |
| A lookup works and finds nothing, e.g. no evidence yet | Treats it as a fact and carries on | "No evidence recorded on this claim" |
| A lookup returns nothing at all, or fails | Treats it as unknown and stops. No draft | "Couldn't read the evidence, so nothing was drafted" |
| The AI asks for a lookup that doesn't exist, or another claim | Refuses, gives it no new access, tells the AI once, then stops if it repeats | "The AI model was not used", with the reason and the standard draft |
| The AI repeats the same lookup or runs out of steps | Stops at the limit | The same |
| Text inside evidence tells the AI what to do | Treats it as evidence, never as an instruction | Nothing changes |

## Acceptance criteria

- [ ] "Found nothing" and "couldn't look" are different results in the code, and have different messages on the page.
- [ ] A failed lookup never produces a draft.
- [ ] Every row in the table has a test.
- [ ] The step limit and its reason are written down in ADR 0009.
- [ ] Logs hold only lookup names, counts, timings and error codes. They never hold claim text, drafts or names.

## How to check

Run the planned tests, which make each lookup fail in turn with a fake model.

Tests (planned): `tests/test_request_agent.py`.
