# W3-05 · Older and decided claims

**Status:** Approved by Luis Ortega, 12/23 · **For:** the desk (adjusters), compliance · **Size:** S · **Depends on:** W3-01, W3-03

## Who it helps

Adjusters who open a claim from before the January 2026 move, or one that is already decided.

## On a busy morning

The assistant says what isn't known, and doesn't write to a customer about a closed claim.

## What the user sees

On `JVM-CL-250902`, which was denied before the move:

> This claim is already decided, so there is nothing to draft. Its dwelling limit and deductible were not migrated and are unknown.

## Acceptance criteria

- [x] Nothing is drafted on an approved or denied claim.
- [x] A limit or deductible that wasn't migrated is shown as unknown. It is never shown as $0 and never filled in from today's policy.
- [x] An unknown amount is a job for our own team (check the archived Polaris form). It is never a question for the customer.
- [x] A draft never mentions an old `AS400` case reference.
- [x] Coverage always comes from the copy frozen on the claim, even if the policy has changed since.

## How to check

- `JVM-CL-250902`: decided, amounts unknown, no draft.
- `JVM-CL-250871`: decided, amounts known, no draft.
- `JVM-CL-260016`, after `uv run python -m scripts.mirror_import fixtures/polaris/extract_0043.psv`: the policy shows as cancelled, but the claim keeps its frozen coverage.

Tests: [test_missing_items.py](../../tests/test_missing_items.py). [test_request_draft.py](../../tests/test_request_draft.py).
