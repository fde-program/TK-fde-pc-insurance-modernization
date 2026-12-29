# W4-04 · Flag what doesn't add up

**Status:** Approved by Bea Lindqvist, 12/29 · **For:** adjusters · **Size:** M · **Depends on:** W4-02

## Who it helps

Adjusters, and the company when a claim that doesn't add up would have slipped through.

## On a storm morning

Dates, totals and repeats that don't match are already pointed out, with the two records side by side.

## What the user sees

On `RB-7823`:

> **The total doesn't match its lines.** Estimate `JVM-EV-262032` lists $1,310 and $170, which is $1,480. Its total says $4,480.

## Acceptance criteria

- [ ] These checks are fixed rules in code, not AI, so the same claim always gives the same flags:

| Check | Example in the storm claims |
| --- | --- |
| A photo taken before the storm | `RB-7801`: taken 10/27, two days before |
| The same photo on two claims | `RB-7805` and `RB-7809` |
| A total that doesn't match its lines | `RB-7823`: $1,480 or $4,480 |
| The same invoice number with a new amount | `RB-7833`: $1,240, then $2,240 |
| Repair work dated before the storm | `RB-7830`: invoice dated 10/14 |
| Reported later than the policy asks | `RB-7808`: day 68, and the policy says 60 days |
| Cover raised just before the storm, and the claim needs it | `RB-7813`: other structures went from $40,000 to $65,000 three days before, and the estimate is $58,200 |

- [ ] Each flag names both records, says what doesn't match, and suggests what would clear it up.
- [ ] A flag is a question for the adjuster. It never says fraud, dishonest or suspicious, and it never affects the claim's status.
- [ ] When a later paper explains a flag, the flag stays on the file, marked "explained", with that paper.
- [ ] Things that are normal after a storm are not flagged by themselves: a home bought just before, the same roofer or wording on many claims, neighbors with the same damage, or two quotes.
- [ ] When two claims share a photo, each shows only the other claim's number. No details of the other customer appear.
- [ ] A photo with no date stored in it is reported as "date unknown". It is never treated as fine or as a problem.

## How to check

These look odd but have an explanation, so they must not end as open flags:

- `RB-7814`: the invoice date is before the storm. The contractor says it's a typing mistake.
- `RB-7816`: the customer sent the wrong invoice, then the right one.
- `RB-7819`: cover went up ten days before, but the estimate is far below either limit.
- `RB-7803`, `RB-7806` and `RB-7824`: homes bought in the days before the storm.

## Working assumption

A photo's date comes from the camera, which can be wrong. The flag says so.
