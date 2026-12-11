# W1-03 · Say plainly when the AI wasn't used

**Status:** Done · **For:** the desk (supervisors)

## Who it helps

Supervisors deciding how much to trust an answer.

## On a busy morning

If the AI is unavailable, for example because the key has expired or AWS can't be reached, the page still answers from the record and says so clearly.

## What the user sees

On every answer that didn't come from the AI, a notice above the answer:

> **The AI model was not used for this answer.** These are facts from the claim record, not an AI answer. Reason: the AI service did not respond.

The reason is one of:

| Reason shown | When |
| --- | --- |
| the AI service is turned off on this server | The assistant is set to local rules only. |
| the AI service is not set up on this server | No AWS key or region is configured. |
| the AI service did not respond | AWS couldn't be reached, or reported it was down. |
| the AI service is busy right now | AWS is limiting requests. |
| the AI service refused the request | AWS rejected the key or the request. |
| the AI service did not return a usable answer | The model's reply was empty, cut off, in the wrong format or an unexpected shape. |
| the AI answer gave approve or deny advice, which is never shown | The model's answer advised a claim decision, so it was thrown away. |
| this claim's record is too long for the AI service | The claim's records would not fit the model's token budget, so nothing was sent. |

Answers that did come from the AI show no notice. A declined approve or deny question shows its own message and no notice. The small grey footer still gives the technical detail for whoever looks after the system.

## Acceptance criteria

- [x] The page still answers and doesn't break when the AI can't be reached.
- [x] Those answers show a visible notice: "The AI model was not used for this answer."
- [x] The reason is given in plain words, for example "the AI service is not set up" or "the AI service did not respond".
- [x] Answers that did come from the AI show no such notice.

## How to check

Start the app without the AWS key, open `JVM-CL-260014` and ask any question. The notice appears with "Reason: the AI service is not set up on this server."

Tests: [test_claim_assistant.py](../../tests/test_claim_assistant.py) (`test_bedrock_failures_give_a_plain_reason`, `test_unusable_model_output_gives_a_plain_reason`, `test_missing_credentials_and_local_mode_give_plain_reasons`, `test_answer_from_the_model_has_no_ai_not_used_reason`, `test_declined_decision_question_shows_no_ai_not_used_notice`, `test_ask_route_shows_the_notice_only_when_the_model_was_not_used`, `test_model_failure_falls_back_to_local_rules`, `test_an_unexpected_reply_shape_falls_back_instead_of_crashing`, `test_an_unexpected_reply_shape_through_the_page_shows_an_answer`); [test_claim_assistant_cost.py](../../tests/test_claim_assistant_cost.py) (`test_429_and_5xx_are_retried_once_then_fall_back`, `test_a_timeout_is_not_retried_and_falls_back_with_a_plain_reason`, `test_a_request_over_the_budget_is_never_sent_and_falls_back`).
