# W3-02 · The assistant looks the claim up itself

**Status:** Approved by Luis Ortega, 12/23 · **For:** the desk (adjusters) · **Size:** M · **Depends on:** W3-01

## Who it helps

Dana, who asked to see what the assistant looked at, and adjusters, who today move between the claim, its evidence and its policy to prepare one request.

## On a busy morning

One click on **Prepare the next step**. The assistant reads what it needs and shows what it looked at.

## What the user sees

A **What it looked at** list with the result: each lookup, the records it read (for example `JVM-EV-260043`), and whether it worked.

## Acceptance criteria

- [x] One assistant, with a short fixed list of lookups: the claim and its frozen coverage, the evidence list, what's missing (W3-01), earlier requests (W3-07), and this claim's policy search (Week 2).
- [x] Every lookup is read-only. No lookup can change a claim, evidence or a decision, or send anything, and a test proves it.
- [x] The app fixes which claim is being worked on. The assistant can't open another claim, even if it asks to.
- [x] Every lookup uses the signed-in person's own permissions. The assistant never ends a run with more access than it started with: it can't add lookups, change its limits or switch person, and a test proves it.
- [x] There is a limit on steps, time and cost for each run. Reaching it stops the run and says so.
- [x] The list shown is the lookups that really ran, recorded by the app, not the AI's own account of them.
- [x] Every run is saved with a run number: who ran it, on which claim, when, each lookup in order, the record numbers it returned, whether it worked, how long it took, and how the run ended. It is saved even if the run fails or the draft is discarded.
- [x] The saved run never holds claim text, search words, the draft or names.
- [x] An approved request keeps its run number, so it can be traced back to what the assistant looked at.
- [x] Only an adjuster can start a run. Other roles are refused by the server.
- [x] Without the AI, the page still shows what's missing and offers a standard draft, and says plainly that the AI was not used (as in W1-03).

## How to check

On `JVM-CL-260015`, click **Prepare the next step** and compare the steps with the claim page. Then set `LOSS_DESK_ASSISTANT=local` and repeat.

Tests: [test_request_agent.py](../../tests/test_request_agent.py), with a fake model. Decision record: [ADR 0009](../adr/0009-missing-item-assistant.md). The standard draft: [test_request_draft.py](../../tests/test_request_draft.py). The run number on an approved request: [test_request_approval.py](../../tests/test_request_approval.py).
