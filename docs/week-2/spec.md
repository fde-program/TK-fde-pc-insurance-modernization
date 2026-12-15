# Week 2 · Find the right policy wording, then prove it: spec and user stories

Proposal for the Week 2 ask from Claims Operations: *"Could you make finding the right part of a claim's policy less painful, and show me how we'd know it's actually finding the right thing?"* The tickets are in [docs/tickets](../tickets/README.md) (W2-01 to W2-10). Tomás Reyes approves or returns each one. What we found in the data is in [data findings](data-findings.md).

## Problem

Adjusters search the same policy twice, because callers and policies use different words. A caller says "water came through the ceiling". The policy says "sudden and accidental discharge of water", and somewhere else it excludes "continuous or repeated seepage". Searching for the caller's words finds neither passage.

Finding a passage is only half the job. The passage has to come from the right document: this claim's policy, and the version of it in force on the loss date. Most of our homeowners policies share almost identical wording. So a search can return a passage that looks right and still comes from another customer's policy, or from a version that didn't apply yet.

## What people have told us

| Who | What they said | What it means for the build |
| --- | --- | --- |
| Claims Operations sponsor | "Adjusters repeat searches when the caller's words and the policy's words differ." | Search by meaning, not only by shared words. Measure it on questions written the way callers talk. |
| Claims Operations sponsor | "The contractor's test questions all pass, and since January every policy is in Polaris." | Neither holds as stated (see [data findings](data-findings.md)). The contractor's 3 questions search claim evidence, not policy wording, and one policy in Polaris has no policy document. |
| Gareth Holloway, Policy Library | Show which document and passage comes back, and whether he'd recognise it as the right page. Show the ones that came back wrong, one by one. Show that no other policy's page ever turns up, even when the wording is nearly the same. Say what happens when a search finds nothing. | Every result names the document, version, section and passage. The evaluation lists every case with what came back, not one average score. Isolation is enforced in code and tested on every claim. "Nothing found" is a result in its own right. |
| Dana Whitfield, Claims Operations | Reads the week's emails to check the work still fits what the business needs. | The weekly email shows the results table and the misses in plain language. |

## Goals

1. An adjuster finds the right passage of the claim's own policy in one search, using the caller's words.
2. Every passage shown names its document, version and section, so a person can check it.
3. We can show, case by case, where the search is right and where it's wrong.
4. A search on one claim never returns another policy's document.

## Out of scope this week

- Recommending approve, deny or payment amounts. The assistant stays read-only.
- Reading limits or deductibles from a policy document. Amounts still come only from the claim's frozen coverage snapshot.
- Searching across all policies, for example for the policy library team. This week every search is scoped to one claim.
- Fixing the gaps in the policy data. They are reported in [data findings](data-findings.md) for the policy library to decide.

## Requirements

| # | Requirement | How we'll check it |
| --- | --- | --- |
| R1 | A search on a claim looks only at that claim's policy, in the version in force on the loss date. The filter runs before ranking, not after. | A test runs every seeded claim with every evaluation question and fails if any result belongs to another policy or another version. |
| R2 | Each result shows the document id, the version and its effective date, the section heading and the passage text. | Unit tests on the result shape. A screenshot in the demo script. |
| R3 | Only the policy *wording* is searchable. The declarations page, which holds the name, address and amounts, is never indexed, embedded or shown. | A test over all 215 documents: no searchable passage contains a policyholder name, an address or an `AS400-*` reference. |
| R4 | The caller's words are redacted the same way as Week 1 questions before they are searched or sent to a model. | Tests reuse the Week 1 redaction cases. |
| R5 | When nothing relevant is found, the result says so. It never shows the "closest" passage as if it were an answer. | Evaluation cases with no answer in the policy. |
| R6 | Search by meaning uses Titan embeddings through the FDE gateway. Each distinct passage is embedded once and cached outside the repository. Without a key, keyword search still works. | A test with no key. A cache test: a second run sends no embedding requests. |
| R7 | The claim assistant cites the exact passage it used, as `document#section`. | Week 1 citation checks, extended to policy passages. |
| R8 | Nothing is logged except counts, timings and ids. No queries, passages or answers. | Log tests, as in Week 1. |

