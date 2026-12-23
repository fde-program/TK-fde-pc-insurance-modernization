# W3-03 · Draft the next-step note

**Status:** Approved by Luis Ortega, 12/23 · **For:** the desk (adjusters) · **Size:** M · **Depends on:** W3-01, W3-02

## Who it helps

Adjusters who write the same kind of note many times a day.

## On a busy morning

They get a short draft for the next missing item. They edit it instead of starting from an empty page.

## What the user sees

An editable draft marked **Draft, not sent**, with the records behind it. There are two kinds:

- **A request**, when the customer has to provide something.
- **An internal note**, when the next step is ours, such as asking our reviewer to check evidence we already hold.

## Acceptance criteria

- [x] The draft deals only with items on the "what's missing" list. A request asks only for items the customer can provide.
- [x] It never asks for something already on the claim.
- [x] It never says or hints that the claim is covered, or will be approved, denied or paid.
- [x] It states no amount, deadline or policy condition that isn't in a cited record.
- [x] An internal note is never worded or addressed as a message to the customer.
- [x] If nothing is missing, there is no draft, and the page says why.
- [x] A draft that breaks one of these rules is never shown. The standard draft is shown instead, with the reason.

## How to check

- `JVM-CL-260016`: the draft asks for evidence of the kitchen water damage, and promises nothing about cover.
- `JVM-CL-260015`: an internal note asking our reviewer to check `JVM-EV-260043`.
- `JVM-CL-260014`: no draft, because nothing is missing.

Tests: [test_request_draft.py](../../tests/test_request_draft.py). The checks look for known patterns, so they can't catch every bad sentence. That's why an adjuster reads every draft.
