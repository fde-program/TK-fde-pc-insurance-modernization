# W1-02 · Keep personal details away from the AI

**Status:** Done · **For:** the desk, policyholders, compliance and the risk partner

## Who it helps

Policyholders, compliance and the risk partner. Supervisors can type naturally without worrying about what's safe to ask.

## On a busy morning

Staff ask freely. Personal details are removed before anything leaves our servers, whether they come from the claim record or from what someone typed.

## What the user sees

**When a name turns up in a typed question:** the supervisor still gets an answer. Above it, a notice says:

> Personal details removed from your question: a policyholder name, property address, legacy case reference, email address or phone number was replaced with a placeholder before the question was used. It was not sent to the AI model.

The question box still shows what they typed. That stays on our page and is not sent or stored. The AI only sees the question with placeholders, for example "What did [policyholder] report?". So the answer may refer to "the policyholder" rather than the name.

When nothing was removed, there is no notice.

## Acceptance criteria

- [x] No policyholder name, property address or AS400 reference is sent to the AI from the claim record.
- [x] The same holds for the question a user types: the claim's policyholder name (in full or in part), property address (full or street) and any `AS400-` reference are replaced before the AI sees the question.
- [x] Email addresses and phone numbers are removed too, for anyone, from the record and from the typed question (added after PR #8 review). Claim numbers, dates, amounts and checksums are left alone.
- [x] When something was removed from the question, the user sees the notice above. When nothing was removed, there is no notice.
- [x] The fallback answer, used when the AI isn't available, also only sees the cleaned question.
- [x] Questions and answers are not saved or logged.
- [x] Automated tests check this on every sample claim.

## Known limit

It recognises the details it knows for **this claim**: its policyholder's name and its property address. A different person's name typed into the question, such as a neighbour or a contractor, is not recognised and would be sent (their email address or phone number would not). A follow-up ticket should decide whether to block or warn on names in general.

## How to check

On `JVM-CL-260014`, ask a question that includes the policyholder's name shown on the claim page. The notice appears above the answer.

Tests: [test_claim_assistant.py](../../tests/test_claim_assistant.py) (`test_typed_question_is_redacted_before_any_answerer_sees_it` for all five claims, `test_bedrock_request_never_carries_a_typed_name`, `test_local_fallback_also_gets_the_redacted_question`, `test_ask_route_tells_the_user_when_details_were_removed`, `test_bedrock_request_contains_no_names_addresses_or_legacy_refs`, `test_redactor_removes_two_letter_name_parts_as_whole_words`, `test_typed_short_name_never_reaches_the_model`, `test_redactor_removes_email_addresses_and_phone_numbers`, `test_contact_patterns_leave_claim_ids_dates_and_money_alone`, `test_typed_email_and_phone_never_reach_the_model_and_the_page_says_so`, `test_contact_details_in_evidence_text_never_reach_the_model`).
