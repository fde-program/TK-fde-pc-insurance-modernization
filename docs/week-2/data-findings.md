# Week 2 · What we found in the policy data

For Gareth Holloway (Policy Library) and Dana Whitfield (Claims Operations). Ticket: [W2-09](../tickets/W2-09-what-we-found-in-the-policy-data.md). Checked on 12/15/2026 and rechecked on 12/17/2026 against the files in this repository: 215 policy documents under `fixtures/policy_documents/`, the seeded claims, and the three Polaris extracts. All data is fictional. Every figure here can be reproduced with one command (see [How to check these figures](#how-to-check-these-figures)).

## Summary

| # | Finding | Why it matters |
| --- | --- | --- |
| 1 | The contractor's test questions never search a policy document. | "They all pass" tells us nothing about finding policy wording. |
| 2 | Not every Polaris policy has a policy document, and most documents belong to policies the desk can't see yet. | "Every policy is in Polaris, so it's all searchable" doesn't hold. A search has to say when the wording is missing. |
| 3 | Most policies share almost identical wording. | A passage that *reads* right can come from the wrong customer's policy. Only the document's own details tell them apart. |
| 4 | The wording that differs is the wording that decides claims. | Picking the wrong version gives a wrong answer that looks right. |
| 5 | Every document starts with the policyholder's name and address. | That page must never be searched or sent to a model. |
| 6 | All optional endorsements sit under one heading. | Without splitting them, a search returns the whole list instead of the one clause. |
| 7 | What *is* consistent. | Good news that makes the search simpler. |

## 1. The contractor's test questions

`training/evaluation/rag_cases.json` holds **3** questions, not the 30 mentioned in the Week 1 assessment.

| Case | Claim | Searches for |
| --- | --- | --- |
| rag-001 | `JVM-CL-260014` | Evidence `JVM-EV-260041` (adjuster note) |
| rag-002 | `JVM-CL-260014` | Evidence `JVM-EV-260042` |
| rag-003 | `JVM-CL-260015` | Evidence `JVM-EV-260043` |

- All three look for **claim evidence**: adjuster notes and photos. None looks for a policy document or a passage of policy wording.
- They cover 2 of the 5 seeded claims.
- Nothing in the repository runs them, so "they pass" has not been shown.
- The 215 policy documents are touched by **none** of them.

We keep the three cases and run them, labelled as evidence tests. The policy-wording questions are new (W2-07).

## 2. Polaris and the policy documents don't line up

| | Count |
| --- | --- |
| Policy documents | 215 (182 first terms, 22 renewals, 11 mid-term amendments) |
| Policies they cover | 182 (131 homeowners, 51 personal auto), in Oregon, Washington and Pennsylvania |
| Policies the desk knows (seed + Polaris extracts) | 6 |
| Of those, with **no** policy document | 1: `JVM-HO-22118` (in Polaris extract 0043) |
| Policies the desk doesn't know, but with a document | 177 (209 documents) |

- A claim on `JVM-HO-22118` would have no wording to search. The search must say "no policy document on file", not return nothing silently.
- The fixture README says the full Polaris book is about 120,000 policies, and this is a sample. The ratio of policies with no document in the full book is unknown. **Question for Gareth:** is the missing document expected, and who can supply it?

## 3. Most of the wording is the same

- All 164 homeowners documents have the same six wording sections (Agreement, Property coverages, Perils insured against, Exclusions, Conditions, Liability coverages). Across all 164, those six sections come in only 2 different texts: one per edition of the form (see 4).
- So a search that ranks passages across all documents would often return a correct-looking passage from another customer's policy, and nobody reading it could tell.
- What this means for the build: the search first narrows down to the claim's policy and the version in force on the loss date, and only then ranks passages (W2-03, W2-04).

## 4. Where the wording differs, it matters

**Two editions of the homeowners form.** 13 documents still use the 07/19 edition. The other 151 use 01/24. The differences are in exactly the clauses adjusters look up:

| Clause | 07/19 edition | 01/24 edition |
| --- | --- | --- |
| Seepage exclusion | Leakage "over a period of weeks, months or years" | Leakage "over a period of 14 days or more" |
| Duties after loss | Notice "as soon as reasonably possible" | Notice "within 60 days after the loss" |
| Roof settlement | Roof surfaces at replacement cost | Roofs more than 15 years old at actual cash value |
| Matching | No payment to replace undamaged material to match | Pays to replace undamaged material on the same elevation |
| Suit against us | Within one year | Within two years |

The seeded hail claim `JVM-CL-250871` is on the **07/19** edition (`JVM-DOC-HO-17254-2024`). A search that returned the current form's roof wording would give the adjuster the wrong settlement rule.

**Mid-term amendments.** There are 11 amended versions (`-A1`), each with its own effective date. Each replaces the original version of the same term from that date. A loss before the date still reads the original. For example, `JVM-DOC-HO-20481-2026-A1` raises Coverage A from 10/28/2026. The wind claim `JVM-CL-260014` had its loss on 10/24/2026, so the original version applies.

| Amended version | Takes effect | Replaces | Policy term |
| --- | --- | --- | --- |
| `JVM-DOC-HO-61247-2026-A1` | 05/31/2026 | `JVM-DOC-HO-61247-2026` | 04/01/2026 to 03/31/2027 |
| `JVM-DOC-HO-34968-2026-A1` | 06/17/2026 | `JVM-DOC-HO-34968-2026` | 01/01/2026 to 12/31/2026 |
| `JVM-DOC-HO-61060-2026-A1` | 06/24/2026 | `JVM-DOC-HO-61060-2026` | 04/10/2026 to 04/09/2027 |
| `JVM-DOC-HO-59508-2026-A1` | 07/15/2026 | `JVM-DOC-HO-59508-2026` | 02/20/2026 to 02/19/2027 |
| `JVM-DOC-HO-37112-2026-A1` | 07/31/2026 | `JVM-DOC-HO-37112-2026` | 05/15/2026 to 05/14/2027 |
| `JVM-DOC-HO-49333-2026-A1` | 10/06/2026 | `JVM-DOC-HO-49333-2026` | 05/01/2026 to 04/30/2027 |
| `JVM-DOC-HO-20481-2026-A1` | 10/28/2026 | `JVM-DOC-HO-20481-2026` | 01/01/2026 to 12/31/2026 |
| `JVM-DOC-HO-42699-2026-A1` | 11/19/2026 | `JVM-DOC-HO-42699-2026` | 08/05/2026 to 08/04/2027 |
| `JVM-DOC-HO-57058-2026-A1` | 03/11/2027 | `JVM-DOC-HO-57058-2026` | 10/20/2026 to 10/19/2027 |
| `JVM-DOC-HO-36699-2026-A1` | 05/05/2027 | `JVM-DOC-HO-36699-2026` | 10/25/2026 to 10/24/2027 |
| `JVM-DOC-HO-54059-2026-A1` | 05/24/2027 | `JVM-DOC-HO-54059-2026` | 11/25/2026 to 11/24/2027 |

All 11 are homeowners policies. The last 3 take effect in 2027, so a claim reported today on those policies still reads the original version. The search lists a later amendment as "not in force" and never searches it (W2-04).

**State amendatory endorsements.** Oregon, Washington and Pennsylvania each have their own, for example on cancellation notice periods and wildfire smoke.

## 5. Names and addresses at the top of every document

- Every document begins with a declarations page: named insured, residence or garaging address, limits, deductibles and premium.
- The wording search uses only the sections under "Policy wording". The declarations page is never searched, embedded or shown (W2-06).
- Amounts on a claim keep coming only from the claim's frozen coverage snapshot, as in Week 1.

## 6. Endorsements are bundled

- 120 documents list every attached endorsement under one heading, "Endorsements attached": water backup, scheduled personal property, earthquake, wind or hail deductible, incidental occupancy.
- Each endorsement becomes its own searchable passage, so a water backup question returns the water backup clause, not the whole list.

## 7. What is consistent (good news)

Checked across all 215 documents:

- Every document has a document id, policy number and policy period, and parses cleanly. No duplicate ids.
- Every endorsement listed on a declarations page has its wording attached, and nothing extra is attached.
- Every state amendatory endorsement matches the state of the address.
- No policy has a gap or an overlap between terms. Every amendment points to a document that exists.

## How to check these figures

Every figure above comes from the files in this repository. To reproduce them:

```bash
uv run python -m scripts.policy_data_findings
```

It reads the policy documents, the Polaris extracts, the seed and the contractor's test questions, and prints each figure in the order of this note: the counts, both editions and the clauses that differ, the full amendments list and the consistency checks. It prints no names, addresses or amounts, and calls no model. For example, the line `4. Homeowners editions: 07/19 = 13, 01/24 = 151` is the count of documents on each form.

`tests/test_policy_data_findings.py` runs the same script and fails if a figure in this note no longer matches the files, so the note can't go stale without anyone noticing.

Since W2-08, an answer from the claim assistant quotes the exact passage it relied on, from the version in force on the loss date. So the differences in 4 show up as different quoted wording, never as a silent mix of editions.
