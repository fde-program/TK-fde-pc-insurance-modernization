# W4-01 · Only copies with private details hidden reach the AI

**Status:** Approved by Bea Lindqvist, 12/29 · **For:** policyholders, compliance · **Size:** M · **Depends on:** none

## Who it helps

Customers who send a photo of their fence and catch a neighbor's number plate in it.

## On a storm morning

Every photo is copied, and the private details in the copy are blacked out. The AI sees only the copy. The adjuster still sees the original.

## What the user sees

On `RB-7802` the customer writes "My neighbor's car is in the shot, sorry". The adjuster sees the photo as sent. The copy the AI gets has the plate blacked out.

## Acceptance criteria

- [ ] The AI can only be given a blacked-out copy. An original is refused, and a test tries it through the real photo step.
- [ ] A photo nobody has checked for private details is held back from the AI, and the adjuster is told.
- [ ] A copy that was changed after it was checked is refused.
- [ ] The date, place and camera details stored inside a photo never go to the AI. Only our fixed checks use them.
- [ ] Customer messages, estimates and invoices go through the same removal of names, addresses, emails, phone numbers and `AS400` references as in earlier weeks.
- [ ] The street name on its own is removed too, for the current and earlier addresses. Today only the full address, or the number with the street, is removed.
- [ ] Photos, messages and AI replies are never written to a log.

## How to check

Run the review on `RB-7802` and `RB-7812`, then compare what the AI was sent with the original photos.

## What this doesn't do

It doesn't find private details by itself. A person lists what to hide in each photo, and that list came with the storm photos: 3 of the 83 have something to hide. Real customers' photos would need a tool that finds faces and plates, plus a person to check it. Other people's names written in a message are not found either.
