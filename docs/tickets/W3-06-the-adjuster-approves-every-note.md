# W3-06 · The adjuster approves every note

**Status:** Approved by Luis Ortega, 12/23 · **For:** the desk (adjusters), Dana · **Size:** M · **Depends on:** W3-03, W3-04

## Who it helps

Adjusters, who stay responsible for what a customer receives, and Dana: "it suggests, my adjusters decide".

## On a busy morning

They read the draft, change what they want, and click **Approve** or **Discard**. Nothing leaves without them.

## Our answer on sending by itself

The original ask said it would be nice if the assistant sent the request itself. **Our answer is not yet.** It fits Dana's rule that adjusters decide, and the app itself gives three more reasons:

1. There is nowhere to send it. No claim has an email address or phone number, and the app has no way to send messages.
2. On overnight partner claims, we don't know which person reported the loss.
3. A wrong request can't be taken back once a customer has read it.

We would look at it again when customer contact details are on file, the drafts pass the tests (W3-09), and we have counted how often adjusters approve a draft without changing it. Dana makes that decision.

## What the user sees

**Approve**, **Edit** and **Discard** buttons. After approval, the page says: "Approved by Eli Brooks. Not sent: copy it into your usual channel."

## Acceptance criteria

- [x] Only an adjuster can approve. Other roles are refused by the server, not only by a hidden button.
- [x] The app stores exactly the text the adjuster approved, who approved it and when, and adds it to the claim's timeline and audit log.
- [x] The audit log records that it happened, never the text of the request.
- [x] Approving a request doesn't change the claim's status. Moving it to "Evidence required" stays a separate step by the adjuster.
- [x] If the claim changed after the draft was made, the adjuster must prepare it again before approving.
- [x] Clicking twice saves one request, not two.
- [x] The assistant can't approve or send, and a test proves it.

## How to check

As Eli Brooks, approve a draft on `JVM-CL-260016`. Check the timeline and that the status is still "Submitted". Then try the same as Maya Chen: it is refused.

Tests: [test_request_approval.py](../../tests/test_request_approval.py). The role checks are there too, because `test_security.py` is pinned by checksum in the payments handoff.
