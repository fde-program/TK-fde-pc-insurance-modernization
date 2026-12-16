# W2-03 · Never another policy's documents

**Status:** Approved by Tomás Reyes, 12/15 · **For:** Policy Library, compliance · **Size:** S · **Depends on:** W2-01

## Who it helps

Gareth's team, who need to know a search on one claim can't show another customer's policy, and adjusters who would act on it.

## On a busy morning

Most homeowners policies have almost the same wording. A passage that looks right could come from someone else's policy, and nobody reading it could tell. This ticket makes that impossible, and shows it.

## What the user sees

Nothing new on screen. Every result names its document, and that document always belongs to the claim's policy.

## Acceptance criteria

- [ ] The search picks the claim's documents *before* ranking. Passages from other policies are never scored.
- [ ] A test runs every seeded claim with every evaluation question and fails if any result belongs to another policy.
- [ ] The same test covers passages whose wording is identical across policies.
- [ ] A claim whose policy has no document on file returns "no policy document on file", never another policy's wording.

## How to check

Run the isolation test. Open `JVM-CL-260014` and `JVM-CL-260016`, search the same words, and check that each result names that claim's own document.

Tests (planned): `tests/test_policy_search.py` (isolation across all claims).
