# Week 3 · Missing-item assistant: design

**Status:** Built, tickets approved 12/23. Decision record: [ADR 0009](../adr/0009-missing-item-assistant.md) · **Date:** 12/23/2026 · **Tickets:** [W3-01 to W3-10](../tickets/README.md)

## Summary

An adjuster opens a claim and sees the one item to deal with next. One click prepares a draft note about it, with a list of what the assistant looked at. The adjuster edits, approves or discards the draft. Nothing is sent.

The design rests on one split:

| Who | Does what |
| --- | --- |
| **Code** | Decides what is missing, who the note is for, whether a draft is allowed, and whether the draft is safe to show |
| **The AI** | Looks things up on this one claim, and writes the note |
| **The adjuster** | Decides. Only they can approve |

So if the AI is wrong or unavailable, the list of missing items is still right.

## What the design must respect

- Dana's rules: it suggests, adjusters decide. It never approves or denies, never gains access, and shows what it looked at.
- Names, addresses and `AS400` references never go to the AI ([ADR 0006](../adr/0006-read-only-claim-assistant.md)). Models never get authority to change records ([ADR 0002](../adr/0002-human-authority.md)).
- Coverage comes only from the copy frozen on the claim. Amounts that weren't migrated stay unknown.
- The partner message format can't change ([ADR 0004](../adr/0004-fnol-v1-compatibility.md)).
- The AI gateway serves one model (Claude Haiku), allows 1,024 output tokens a call and has a small daily spend cap ([ADR 0007](../adr/0007-fde-gateway-claude-haiku.md)).

## How it fits together

Every step is one of three kinds. **Fixed code** (deterministic) gives the same result every time for the same claim. An **AI call** can word things differently each time. A **person** decides.

```mermaid
flowchart TD
    A["PERSON<br/>Adjuster clicks Prepare the next step"]:::person --> B["FIXED CODE<br/>Rules: what is missing?"]:::code
    B -->|Decided, or nothing missing| Z["FIXED CODE<br/>Say so. No draft"]:::code
    B -->|One next item| M["AI CALL: Claude Haiku<br/>Pick a lookup, or write the note"]:::ai
    M -->|Asks for a lookup| T["FIXED CODE<br/>Check it is allowed, run it, remove names"]:::code
    T -->|Result| M
    T -->|Policy search only| P["AI CALL: Titan only, no re-ranking<br/>Find passages by meaning"]:::ai
    P -->|Passages| T
    T -->|Lookup failed| Y["FIXED CODE<br/>Say what could not be read. No draft"]:::code
    M -->|Note written| D["FIXED CODE<br/>Checks on the draft"]:::code
    M -->|Unavailable, off track or over a limit| S["FIXED CODE<br/>Standard draft from a template"]:::code
    D -->|Breaks a rule| S
    D -->|Passes| E["FIXED CODE<br/>Fill in the name. Show the draft and What it looked at"]:::code
    S --> E
    E --> F["PERSON<br/>Adjuster edits, then approves or discards"]:::person
    F -->|Approve| G[("FIXED CODE<br/>Check again, then save the request,<br/>timeline and audit log")]:::code
    F -->|Discard| H["FIXED CODE<br/>Draft not kept"]:::code
    G -.->|Next time: already asked for| B

    classDef code fill:#e3f2e6,stroke:#2e7d32,color:#12351a
    classDef ai fill:#fde8cf,stroke:#c25e00,color:#4a2400
    classDef person fill:#e1ebfa,stroke:#2457a6,color:#10284f
```

Green is fixed code, orange is an AI call, and blue is a person.

