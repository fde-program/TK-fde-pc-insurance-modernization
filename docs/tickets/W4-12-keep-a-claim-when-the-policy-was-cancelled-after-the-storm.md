# W4-12 · Keep a claim when the policy was cancelled after the storm

**Status:** Approved by Bea Lindqvist, 12/29 · **For:** adjusters, policyholders · **Size:** S · **Depends on:** none (the flag appears on the page from W4-07)

## Who it helps

Customers who were insured on the night of the storm, and adjusters who would never know their claim had been turned away.

## On a storm morning

The claim is there, with a flag about the cancellation. The adjuster decides what it means.

## What the user sees

On `RB-7804`:

> **This policy is now cancelled.** Its dates cover the storm on 10/29/2026. Polaris told us about the cancellation on 10/30, and didn't say which day it took effect. Check the date in Polaris.

## What happens today

The app checks whether the policy is active **now**, not on the loss date. Once the 10/30 Polaris update is loaded, `RB-7804` is refused, and the app keeps no record that it arrived.

## Acceptance criteria

- [ ] A claim is accepted when the policy's dates cover the loss date and we first heard of the cancellation after that date.
- [ ] That claim carries a flag for the adjuster, with the policy's dates and the day we were told.
- [ ] We never state the day the cancellation took effect, because Polaris doesn't send it.
- [ ] A policy that had expired, or that we already knew was cancelled, before the loss is still refused as today.
- [ ] If the cancellation arrives after the claim was opened, the claim gets the same flag. Nothing else on it changes.
- [ ] The flag never changes the claim's status, and never says whether the loss is covered. Only an adjuster decides.
- [ ] Coverage is still copied onto the claim when it is opened, and that copy never changes afterwards.
- [ ] The partner's message and our reply keep their exact 2019 format. An accepted claim gets the normal accepted reply.
- [ ] Claims typed in by our own staff follow the same rule.

## How to check

On a fresh database, load the 10/30 update, then the storm claims:

1. `uv run python -m scripts.claims_set load`
2. `uv run python -m scripts.mirror_import fixtures/polaris/extract_0043.psv`
3. `uv run python -m scripts.claims_set storm`

`RB-7804` is now a claim with the flag. Before this ticket it is refused with `NOPOLICY`.

## Where this comes from

Frank Delaney, 12/29: a policy that was active on the storm date is what counts. The adjuster needs to see a cancellation flagged on the claim, "not have the claim refused".

## Out of scope

Keeping a record of every other refused report. Today none is kept, whatever the reason. That's a known gap.
