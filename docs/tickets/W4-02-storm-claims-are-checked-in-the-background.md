# W4-02 · Storm claims are checked in the background

**Status:** Approved by Bea Lindqvist, 12/29 · **For:** adjusters, AI platform · **Size:** M · **Depends on:** W4-01

## Who it helps

Adjusters who start a storm morning with a hundred new claims.

## On a storm morning

The checks run on their own as reports, photos and papers arrive. Nobody has to press a button.

## What the user sees

Each storm claim shows where it is: waiting, being checked, ready, waiting for the customer, or needs a person, and when it was last checked.

## Acceptance criteria

- [ ] A new report, photo, paper or customer reply starts a check of that claim by itself.
- [ ] The same photo or message arriving twice is checked once.
- [ ] If the process stops halfway, the next start carries on from the last finished step. Finished steps don't run again. A test stops it partway and proves it.
- [ ] These survive a restart: the queue, each finished step, each finding, each request, the adjuster's decisions and the cost so far.
- [ ] If a reply arrives while the claim is being checked, the check finishes and the reply is then looked at in a second pass. Only the steps the reply affects run again.
- [ ] "Ready" is never shown while something that has arrived is still unchecked.
- [ ] One claim that fails doesn't stop the others. After three tries it is marked "needs a person", with the reason.
- [ ] The background work can't change a claim's status, verify evidence or decide anything, and a test proves it.

## How to check

Start the 12 storm claims, stop the process partway, then start it again. Every claim finishes, and no step or request appears twice.

## Working assumption

We use the background runner that came with the storm material, on one computer. It keeps its own small database, apart from the app's.
