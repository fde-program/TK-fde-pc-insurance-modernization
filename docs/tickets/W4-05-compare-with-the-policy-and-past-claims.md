# W4-05 · Compare the claim with its policy and past claims

**Status:** Approved by Bea Lindqvist, 12/29 · **For:** adjusters · **Size:** M · **Depends on:** W4-03, W4-04

## Who it helps

Adjusters who open three other places to find out whether the same roof was paid for last year.

## On a storm morning

The parts that need reading and judgment are already done: does the story fit the papers, the policy and what happened to this home before?

## What the user sees

On `RB-7835`:

> **The same slope was paid for in 2025.** Claim `JVM-CL-255019` paid $5,980 for 12 squares on the north slope. There is no repair record, and the new estimate is also for 12 squares on the north slope. A repair invoice from 2025 would clear this up.

## Acceptance criteria

- [ ] It compares the claim with four things only: its own papers, past claims on the same home, work done on the home, and the policy in force on 10/29/2026.
- [ ] Every finding names the records it rests on. A finding without a record is dropped.
- [ ] It looks for an innocent explanation before raising a question, and shows it if there is one. On `RB-7829` the same slope was also paid for before, but it was repaired, so no question is raised.
- [ ] Policy wording is quoted word for word from the version in force on the loss date, using the Week 2 search. It never says whether something is covered.
- [ ] The search finds the wording for all 100 storm claims. For 70 of them the documents are in the new storm folder, which the app doesn't search yet.
- [ ] Cover added after the storm isn't treated as in force. On `RB-7828` the water backup cover started on 11/05.
- [ ] Coverage amounts come only from the copy frozen on the claim. Unknown amounts stay unknown.
- [ ] If a lookup fails, the page says what couldn't be checked. It never says that nothing was found.
- [ ] Every lookup is saved and shown, as in W3-02.

## How to check

These should each raise one clear question:

- `RB-7805`: the photos show a garage, not the carport that was reported.
- `RB-7807`: the house in the photo isn't the two-story brick house in the report.
- `RB-7821`: the claim is for a fence. The estimate adds kitchen cabinets and a countertop.
- `RB-7825`: the customer first says it all came down that night, then says a corner had been hanging since the summer.
- `RB-7836`: water came in at the door from the creek, with no opening in the roof or walls.

## Out of scope

Makers' warnings about faulty shingles and skylights. The records are here and would be useful, but they need links between many products, so they fit next week's work better.
