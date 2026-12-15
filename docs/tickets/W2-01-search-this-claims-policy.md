# W2-01 · Search this claim's policy

**Status:** Proposed · **For:** the desk (adjusters) · **Size:** M

## Who it helps

Adjusters on a call who need the policy wording for the claim in front of them.

## On a busy morning

They type a few words on the claim page and see the passage of this claim's policy that deals with it. They don't open the whole policy and scroll.

## What the user sees

A **Search this claim's policy** box on each claim page. Each result shows:

- the document id and version, e.g. `JVM-DOC-HO-20481-2026`, in force from 01/01/2026
- the section, e.g. "Section I: Perils insured against"
- the passage itself, with a reference such as `JVM-DOC-HO-20481-2026#section-i-perils-insured-against`

## Acceptance criteria

- [ ] The search box appears on each claim page, for every role that can view the claim.
- [ ] The policy wording is split into passages: one per section, and one per endorsement.
- [ ] Each result shows the document id, version, effective date, section heading and passage.
- [ ] Results are limited to this claim's policy and the version in force on the loss date (W2-03, W2-04).
- [ ] Keyword search works with no model key at all.
- [ ] Searching never changes the claim, its evidence, its history or the audit log.

## How to check

Open `JVM-CL-260014`, search "tree branch garage", and check that the results come from `JVM-DOC-HO-20481-2026` and include Coverage B (other structures).

Tests (planned): `tests/test_policy_search.py`.
