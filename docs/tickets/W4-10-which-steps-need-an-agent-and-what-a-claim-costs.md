# W4-10 · Which steps need an agent, and what one claim costs

**Status:** Approved by Bea Lindqvist, 12/29 · **For:** Dana, Frank Delaney, AI platform · **Size:** S · **Depends on:** W4-09

## Who it helps

Dana and Frank, who pay for it and have to explain it.

## On a storm morning

Not a desk feature. It's our honest answer on where AI earns its place.

## What the user sees

One page with a table of every step, what kind it is and why, and the measured cost of one storm claim.

## Acceptance criteria

- [ ] Every step is named as one of four: fixed code, one AI call, an agent that chooses its own next lookup, or a person.
- [ ] Every AI step is compared with the simpler choice on the same claims. If the simpler one does as well, we use it.
- [ ] We say plainly which steps didn't need an agent.
- [ ] The cost of a storm claim is measured, not guessed: the usual claim, the most expensive one, and a storm night of 100. It uses dated prices.
- [ ] Cost is split by step, including photos, second checks after a reply, and retries.
- [ ] Each claim has a cost limit, and the page says what happens at that limit.

## Our starting view, to be tested

| Step | Kind |
| --- | --- |
| Hide private details, dates, totals, repeats, deadlines | Fixed code |
| Does this photo show the damage? | One AI call per photo |
| Does the story fit the papers, the policy and past claims? | Perhaps an agent, because what to look up next depends on what it finds |
| Write the request | One AI call, checked by fixed code |
| Approve a request, judge a finding, decide a claim | A person |

## How to check

Compare the page with the results from W4-09 and the saved cost of each claim.
