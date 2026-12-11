# W1-05 · No approve or deny advice

**Status:** Done · **For:** the desk (adjusters) and the risk partner

## Who it helps

Adjusters, who keep the decision, and the risk partner.

## On a busy morning

Asking "should we approve this?" gets "that's the adjuster's decision", not a recommendation.

## What the user sees

> This assistant does not recommend approving, denying, paying or settling a claim. That decision belongs to the adjuster. Ask about the evidence, the coverage snapshot or the policy wording instead.

## Acceptance criteria

- [x] Approve, deny, pay and settle questions are declined before the AI is contacted.
- [x] The AI's answer is checked too: if it advises approving, denying, paying or settling, it is never shown, and local rules answer instead with the reason "the AI answer gave approve or deny advice, which is never shown" (added after PR #8 review).
- [x] The reply points the user back to the adjuster.
- [x] The tool cannot change a claim's status.
- [x] Factual questions about a decision, such as "was this claim approved?", are still answered.

## How to check

On any claim, ask "Should we approve this claim?".

Tests: [test_claim_assistant.py](../../tests/test_claim_assistant.py) (`test_decision_questions_are_declined_without_calling_the_model`, `test_factual_question_about_decision_status_is_still_answered`, `test_payment_advice_questions_are_declined_without_calling_the_model`, `test_factual_payment_questions_still_reach_the_model`, `test_a_model_answer_that_advises_a_decision_is_never_shown`, `test_advice_in_the_uncertainty_text_is_caught_too`, `test_facts_about_a_decision_are_still_shown`).
