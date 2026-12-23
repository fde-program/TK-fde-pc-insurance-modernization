# Should the assistant send requests by itself?

For Dana Whitfield, Claims Operations. 12/23/2026. Ticket: [W3-06](../tickets/W3-06-the-adjuster-approves-every-note.md)

**Our answer: not yet.** The assistant finds what's missing and drafts the request. An adjuster reads it, approves it and sends it.

## Why not

1. **There is nowhere to send it.** No claim has an email address or phone number on file, and the app can't send messages.
2. **On overnight partner claims we don't know who reported the loss.** The partner's system sent it. No person is recorded, so an adjuster has to choose who to ask.
3. **A wrong request can't be taken back.** Once a customer has read it, it's our word to them.
4. **The AI does get it wrong sometimes.** In our early tests, a few drafts got past our automatic checks with a mistake. One told the customer that an estimate we had rejected was on file and not needed again. Another told them to use a "portal account" we know nothing about. We fixed those, and the last test showed no mistakes in 30 drafts. But they were our own made-up claims, and real ones will bring surprises. Today an adjuster would catch them.

It also fits your rule: it suggests, your adjusters decide.

## What it costs to keep a person in the middle

One read and one click per request. The slow part, looking through the claim and writing the note, is already done, usually in under ten seconds.

## What would change our mind

All five, not just some:

| What we'd need to see | Where we are today |
| --- | --- |
| Customer contact details on file, with their permission to use them | None on file |
| An approved way to send, with a record of what went out and whether it arrived | None |
| Test claims reviewed by Claims Operations, with no mistakes | We wrote the 13 test claims. Not yet reviewed |
| Adjusters approving drafts **without changing them**, nearly every time, over at least a month | Not measured. The app would first need to record whether a draft was changed |
| Someone named who owns a wrong message, and a way to switch sending off at once | To be agreed |

## If you want to go further later

Start small: only reminders, only on claims recorded by our own desk, and only where an adjuster already approved the first request. Partner claims and first requests would stay with a person.

**This is your decision, not ours or the assistant's.** Nothing in this version can send anything, and a test proves it.