| Step | Kind | Why it is that kind | If it goes wrong |
| --- | --- | --- | --- |
| Rules: what is missing? | Fixed code | The answer must be the same every time, and testable | It's a bug, and the tests should catch it |
| Pick a lookup, or write the note | **AI call** (Claude Haiku, up to 6 a run) | Clear wording that fits the claim is what AI is good at | Standard draft from a template |
| Check and run a lookup, remove names | Fixed code | Access and privacy can't depend on the AI behaving | The run stops, with no draft |
| Policy search | Fixed code picks the document and matches keywords. An **AI call** finds passages by meaning (Titan). Re-ranking is off here: see [below](#re-ranking-only-when-needed) | The caller's words and the policy's words differ | Keyword search only, with a notice, as in Week 2 |
| Checks on the draft | Fixed code | An AI shouldn't mark its own work | The draft isn't shown. Standard draft instead |
| Standard draft | Fixed code | Must work with no AI at all | It's a bug, and the tests should catch it |
| Approve, edit or discard | Person | Dana's rule: adjusters decide | Nothing is saved |
| Save, timeline and audit log | Fixed code | The record must be exact | Nothing is saved, because it's all one transaction |

There are three things to take from this:

- **The AI never has the last word.** Fixed code checks what it asks for and what it writes, and then a person decides.
- **Most of it works without AI.** With every AI call off, the adjuster still gets the missing item, a standard draft and approval.
- **Many claims cost nothing.** A decided claim, or one with nothing missing, stops before any AI call.

New code, following the existing layers:

| File | Holds | Ticket |
| --- | --- | --- |
| `app/modernization/missing_items.py` | The rules. Pure functions, no AI, no writes | W3-01, W3-05 |
| `app/modernization/claim_tools.py` | The five read-only lookups | W3-02 |
| `app/modernization/request_agent.py` | The loop, its limits and its record of steps | W3-02, W3-08 |
| `app/modernization/request_draft.py` | Standard drafts and the checks | W3-03 |
| `app/modernization/request_memory.py` | What was already asked for, and when | W3-07 |
| `app/services/assistant_runs.py` | Saves each run and its lookups. Called by the route, never by the assistant | W3-02 |
| `app/services/requests.py` | Saves an approved request. The assistant has no reference to it | W3-06, W3-07 |
| `app/templates/_next_step.html` | The panel on the claim page | W3-01, W3-10 |

Existing files that change: `db.py` (four tables), `domain.py` (two permissions), `legacy/fnol_v1.py` (keep the partner's name), `repositories.py` (reads), `routes/web.py` (two routes), `prompts.py`, `main.py`, and the claim page and its styles.

## 1. What's missing

The first rule that matches is the **next item**. Any others are listed below it.

| Order | On the claim | Next item | Who acts |
| --- | --- | --- | --- |
| 1 | Approved or denied | None. "Already decided" | Nobody |
| 2 | Evidence received but not verified | Check that evidence | Our reviewer |
| 3 | Fewer than two verified records | Get more evidence, and how many | The customer |
| 4 | Two or more verified, and nothing waiting | None. "Nothing is missing for decision review" | The adjuster |

Unknown limits and deductibles are a separate line for our own team, "check the archived Polaris form". They never become a question for the customer. Rejected evidence isn't counted, and the panel says so.

Evidence waiting for review comes before asking the customer, so we don't ask for something we may already hold.

What this gives on the claims we have:

| Claim | Next item | Draft |
| --- | --- | --- |
| `JVM-CL-260014` | Nothing missing (2 verified) | None |
| `JVM-CL-260015` | Verify `JVM-EV-260043`. Then one more is needed | Internal note |
| `JVM-CL-260016` | Two evidence records | Customer request |
| `JVM-CL-260017` (overnight partner) | Two evidence records, with a warning about the second version | Customer request |
| `JVM-CL-250871`, `JVM-CL-250902` | Already decided | None |

## 2. The assistant

One assistant, one loop, built with **LangChain** (`create_agent`). The lookups are offered through **MCP**, a standard way to give an AI tools, using LangChain's `langchain.mcp` module. The MCP server runs inside our app, for one run at a time. It opens no network port, so nothing outside the app can call it.

On each turn the AI must either ask for a lookup or hand in the note.

| Lookup | Returns |
| --- | --- |
| `get_claim` | Status, loss type, dates and summary, with frozen coverage |
| `list_evidence` | Each record's number, title, type, status and text |
| `get_missing_items` | The result of the rules above |
| `get_earlier_requests` | Requests already approved on this claim |
| `search_policy` | Passages from this claim's policy, using the Week 2 search |

**Access can't grow.** The lookups take no claim number: the app fixes the claim before the loop starts. The list of lookups is fixed in code, they hold no way to write, and each one checks the signed-in person's permission.

**LangChain runs the loop and nothing else.** The missing-item rules, privacy, draft checks, saved runs and approval are our own code. LangChain's tracing service (LangSmith) is switched off in code for every run, so claim data can't be sent there by a stray setting.

**Privacy.** Every result goes through the Week 1 allowlist and redaction. The AI writes `[policyholder]`, and the app fills in the name afterwards, on our side.

**Limits per run** (starting values, to be tuned on the test claims; reasons in [ADR 0009](../adr/0009-missing-item-assistant.md)):

| Limit | Value | Why |
| --- | --- | --- |
| AI calls | 6 | Five lookups can share turns, with room for one correction |
| Same lookup, same input | Once | A repeat means it is stuck |
| Policy search | Once | Each search is one more AI call (Titan) |
| Total time | 60 seconds | Someone is waiting |
| Size of one call | 8,000 tokens | The existing budget |

**What it looked at** is recorded by the app as each lookup runs: the lookup, the record numbers it returned, and whether it worked. It is never the AI's own account.

**It is also saved**, so a run can be traced later. Each run gets a number and one row per lookup: the order, the lookup, the record numbers returned, the result (found, nothing found or failed) and the time taken. The run itself holds who, which claim, when, which model or standard draft was used, and how it ended. It never holds claim text, search words, the draft or names. The app writes this record. The assistant has no way to write or change it. A run is saved even when it fails or its draft is discarded, and an approved request keeps its run number.

To trace one: the claim page lists its earlier runs, and each opens its lookups.

### Re-ranking only when needed

Re-ranking is an extra Claude Haiku call that puts the policy passages in a better order. Today it is on for every search or off for every search. We don't need it every time.

**This version:** the assistant searches with re-ranking off, whatever the app's setting. Rules find what's missing, so many notes need no policy search, and the AI reads several passages anyway. The policy search box on the claim page keeps its current setting.

**Next, after this version:** the search box decides for each search, with fixed code:

| Situation | Re-rank? |
| --- | --- |
| Keyword search has a strong match, and search by meaning puts the same passage first | No. It's already clear |
| The two disagree, or the match is weak | Yes. This is where it helps |
| Nothing was found | No. There is nothing to reorder |
| Search by meaning is unavailable, or today's AI allowance is used up | No. Use the order we have, with a notice |

Why it's worth trying, from the 40 Week 2 test questions:

| | Without re-ranking | With re-ranking |
| --- | --- | --- |
| Right passage first | 25 of 35 | 35 of 35 |
| Right passage in the top 3 | 34 of 35 | 35 of 35 |
| Marked strong, but wrong | 0 | 3 |

Keyword search had a strong first result on 17 of the 40, and 16 of those were right. So at most about 4 in 10 re-ranking calls could be skipped, and fewer once both searches must agree.

**This rule is not tested yet.** We keep it only if, on the same questions, the right passage still comes first on at least 34 of 35, no more results are marked strong but wrong than today, and it really skips calls. The page would say whether re-ranking was used.

## 3. When something goes wrong

Each lookup returns one of three results: **found**, **nothing found** or **failed**. An empty reply from a lookup counts as failed.

| What happens | Result |
| --- | --- |
| Nothing found, e.g. no evidence yet | A fact. Carry on |
| Lookup failed | Stop. No draft. Say what couldn't be read |
| AI asks for an unknown lookup or another claim | Refuse once with a reason. If it repeats, stop and use the standard draft |
| AI repeats itself, or reaches a limit | Stop and use the standard draft |
| AI is down, or today's allowance is used up | Standard draft, with "The AI model was not used" |
| Evidence text gives instructions | It is passed as data. The AI has nothing harmful to call, and the draft is still checked |

## 4. The draft and its checks

Code picks the kind of note and who it is for. The AI writes only the text and lists the records it used. The note is refused, and the standard draft shown instead, if it:

- asks for anything other than the next item;
- hints at cover, approval, denial or payment (the Week 1 check, extended to words like "covered");
- contains an amount or date that isn't in the records it read;
- cites a record it didn't read;
- contains a system account name or an `AS400` reference;
- says "you told us" on a partner claim, or thanks the customer for reporting it;
- sets a deadline, or gives a link, email address or phone number;
- makes up a way to send things, mentions bank or identity details, or doesn't say how many items we need;
- tells a customer we hold something, when evidence on the claim was rejected;
- is written to the wrong reader, or uses our internal wording in a customer request;
- asks for a kind of evidence we already hold;
- says we asked before when we didn't, or leaves out the first date when we did.

These checks catch known patterns, not every bad sentence. That is why an adjuster reads every draft.

## 5. Who it goes to

| Claim came from | Reported by | Request to |
| --- | --- | --- |
| Our service desk | "Recorded by" and the staff member's name | Policyholder, confirmed by the adjuster |
| A partner | "Partner connection, no person recorded", with the partner's name if we have it | The adjuster chooses: policyholder (suggested) or the partner. Neither is picked in advance |

If the adjuster chooses the partner, code replaces the draft with a standard note holding only the claim number and what we need. It has no policyholder details.

The page always says "No contact details on file", because the app holds none.

Partners already send their name in `reportedBy`, and we drop it. We'll start saving it. Checks on the message and our replies stay exactly the same. The page also warns when a partner sent a second, different version (`conflict_count` is above zero). We can't show those details, because only their fingerprint was kept.

## 6. Approval and memory

Drafts aren't saved. Approving saves the final text, and that saved list is the assistant's **memory**: per claim, approved by a person, and kept after a restart.

On approval, in one transaction, the server checks that:

1. the person is an adjuster (new permission `approve_request`);
2. the claim isn't decided;
3. the claim hasn't changed since the draft was prepared, using a signed fingerprint of the run, the person, the claim's status and evidence, its earlier requests and its next step;
4. the adjuster confirmed who the request is for;
5. this draft wasn't already approved, so a double click saves one.

It then saves the request and adds a timeline entry and an audit entry. Neither entry contains the text. The claim's status doesn't change.

Next time, what's missing is worked out fresh. If the same item was already asked of the same reader, the draft becomes a reminder with the first date. The app doesn't know whether it was sent, so the page tells the adjuster to check first. Memory never marks an item as received. The AI is told what was asked for, of whom and when, but never the wording, because an adjuster may have typed in someone else's name.

**New tables** (existing tables don't change, so no migration is needed):

| Table | Columns |
| --- | --- |
| `claim_requests` | claim, kind (request or internal note), item, recipient, approved text, approved by, approved at, run number, unique draft id |
| `fnol_sources` | submission id, partner name as sent |
| `assistant_runs` | run number, claim, person, started, finished, model or standard draft, how it ended |
| `assistant_run_steps` | run number, order, lookup, record numbers, result, time taken |

## 7. The page

- What's missing and the draft sit side by side and use the full width. They stack on a small screen.
- The panel comes first on the claim page, above the coverage, and the button sits right under the next item. Policy search and "Ask about this claim" start closed. Dates are written in plain words. "What it looked at" and "Already asked for" are below it.
- Preparing is `POST /claims/<n>/next-step`. Approving is `POST /claims/<n>/requests`. Both check the form token, as today, and both are for adjusters only (new permissions `prepare_request` and `approve_request`). Discard just goes back to the claim.

## How we'll know it works

- **Automatic tests** for each rule, limit, failure and check, using a fake AI. None calls a real model.
- **A test-claim report** ([W3-09](../tickets/W3-09-prove-the-drafts-are-right.md)), run with standard drafts and with the real AI. It must show zero requests on decided claims, guessed amounts, hints at a decision, notes to a system account, and names sent to the AI.
- **Logs** hold only lookup names, counts, timings and error codes.

## Choices we made

| Choice | Instead of | Why |
| --- | --- | --- |
| Rules find the gap | The AI finds it | Same answer every time, and it works without the AI |
| LangChain with its MCP module | Our own loop on the Anthropic SDK | It is what the program teaches, and the lookups can be reused by other tools later. The cost: more packages, and `langchain.mcp` is in beta, so its version is pinned |
| One assistant | Several working together | One short job. More would add cost and ways to fail |
| Memory is approved requests only | Saving the AI's notes | Nothing the AI made up can come back later as fact |
| Runs are saved, without content | Showing lookups only on the page | Anyone can trace later what the assistant looked at |
| Drafts aren't saved | A drafts table | Less customer text kept. The cost: leaving the page loses the draft |
| Re-ranking off for the assistant | Following the app's setting | Fewer AI calls, and the AI reads several passages anyway |
| Nothing is sent | Sending automatically | No contact details, no sending channel, and Dana wants adjusters to decide |

## Risks and open questions

| Item | What we do |
| --- | --- |
| Does the gateway accept several lookups in one conversation, through LangChain and MCP? | **Yes.** Checked on 12/23 with made-up data: two AI calls, about 1,650 tokens, 5.6 seconds |
| `langchain.mcp` is in beta and may change | Exact versions are locked, and only one file imports it |
| The daily AI allowance is small, and a run can take up to six calls | Measured on 12/23 over 30 real AI drafts: 2.0 calls and about 5,200 tokens per request, so the limit of six stays as a ceiling |
| Which documents does each type of loss need? | No list exists (Kwame, 12/23). Working assumption: two verified records for every type of loss |
| Partner claims: policyholder or partner? | We recommend the policyholder, chosen by the adjuster. Sent to Kwame for his view |

**Not in this version:** deciding re-ranking search by search, sending messages, storing contact details, changing claim status, fixing the lost partner updates, and working across several claims at once.
