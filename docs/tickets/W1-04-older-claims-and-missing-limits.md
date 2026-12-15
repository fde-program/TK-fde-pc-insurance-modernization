# W1-04 · Older claims and missing limits

**Status:** Done · **For:** the desk (adjusters)

## Who it helps

Adjusters working claims from before the migration.

## On a busy morning

A missing limit shows as unknown, so nobody pays or reserves against a wrong number.

## What the user sees

On `JVM-CL-250902`, asking "What are the dwelling limit and deductible?" gets: both are **unknown**, with the coverage record as the source and a note that the amounts weren't migrated and mustn't be inferred. Answers on older claims also list their data warnings, such as "policy expired" or "document checksum missing".

## Acceptance criteria

- [x] An unmigrated limit is shown as "unknown", never as $0.
- [x] It is never filled in from today's policy or the policy document.
- [x] Answers use the coverage saved with the claim, not current policy values.
- [x] Answers on older claims include their data warnings.

Note: the coverage saved with a claim is the policy as it stood when the claim was first reported, not on the loss date.

## How to check

Open `JVM-CL-250902` and ask for the dwelling limit and deductible.

Tests: [test_claim_assistant.py](../../tests/test_claim_assistant.py) (`test_unmigrated_limit_stays_unknown_and_is_not_filled_from_current_policy`, `test_historical_snapshot_is_used_even_when_policy_has_newer_values`).
