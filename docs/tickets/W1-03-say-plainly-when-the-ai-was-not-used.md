# W1-03 · Say plainly when the AI wasn't used

**Status:** Fallback done; plain notice open · **For:** the desk (supervisors)

## Who it helps

Supervisors deciding how much to trust an answer.

## On a busy morning

If the AI is unavailable, for example because the key has expired or AWS can't be reached, the page still answers from the record and says so clearly.

## What the user sees

**Planned:** a visible notice on every answer that didn't come from the AI:

> The AI model was not used for this answer. These are facts from the record, not an AI answer. Reason: the AI service did not respond.

**Today:** the fallback works, but the only sign is a small grey line under the answer in technical wording ("Answered by local-rules / claim-facts-v1 …").

## Acceptance criteria

- [x] The page still answers and doesn't break when the AI can't be reached.
- [ ] Those answers show a visible notice: "The AI model was not used for this answer."
- [ ] The reason is given in plain words, for example "the AI service is not set up" or "the AI service did not respond".
- [ ] Answers that did come from the AI show no such notice.

## How to check

Start the app without the AWS key, then ask any question.

Tests: [test_claim_assistant.py](../../tests/test_claim_assistant.py) (`test_model_failure_falls_back_to_local_rules`, `test_bedrock_auto_mode_without_aws_credentials_falls_back`). Tests for the notice will be added with the change.
