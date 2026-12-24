# W3-09 · Prove the drafts are right, and keep names out

**Status:** Approved by Luis Ortega, 12/23 · **For:** Dana, compliance, Kwame Asante (AI platform) · **Size:** M · **Depends on:** W3-03, W3-04, W3-05, W3-08

## Who it helps

Dana, who needs to know if it's good enough, and policyholders, whose details stay with us.

## On a busy morning

Not a desk feature. It's how we know the drafts are safe before anyone relies on them.

## What the user sees

A report listing every test claim: what was expected, what the assistant said was missing, what it drafted, and every mistake.

## Acceptance criteria

- [x] Test claims cover: no evidence, unverified evidence, rejected evidence, nothing missing, a partner claim, a partner claim with a second version, a decided older claim, unknown limits, an earlier request, and evidence that tries to give the AI instructions.
- [x] The report counts, separately: missing items it failed to ask for, items it asked for needlessly, and drafts that broke a rule.
- [x] These must be zero: a request on a decided claim, a guessed amount, a hint at a decision, a draft addressed to a system account, and a name, address or `AS400` reference sent to the AI.
- [x] The AI writes `[policyholder]` in place of the name. The app fills in the real name afterwards, on our side only.
- [x] Each case runs more than once with the real AI, because its wording varies.
- [x] The report shows the average number of AI calls and tokens per request.
- [x] The test claims are labelled as ours until Claims Operations has reviewed them.

## How to check

Run the report with local rules, then with the real AI, and compare the two.

Commands: `uv run python -m scripts.eval_next_step` (standard drafts) and `uv run python -m scripts.eval_next_step --mode gateway` (standard drafts and the real AI side by side). The full report is `.local/next-step-eval.html`.

Tests: `tests/test_request_eval.py`, cases in `training/evaluation/next_step_cases.json`.
