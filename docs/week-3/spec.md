# Week 3 · See what's missing, and draft the next step: spec and user stories

The ask: *"Could you give them an assistant that looks at a claim, tells them what's missing, and drafts the request?"* It has to work on every claim, including the ones partners send overnight.

The tickets are [W3-01 to W3-10](../tickets/README.md), approved by Luis Ortega on 12/23. How it's built is in the [design](design.md). How to show it is in the [demo script](demo.md).

## Problem

Before every request, an adjuster compares the coverage, the evidence and the claim's status by hand, then writes much the same note again. On a busy morning that is slow, and it goes wrong in ways a customer notices: asking for something we already hold, asking twice, or writing to a claim that is already decided.

Overnight partner claims are harder. No person is recorded as reporting them, and sometimes the partner sends a second version that never reaches the claim.

## What people have told us

| Who | What they said | What it means for the build |
| --- | --- | --- |
| Dana Whitfield | "It suggests, my adjusters decide." | An adjuster approves every note. The assistant has no way to approve or send |
| Dana Whitfield | It never approves or denies a claim. | A draft that hints at cover, payment or a decision is not shown. Nothing here changes a claim's status |
| Dana Whitfield | It never gives itself more access than it started with. | Five read-only lookups on one claim, fixed before it starts |
| Dana Whitfield | "I want to be able to see what it looked at." | A list on the page, written by the app as each lookup runs, and saved |
| Kwame Asante (AI platform) | There is no list of documents by type of loss. Record the assumption and carry on. | Two verified records for every type of loss |
| Week 2 demo feedback | Use the page width, less scrolling. | What's missing comes first on the claim page, beside who reported it. The draft sits beside what it looked at. Policy search and "Ask about this claim" start closed |

## Goals

1. An adjuster sees the one next item on any claim without working it out.
2. One click gives a draft that is safe to edit and approve.
3. The adjuster can always see what the assistant looked at, today and later.
4. When something can't be read, the page says so, and the customer isn't asked to fill a gap that is ours.
5. We can show, claim by claim, how often the drafts are right.

## Out of scope this week

- Sending anything ([why](sending-by-itself.md)).
- Approving, denying, or changing a claim's status.
- Storing customer contact details.
- Recovering the details a partner sent in a second version.
- Working across several claims at once.

## User stories

**S1. What's missing.** As an adjuster, I want to see the next item first, with why it matters and who acts, so I don't compare records by hand. ([W3-01](../tickets/W3-01-see-whats-missing-on-a-claim.md))
- On `JVM-CL-260015`, the driver statement we already hold comes first: check it, before asking for more.

**S2. One click, and I can see what it read.** As an adjuster, I want the assistant to look the claim up for me. As Dana, I want to see every lookup it made. ([W3-02](../tickets/W3-02-the-assistant-looks-the-claim-up-itself.md))

**S3. A draft I can edit.** As an adjuster, I want a short note for the next item, so I don't start from an empty page. ([W3-03](../tickets/W3-03-draft-the-next-step-note.md))
- If the customer acts, it's a request. If we act, it's an internal note.

**S4. Overnight partner claims.** As an adjuster, I want to know a claim came from a partner and choose who to ask, so nobody writes to a computer system. ([W3-04](../tickets/W3-04-who-reported-it-and-who-the-request-goes-to.md))
- On `JVM-CL-260017`, the page warns that the partner later sent different details.

**S5. Older and decided claims.** As an adjuster, I want to be told what isn't known, and never draft a request on a decided claim. ([W3-05](../tickets/W3-05-older-and-decided-claims.md))
- On `JVM-CL-250902`, the dwelling limit and deductible show as unknown, never as today's policy amounts.

**S6. I approve every note.** As an adjuster, I stay responsible for what a customer receives. ([W3-06](../tickets/W3-06-the-adjuster-approves-every-note.md))

**S7. Don't ask twice.** As a policyholder, I don't want the same request again as if it were new. ([W3-07](../tickets/W3-07-remember-what-we-already-asked-for.md))

**S8. Honest when it can't.** As an adjuster, I want to know when something couldn't be read. As Kwame, I want it to stop at its limits. ([W3-08](../tickets/W3-08-when-a-lookup-fails-or-the-ai-goes-off-track.md))

**S9. Prove it.** As Dana, I want every test claim listed with what was expected, what it drafted and every mistake. As compliance, I want proof that names and addresses never reach the AI. ([W3-09](../tickets/W3-09-prove-the-drafts-are-right.md))

## Requirements

| # | Requirement | How it's checked |
| --- | --- | --- |
| R1 | What's missing is decided by fixed rules, never by the AI | [test_missing_items.py](../../tests/test_missing_items.py) |
| R2 | The assistant can only read, and only this claim | [test_request_agent.py](../../tests/test_request_agent.py) |
| R3 | A draft is shown only if it passes every check. Otherwise the standard draft is shown, with the reason | [test_request_draft.py](../../tests/test_request_draft.py) |
| R4 | On a partner claim, the adjuster must choose who the request is for | [test_request_recipient.py](../../tests/test_request_recipient.py) |
| R5 | Only an adjuster can approve. Approving saves the exact text, sends nothing and changes no status | [test_request_approval.py](../../tests/test_request_approval.py) |
| R6 | It remembers approved requests only, per claim | [test_request_memory.py](../../tests/test_request_memory.py) |
| R7 | A failed lookup never produces a draft, and the run is still saved | [test_request_agent.py](../../tests/test_request_agent.py), [test_demo_failed_run.py](../../tests/test_demo_failed_run.py) |
| R8 | No name, address or `AS400` reference reaches the AI. None of them, and no draft, is logged | [test_request_eval.py](../../tests/test_request_eval.py), [test_request_agent.py](../../tests/test_request_agent.py) |

## Measures of success

On our test claims, counted apart: missing items it failed to ask for, items it asked for needlessly, and drafts that broke a rule. Five things must be zero: a request on a decided claim, a guessed amount, a hint at a decision, a draft to a system account, and private details sent to the AI. The latest numbers are in the [demo script](demo.md#results).

Once adjusters use it, the measure that matters is how often they approve a draft without changing it. We don't record that yet.

## Working assumptions

They are listed with the [open questions for Dana](questions-for-dana.md).
