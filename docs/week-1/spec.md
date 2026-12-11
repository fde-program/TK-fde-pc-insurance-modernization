# Supervisor morning triage: spec, user stories and tickets

What I'd build next, based on Dana's Week 1 ask and the feedback in the Week 1 thread. This is a proposal to agree with Dana before Week 2 starts.

## Problem

Every morning claims supervisors read every evidence note on every open claim before they assign work. After a wind event that queue doubles. The desk can't stop, so nothing we add may slow it down or change a claim.

## What people have told us

| Who | What they said | What it means for the build |
| --- | --- | --- |
| Dana, Claims Operations | "Show me something quick." "Can't get in the desk's way." "The data's clean." | Read-only and opt-in. A failure falls back without breaking the page. The data is *not* clean (see [assessment](assessment.md)), so every answer has to carry the data caveats. |
| Claims director | A summary that saves no reading time won't help. Keep evidence links visible. | Measure reading time saved. Every statement links to the record it came from. |
| Platform lead | AWS first, but a provider-neutral contract and a documented GCP parity check. | Answers go through the `Answerer` interface, so the model provider can be swapped. Claude on AWS (Bedrock) and on Google Cloud (Vertex AI) use the same request shape. Parity is checked with the same evaluation set. |
| Risk partner | No decision recommendation in the first release. State uncertainty and let the adjuster decide. | Approve/deny questions are declined before any model is called. Unverified, unchecksummed and unmigrated items are shown on every answer. |

## Goals

1. Cut the time a supervisor spends reading evidence before assigning work, from a baseline we measure in Week 2.
2. Never put a wrong coverage amount, name or address in front of a supervisor or into a model.
3. No change to how claims are created, reviewed or decided.

## Out of scope for the next release

- Recommending approve, deny, reserve or payment amounts.
- Writing anything back to a claim, including notes, tags and assignments.
- Changing the existing adjuster, reviewer or service-rep screens beyond the read-only panel.
- Fixing the legacy defects in the assessment. Those are tracked separately in the data-remediation and platform tickets below.

## The product, in one paragraph

A **morning triage board** for a new read-only *claims supervisor* role. It lists open claims and, for each one, shows a short brief built from the claim's evidence. Every sentence in the brief links to the evidence record it came from. The board marks what needs a person's attention: unverified evidence, missing checksums, unmigrated coverage, and evidence that conflicts or was added since yesterday. It ranks claims by what is blocking them, not by any prediction of the outcome. Supervisors can ask follow-up questions on a claim through the same read-only assistant as the Week 1 demo.

## Requirements

| # | Requirement | How we'll check it |
| --- | --- | --- |
| R1 | Read-only: no write to any claim, evidence, event, audit or payment table. | Tests compare table row counts and claim statuses before and after. A database user with read-only grants in staging. |
| R2 | Model input is built from an explicit allowlist. No names, addresses, loss locations or `AS400-*` references. | A test for every seeded claim and every Polaris name format. A CI check fails the build if a disallowed field appears in a packet. |
| R3 | Coverage comes only from the frozen snapshot, read through `app.legacy.coverage`. Unmigrated amounts are shown as unknown. | Tests on `JVM-CL-250902` and on a snapshot taken after an endorsement change. |
| R4 | Every factual sentence cites a record id that exists in that claim's packet. Uncited answers are flagged. | Citation validation in code. An evaluation set checks citation accuracy. |
| R5 | Requests that ask for a decision recommendation are declined before any model call. | Unit tests, plus red-team questions in the evaluation set. |
| R6 | If the model is down, slow or refuses, the page still loads and shows the deterministic brief. | Tests with a failing answerer. A 45-second cap per request. |
| R7 | Questions, packets and answers are not logged. We record only counts, timings, provider, model and fallback reason. | Review of logging configuration. Test that the access log has no query strings. |
| R8 | The model provider can be swapped through one interface: Claude API, Claude on Amazon Bedrock, or Claude on Google Cloud Vertex AI. | The same evaluation set runs on each provider. Results are recorded in a parity table. |

## Measures of success

- **Reading time:** time from opening the queue to assigning the last claim, in a timed session with two supervisors, with and without the board. Target set in Week 2 after the baseline.
- **Citation accuracy:** at least 95% of cited ids actually support the sentence, on a hand-labelled set of 40 questions.
- **Unknowns kept:** 100% of unmigrated amounts are reported as unknown, never as a number.
- **Zero** names, addresses or AS400 references in sent packets, enforced by a test.

## User stories

**S1. Morning brief per claim.** As a claims supervisor, I want a three-to-five-sentence brief of each open claim's evidence, with every sentence linked to its record, so I can assign work without reading every note.
- Given a claim with verified evidence, the brief cites at least one evidence id per factual sentence.
- Given a claim with no evidence, the brief says so and cites nothing.
- Given a model failure, the deterministic brief is shown and labelled as such.

**S2. Needs-a-human flags.** As a claims supervisor, I want claims with unverified evidence, missing checksums, unmigrated coverage or conflicting statements flagged at the top, so I deal with the risky ones first.
- `JVM-CL-250902` shows "coverage unknown (not migrated)" and "evidence without checksum".
- A flag never says how the claim should be decided.