## Measures of success

Reported per search method (keyword, meaning, combined), per case, with every miss listed:

- **Found in the top result** and **found in the top 3**: the expected passage is there.
- **Wrong document:** a passage from another policy or version. Must be **zero**, on every case.
- **Honest misses:** cases with no answer that correctly return "nothing found".
- **Caller-language gap:** the same questions asked in the policy's words and in a caller's words, to show what meaning-based search adds.

## User stories

**S1. Search the claim's policy in the caller's words.** As an adjuster on a call, I want to type what the caller said and see the passage of this claim's policy that deals with it, so I don't search twice.
- On `JVM-CL-260014`, "a tree came down on the garage" returns Coverage B (other structures) and the windstorm wording about trees thrown by wind.
- Each result shows the document, version, section and passage.

**S2. The right version.** As an adjuster, I want the wording that applied on the loss date, so I don't read a clause the policy didn't have yet.
- On `JVM-CL-260014` (loss 10/24/2026), results come from `JVM-DOC-HO-20481-2026`, not the amendment that took effect on 10/28/2026.
- On `JVM-CL-250871`, results come from the older 07/19 form, whose roof and claim-deadline wording differ from the current form.

**S3. Nothing found means nothing found.** As an adjuster, I want to be told when the policy says nothing about my question, so I don't act on a passage that only looks similar.

**S4. Never another customer's policy.** As the policy library manager, I want proof that a search on one claim can never return another policy's documents, even when the wording is the same.

**S5. See where it goes wrong.** As the policy library manager, I want every test question listed with what came back, right or wrong, so I can judge the search myself.

**S6. Answers cite the policy.** As an adjuster, I want the claim assistant to quote and cite the exact policy passage behind its answer, so I can check it in one click.

**S7. Keep personal details out.** As compliance, I want the declarations page (name, address) never indexed or sent to a model.

## Tickets

Sizes: S is under a day, M is 1–3 days. Dependencies are in brackets.

| Id | Ticket | Size | Depends on |
| --- | --- | --- | --- |
| [W2-01](../tickets/W2-01-search-this-claims-policy.md) | Search this claim's policy | M | |
| [W2-02](../tickets/W2-02-find-it-in-the-callers-words.md) | Find it in the caller's words | M | W2-01 |
| [W2-03](../tickets/W2-03-never-another-policys-documents.md) | Never another policy's documents | S | W2-01 |
| [W2-04](../tickets/W2-04-the-version-in-force-on-the-loss-date.md) | The version in force on the loss date | S | W2-01 |
| [W2-05](../tickets/W2-05-say-when-nothing-is-found.md) | Say when nothing is found | S | W2-02 |
| [W2-06](../tickets/W2-06-keep-names-and-addresses-out-of-the-search.md) | Keep names and addresses out of the search | S | W2-01 |
| [W2-07](../tickets/W2-07-our-own-test-questions-with-every-miss-shown.md) | Our own test questions, with every miss shown | M | W2-01 |
| [W2-08](../tickets/W2-08-answers-cite-the-exact-policy-passage.md) | Answers cite the exact policy passage | M | W2-02, W2-05 |
| [W2-09](../tickets/W2-09-what-we-found-in-the-policy-data.md) | What we found in the policy data | S | |
| [W2-10](../tickets/W2-10-week-2-demo-and-read-out.md) | Week 2 demo and read-out | S | all |

## Week plan

| Day | Work |
| --- | --- |
| Tue 12/15 | Tickets, spec and data findings sent to Tomás Reyes. |
| Wed 12/16 | W2-01, W2-04, W2-06, W2-03: passages, version, privacy and isolation, with keyword search. First test questions. |
| Thu 12/17 | W2-02, W2-05, W2-07: meaning-based search, "nothing found", the full results table. |
| Fri 12/18, by noon | W2-08, W2-10: assistant citations, demo on real claims, pull request to main. |

