# W3-04 · Who reported it, and who the request goes to

**Status:** Proposed · **For:** the desk (adjusters), roadside and agency partners · **Size:** M · **Depends on:** W3-03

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
- **Request to:** the policyholder, chosen or confirmed by the adjuster, with "No contact details on file".
- **A warning**, when a partner sent a second, different version: "The partner later sent different details that are not on this claim. Check with the partner before asking the customer."

## Acceptance criteria

- [ ] A draft is never addressed to the intake connection or any other system account.
- [ ] On a partner claim, the draft never says "you told us" or "you reported", because we don't know who did.
- [ ] The adjuster must confirm who the request is for before it can be approved (W3-06).
- [ ] A missing contact is shown as missing. It is never guessed.
- [ ] New partner claims keep the partner's name as sent. For earlier claims it shows as "not recorded".
- [ ] The partner message format and our replies to partners don't change, and the existing partner contract tests still pass.

## How to check

Run `uv run python -m scripts.pressure surge`, then open `JVM-CL-260017` (roadside, with the second version), `JVM-CL-260018` (agency) and `JVM-CL-260019` (roadside).

## To confirm

Should a request on a partner claim go to the policyholder or back to the partner? We assume the policyholder, confirmed by the adjuster.

Tests (planned): `tests/test_request_recipient.py`; [test_fnol_v1.py](../../tests/test_fnol_v1.py) stays green.
