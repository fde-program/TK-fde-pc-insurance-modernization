# W3-07 · Remember what we already asked for

**Status:** Approved by Luis Ortega, 12/23 · **For:** the desk (adjusters), policyholders · **Size:** M · **Depends on:** W3-06

## Who it helps

Customers, who shouldn't be asked twice for the same thing, and adjusters picking up a claim days later.

## On a busy morning

The assistant says "We asked for a repair estimate on 12/23. Nothing has arrived since", instead of drafting the same request again.

## What the user sees

An **Already asked for** list on the claim: what, when, who approved it, and whether evidence has arrived since.

## Acceptance criteria

- [x] Memory is kept per claim. Nothing from one claim ever appears on another, and a test proves it.
- [x] Only requests an adjuster approved are remembered. Discarded drafts and the AI's own notes are not.
- [x] What's missing is worked out again from the claim every time. Memory never overrides the current record.
- [x] A repeat request is offered as a reminder, and it says when we first asked.
- [x] "Asked for" is never shown as "received".
- [x] Memory survives restarting the app.
- [x] Earlier requests are cleaned of names and contact details before the AI sees them.

## How to check

On `JVM-CL-260016`, approve a request, restart the app and prepare another. The page shows the first request, and the new draft is a reminder.

Tests: [test_request_memory.py](../../tests/test_request_memory.py). The app doesn't know whether an approved request was really sent, so a reminder tells the adjuster to check first.
