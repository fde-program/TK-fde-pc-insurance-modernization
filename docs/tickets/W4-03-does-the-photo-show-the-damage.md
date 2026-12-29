# W4-03 · Does the photo show the reported damage?

**Status:** Approved by Bea Lindqvist, 12/29 · **For:** adjusters · **Size:** M · **Depends on:** W4-01

## Who it helps

Adjusters who lose half a storm morning chasing photos that don't show the damage.

## On a storm morning

Each photo already has a short note beside it: it shows the damage, it doesn't, or we can't tell.

## What the user sees

On `RB-7811`:

> **`STORM-11-P24` is too dark to use.** The report says siding is torn off the west wall. A clearer photo of that wall is needed.

## Acceptance criteria

- [ ] Every photo gets one of three answers: shows the reported damage, doesn't show it, or can't tell. Each has a one-line reason and names the photo.
- [ ] The answer is about what was reported: the same part of the home and the same kind of damage. A photo of other damage isn't enough.
- [ ] "Can't tell" goes to a person. It is never turned into yes or no.
- [ ] It says what can be seen. It never says why the damage happened, how old it is, what it costs or whether it's covered.
- [ ] If the photo and the report describe different homes or places, it says so in neutral words (W4-04).
- [ ] It sees only this claim's photos.
- [ ] Without the AI, photos are marked "not checked yet". They are never marked as fine.
- [ ] A claim with no photo is listed as needing one. That's 60 of the 100 storm claims.

## How to check

These are our own readings of the first 12 claims, to be tested against:

| Claim | Reported | What the photos show |
| --- | --- | --- |
| `RB-7801` | Ridge shingles, wet attic | Damaged roof, attic and house. The roof photo is dated two days before the storm (W4-04) |
| `RB-7802` | Two fence sections down | `P04` shows it. `P05`, sent later, shows the house and a car, not the fence |
| `RB-7803` | Shingles off the north slope | Shows it clearly |
| `RB-7804` | Kitchen cabinet soaked | Stained walls and heavy mold. No clear view of the cabinet |
| `RB-7805` | Tree across a **detached carport** | A tree across a driveway and a brick garage. No carport |
| `RB-7806` | Shingles off over the garage | Shows it |
| `RB-7807` | Front window, **two-story brick house** | A broken window close up, and a one-story house with dark siding |
| `RB-7808` | Gutters and fascia, east side | Shows it |
| `RB-7809` | Dented garage door | `P19` shows a crooked door. `P20` is the same picture as on `RB-7805` |
| `RB-7810` | Roof leak, then the ceiling came down | Shows both |
| `RB-7811` | Siding off the west wall | `P24` is too dark. `P25`, sent later, shows it |
| `RB-7812` | Part of the porch roof | Shows it, and possibly more damage than was reported |

## Working assumption

One photo that clearly shows the reported damage is enough to call the photos complete. Frank Delaney confirmed on 12/29 that nobody has a firm number, and called this a fair starting point to test. W4-09 reports how it holds up.