**S3. Ask a follow-up.** As a claims supervisor, I want to ask a question about one claim and see the answer with its sources, so I can check something without opening every record.
- This is the Week 1 panel. Answers cite record ids. Approve/deny questions are declined.

**S4. What changed overnight.** As a claims supervisor, I want to see evidence added or reviewed since my last visit, so the after-storm queue only shows me what's new.
- The list is computed from evidence `created_at` and `verified_at`. No new writes are needed.

**S5. Supervisor role.** As a claims supervisor, I want my own read-only role, so I can see the whole queue without being able to change claims.
- The role has `view_claim` and `view_policy` only. Tests call every mutation endpoint as the supervisor and expect 403.

**S6. Risk sign-off evidence.** As the risk partner, I want an evaluation report showing citation accuracy, unknowns kept and decision requests declined, so I can approve a pilot.

**S7. Provider parity.** As the platform lead, I want the same evaluation run against Claude on AWS and on Google Cloud, so we can choose a cloud without rewriting the feature.

## Tickets

Sizes: S is under a day, M is 1–3 days, L is 3–5 days. Dependencies are in brackets.

### Week 2: measure and harden the demo

| Id | Ticket | Size | Acceptance |
| --- | --- | --- | --- |
| LD-101 | Run the Week 1 demo live on Claude with Dana's team on 5–10 claims. Collect their questions as evaluation cases. | S | Live transcript saved. At least 20 real supervisor questions captured. |
| LD-102 | Build the evaluation set: 40 labelled questions, including legacy claims, rejected evidence, prompt injection in evidence text, and decision requests. Wire `training/evaluation/rag_cases.json` in. | M | `uv run python -m scripts.eval_claims` reports citation accuracy, unknowns kept and decisions declined. |
| LD-103 | Time two supervisors' current morning routine to get a baseline. | S | Baseline minutes per claim recorded in `docs/`. |
| LD-104 | CI guard for the model-input allowlist: fail the build if a packet contains a disallowed field or a value from `policies.holder_name` or `property_address`. | S | The test runs on every seeded claim and after each Polaris extract is imported. |
| LD-105 | Turn off the uvicorn access log for `/claims/*/ask`, or confirm it carries no body. Document what is logged. | S | Logging section added to `docs/operations.md`. |

### Weeks 3–4: supervisor triage board

| Id | Ticket | Size | Acceptance |
| --- | --- | --- | --- |
| LD-201 | Add a read-only `claims_supervisor` role, with tests that call every mutation endpoint and expect 403. | S | Matches S5. Role matrix in `docs/roles-and-security.md` updated. |
| LD-202 | Triage board page `/triage`: open claims, flags, last change, link to the claim. No model calls. | M | [LD-201] Matches S2 and S4. Loads in under 1 s with 500 claims. |
| LD-203 | Per-claim brief: generated when the board is opened, cached for each claim and evidence version, with a deterministic fallback. | M | [LD-202] Matches S1. A cached brief is invalidated when evidence changes. |
| LD-204 | Conflict flag: statements on the same claim that disagree on time, cause or damage, flagged with both ids. | M | [LD-102] Evaluated on the labelled set. Never phrased as a decision. |
| LD-205 | Provider adapters for Claude on Amazon Bedrock and on Google Cloud Vertex AI behind `Answerer`, plus a parity run. | M | [LD-102] Matches S7. Parity table in `docs/`. |

### Platform and data remediation (from the assessment)

| Id | Ticket | Size | Acceptance |
| --- | --- | --- | --- |
| LD-301 | Make `legacy_case_ref` unique and stop generating `AS400-` references for new claims. | M | Unique index added. New claims get no legacy reference. The payment payload still carries old references. |
| LD-302 | Outbox dispatcher claims each row before sending, so two dispatchers can't both send it. | M | A test runs two dispatchers at once and sees one delivery per instruction. |
| LD-303 | Check the approval limit against the damaged coverage line and apply the deductible. Never treat an empty snapshot as "unverified, allowed". | M | Tests for an other-structures loss and an empty Polaris coverage field. |
| LD-304 | Restart the evidence-checksum backfill, and add a manual review list for unmigrated limits. | M | Backfill ledger shows the job completed. Unmigrated-limit list goes to a person. Nothing is filled in automatically. |
| LD-305 | Block evidence on decided claims, stop reviewers verifying their own evidence, and reject the system account in `POST /session`. | S | Tests for each. |
| LD-306 | Add `.gitattributes` pinning LF line endings so handoff hashes match on Windows. Close SQLite connections explicitly. | S | `uv run pytest` passes on a fresh Windows clone. |
| LD-307 | Freeze coverage as of the loss date instead of when the notice is filed. Decide with Dana how late-reported losses on cancelled policies are handled. | L | Decision recorded in an ADR, with tests for the 10/28 endorsement case. |

## Open questions for Dana

1. Which two or three supervisors can we time for the baseline, and when?
2. Is Claude through the Anthropic API acceptable for the pilot, or does it have to run inside the AWS account (Amazon Bedrock) from day one?
3. Who can confirm unmigrated limits against the archived Polaris forms, and how many such claims exist across the full book? This repository has only a sample.
4. Do supervisors need the board on phones or tablets during storm response?
