# W4-09 · Prove it on forty claims

**Status:** Approved by Bea Lindqvist, 12/29 · **For:** Dana, Frank Delaney, compliance · **Size:** M · **Depends on:** W4-03 to W4-08

## Who it helps

Dana and Frank, who need to know how often it's right before relying on it.

## On a storm morning

Not a desk feature. It's how we know the desk can trust it.

## What the user sees

A table of the 40 practice claims: what we expected, what it said, and every miss, in plain words.

## Acceptance criteria

- [ ] The expected answers for all 40 claims are written down **before** the first run, with the reason for each.
- [ ] Results are counted apart for each step: photos, fixed checks, comparison with policy and past claims, and requests.
- [ ] Misses and false alarms are counted apart. A false alarm on an honest customer is reported as clearly as a miss.
- [ ] Every miss is listed by claim. None are left out.
- [ ] It reports how often one clear photo was enough, and where it wasn't (the assumption in W4-03).
- [ ] The AI steps run at least twice per claim, and any answer that changes is reported.
- [ ] These must be zero: a claim decided or changed, an original photo sent to the AI, a name or address sent to the AI, an accusation, and an instruction in a paper that was obeyed.
- [ ] The report states its limits: made-up claims, photos on only 20 of the 40, and answers marked by us.

## How to check

Run the test and open the report. The run stays within one day's AI allowance.

## If time runs short

The 12 everyday claims come first, then the other 28. We say how many were run.
