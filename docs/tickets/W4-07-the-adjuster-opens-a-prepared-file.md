# W4-07 · The adjuster opens a prepared file

**Status:** Approved by Bea Lindqvist, 12/29 · **For:** adjusters, Dana · **Size:** M · **Depends on:** W4-03, W4-04, W4-05

## Who it helps

Adjusters, who should be deciding claims and not putting files together.

## On a storm morning

They open the storm list, see which claims need them first, and find each file already prepared.

## What the user sees

- **A storm list:** ready to work on, waiting for the customer, has open questions, or needs a person. Safety worries come first.
- **On each claim:** what's here, what's missing, what doesn't add up, the photos, and a timeline. Each finding names the photo, paper or passage behind it.
- **On each finding:** approve, edit, or reject with a reason.

## Acceptance criteria

- [ ] Every finding shows its source, and one click opens it.
- [ ] Rejecting a finding needs a reason and sends it back to be redone with that reason. After two returns it stays with the adjuster.
- [ ] An adjuster's edit is never overwritten when the claim is checked again. The newer text is shown beside it.
- [ ] If new evidence changes a finding the adjuster had approved, it comes back for a decision and says why.
- [ ] Every decision on a finding is saved: who, when, what and why.
- [ ] A decision on a finding is never a decision on the claim. Only an adjuster changes the claim, with the existing steps.
- [ ] Only signed-in staff can open a storm file, and only adjusters can decide on findings. The server checks this.
- [ ] The page says clearly what wasn't checked, and why.
- [ ] A claim with nothing to raise says "No open questions". It never says or suggests "approve".

## How to check

Open `RB-7801` (a question), `RB-7803` (no open questions) and `RB-7811` (waiting for the customer). Edit a finding, add a new photo, and check that the edit is still there.

## Why it matters next week

On Tuesday 1/5 we add something an adjuster can question about a flagged claim. It will use these saved findings and sources, so they have to be right first.
