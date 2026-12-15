# W1-01 · Ask about this claim

**Status:** Done · **For:** the desk (supervisors and adjusters)

## Who it helps

Supervisors and adjusters checking a claim.

## On a busy morning

They ask a question on the claim page and get a short answer with its sources, instead of reading every record.

## What the user sees

An **Ask about this claim** box near the bottom of each claim page. After asking, the answer appears with a **Sources used** list. Each source links to the evidence record it came from. If no record supports the answer, a warning says: "No source in this claim's record supports this answer. Treat it as unverified."

## Acceptance criteria

- [x] An "Ask about this claim" box appears on each claim page.
- [x] Each answer lists the records it used.
- [x] An answer with no supporting record is marked "unverified".
- [x] Asking never changes the claim, its evidence, its history or the audit log.
- [x] The feature can be switched off with one setting (`LOSS_DESK_ASSISTANT=off`).

## How to check

Open `JVM-CL-260014`, ask "What happened, and when did the damage occur?", and check the sources under the answer. Reload the page: the status and history are unchanged.

Tests: [test_claim_assistant.py](../../tests/test_claim_assistant.py) (`test_ask_route_answers_every_role_and_changes_nothing`, `test_answer_with_no_valid_citation_is_marked_unsupported`, `test_off_mode_hides_panel_and_rejects_questions`).
