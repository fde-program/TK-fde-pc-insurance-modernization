# Week 3 · Demo script and results

For Dana Whitfield (Claims Operations), Luis Ortega and the program reviewers. Ticket: [W3-10](../tickets/W3-10-week-3-demo-and-read-out.md). Rehearsed on 12/23/2026 on a fresh database with the real AI. All data is fictional.

The question for the week: *could an assistant look at a claim, tell adjusters what's missing, and draft the request?*

## Before you start

```bash
uv sync --locked --group dev
uv run python -m scripts.reset_db          # fresh database
uv run python -m scripts.pressure surge    # the overnight partner claims arrive
uv run python run.py                       # http://127.0.0.1:8765/welcome
```

- Choose **Work as Eli** (claims adjuster).
- In a second terminal, for scene 5: `uv run python -m scripts.demo_failed_run`.
- The drafts need the program gateway set up in `.env`. Without it, every scene still works with the standard draft, and the page says the AI was not used.
- The AI's wording changes a little each time. If the app refuses an AI draft, the page says so and shows the standard one. That is worth showing, not hiding.

## The scenes (about 10 minutes)

| # | Claim | Do | Point out |
| --- | --- | --- | --- |
| 1 | `JVM-CL-260016`, no evidence yet | **Prepare the next step**. Choose Policyholder, change a line, **Approve** | The next item is worked out by fixed rules. The draft asks only for that. **What it looked at** sits beside it. After approving: "Not sent", and the status is still Submitted |
| 1b | Same claim | **Prepare the next step** again | It's now a reminder, with the date we first asked. It remembers only what an adjuster approved |
| 2 | `JVM-CL-260015`, evidence waiting | **Prepare the next step** | We already hold the driver statement, so it writes to our reviewer and doesn't ask the customer |
| 3 | `JVM-CL-260017`, overnight partner claim | **Prepare the next step**. Try **Approve** before choosing, then pick the partner | No person is recorded, and the partner sent a second, different version. Approve stays off until the adjuster chooses. The partner's note has no policyholder details |
| 4 | `JVM-CL-250902`, decided before the move | Just open it | Already decided, so there is no button and no draft. The dwelling limit and deductible were never migrated, so they show as unknown |
| 5 | `JVM-CL-260016` on the failed-run copy, <http://127.0.0.1:8766/claims/JVM-CL-260016> | **Prepare the next step**. Then open the same claim in the normal app, under **Earlier runs** | One lookup is broken on purpose. No draft, and the page says it's a problem on our side. The run still left its record |

Then show the [results](#results), and close with [should it send by itself?](sending-by-itself.md) and the [open questions](questions-for-dana.md).

## What the page said (12/23/2026)

**Scene 1**, written by the AI:

> Dear Riley North, we are working on a claim for water damage in your kitchen from a supply line that released water into the cabinet and flooring area on October 28, 2026. To move the claim forward, please send us two documents or photos showing what happened or what was damaged, such as photos of the affected cabinet and flooring, or a photo of the broken or leaking supply line. Thank you for your help.
>
> **What it looked at:** 1. What's missing: claim record. 2. Earlier requests: nothing has been asked for on this claim before. 3. Evidence list: no evidence recorded on this claim. 4. Claim and frozen coverage: claim record, frozen coverage.

The AI wrote `[policyholder]`. The app filled in the name afterwards.

**Scene 1b**, the reminder:

> **This is a reminder.** It was first asked for on Dec 23, 2026. The app doesn't know whether that request was sent, so check first.
>
> […] We first asked for this on December 23, 2026, and to move the claim forward we still need two documents or photos […]

**Scene 2**, an internal note:

> Internal note for our evidence reviewer: the next item on claim JVM-CL-260015 is to check JVM-EV-260043, the driver statement the customer provided, which is received but not yet verified. […] No new request should go to the customer for this item. Once it is verified, the claim will still need one more verified evidence record before decision review.

**Scene 3**, the note if the adjuster picks the partner. It's always standard wording:

> About claim JVM-CL-260017, which came to us through your connection.
>
> You sent this claim again with different details. Those details are not on our record, so please send them to us and tell us which version is right.
>
> We also need two documents or photos showing what happened or what was damaged, if you have them. […]

**Scene 4**:

> This claim is already decided, so nothing is asked for.
>
> **For our team: Not migrated, so unknown: Dwelling, All perils deductible.** Check the archived Polaris form. Don't use today's policy amounts.

**Scene 5**:

> **Couldn't read the evidence, so nothing was drafted.** This is a problem on our side. It doesn't mean anything is missing from the customer.

And afterwards, in the normal app: "Eli Brooks. Stopped: a lookup failed", with the three lookups it made.

## Results

Run on 12/23/2026 on 13 test claims, three times each with the real AI. **These test claims are ours. Claims Operations has not reviewed them yet.**

```bash
uv run python -m scripts.eval_next_step                 # standard drafts, no network
uv run python -m scripts.eval_next_step --mode gateway  # and the real AI, twice per claim
```

| | Standard drafts | Real AI |
| --- | --- | --- |
| Runs | 13 | 39 |
| Drafts shown | 10 | 30 |
| Written by the AI | 0 | 28 |
| AI drafts the app refused, standard draft shown instead | 0 | 2 |
| Missing items it failed to ask for | 0 | 0 |
| Items it asked for needlessly | 0 | 0 |
| Drafts shown that broke a rule | 0 | 0 |
| A request on a decided claim, a guessed amount, a hint at a decision, or a draft to a system account | 0 | 0 |
| Name, address or `AS400` reference sent to the AI | 0 | 0 |
| Average per request | No AI | 2.0 AI calls, about 5,200 tokens |

On the other runs nothing was missing, so there was rightly no draft.

**What to be careful about:**

- The first runs were not clean. In the first, the app refused 9 of 20 AI drafts. A few drafts it did show had mistakes, such as asking for a second estimate, or telling the customer that a rejected estimate was on file. We tightened the AI's instructions and the app's checks until the runs were clean, **on these same claims**. Real claims may still turn up something new.
- The checks catch known patterns, not every bad sentence. That is why an adjuster reads every draft.
