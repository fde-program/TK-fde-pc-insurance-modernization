# W3-04 · Who reported it, and who the request goes to

**Status:** Approved by Luis Ortega, 12/23 · **For:** the desk (adjusters), roadside and agency partners · **Size:** M · **Depends on:** W3-03

## Who it helps

Adjusters picking up claims that came in overnight from partners.

## On a busy morning

They can see that a claim came from a partner, and they choose who the request goes to. Nobody writes to a computer system by mistake.

## What we found

We replayed the recorded overnight partner traffic on a test database:

- The claim says it was reported by "FNOL Partner Bridge, Legacy intake bridge (system)". That is our own intake connection, not a person.
- The partner does send its name (for example `ROADSIDE-BRIDGE`), but the app doesn't keep it.
- The app holds no email address or phone number for anyone, on any claim.
- `RB-7731` was sent again with new details: "the bedroom ceiling is now sagging". The app refused the change, as designed, and kept only a record that the two versions differ. **The new details are not on the claim, and nothing on the claim page says so.**

## What the user sees

- **Reported by:** a named person, or "Partner connection (overnight), no person recorded".
- **Who is this request for?** Two choices, with neither picked in advance: **Policyholder (suggested)** or **The partner who reported it**. "No contact details on file" is shown next to them. **Approve** stays off until the adjuster chooses.
- **A warning**, when a partner sent a second, different version: "The partner later sent different details that are not on this claim. Check with the partner before asking the customer."

## Acceptance criteria

- [x] A draft is never addressed to the intake connection or any other system account.
- [x] On a partner claim, the draft never says "you told us" or "you reported", because we don't know who did.
- [x] The adjuster must confirm who the request is for before it can be approved (W3-06).
- [x] Choosing the partner switches to a standard note that holds only the claim number and what we need from them. It has no policyholder name, address or coverage.
- [x] The choice is saved with the approved request.
- [x] A missing contact is shown as missing. It is never guessed.
- [x] New partner claims keep the partner's name as sent. For earlier claims it shows as "not recorded".
- [x] The partner message format and our replies to partners don't change, and the existing partner contract tests still pass.

## How to check

Run `uv run python -m scripts.pressure surge`, then open `JVM-CL-260017` (roadside, with the second version), `JVM-CL-260018` (agency) and `JVM-CL-260019` (roadside).

## Our recommendation

**The policyholder, chosen by the adjuster each time.** It's their claim, and they are the most likely to have the photos, estimates and statements. The partner only passed on the first report, and shouldn't receive the policyholder's details. The exception is when the partner sent a second, different version: the adjuster may need to ask the partner about that first.

Kwame Asante asked for this recommendation on 12/23. It isn't confirmed yet.

Tests: [test_missing_items.py](../../tests/test_missing_items.py) (who reported it, the partner's name, the warning); [test_fnol_v1.py](../../tests/test_fnol_v1.py) stays green. [test_request_draft.py](../../tests/test_request_draft.py) (system names, "you told us"). [test_request_recipient.py](../../tests/test_request_recipient.py) (the choice, the partner's note).
