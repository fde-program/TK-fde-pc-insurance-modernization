# ADR 0007: Claude Haiku through the FDE program gateway

- **Status:** Proposed (local, not yet merged)
- **Date:** 2026-12-15

## Context

The FDE program now issues each learner a model key for its own gateway (`FDE_GATEWAY_BASE_URL`, `FDE_GATEWAY_KEY`). The gateway speaks the Anthropic Messages API and serves Claude Haiku only. Its published limits are: `max_tokens` up to 1024, no streaming, no server tools, and a small daily spend cap per learner, answered with HTTP 429 and `x-should-retry: false`. Keys start with `fdeg_`, are shown once and expire after a few days.

The claim assistant called only Amazon Bedrock (ADR 0006, amended 2026-12-10). The program's setup also puts the gateway key in `AWS_BEARER_TOKEN_BEDROCK`, for Titan embeddings. If that key were sent to Amazon directly, Amazon would reject it, and every answer would quietly fall back to the local rules.

## Decision

- Add `GatewayAnswerer` (`app/modernization/claim_assistant.py`). It uses the official `anthropic` SDK with the gateway address and key, both read only from the environment. The default model is `claude-haiku-5-5`, and `LOSS_DESK_GATEWAY_MODEL` can name another model. The program's doc says `claude-haiku-4-5`, but the live gateway rejects every other model with a 400 ("serves one model: claude-haiku-5-5"). Haiku 5.5 thinks by default; thinking is turned off (`thinking: disabled`), because answers are short extractions and thinking would spend the 1024-token answer room.
- Add assistant mode `gateway`. In `auto` mode the gateway comes first, then Bedrock, then the local rules. The gateway is checked before Bedrock so that the shared key is never sent to Amazon.
- Keep one contract for both providers:
  - The same prompt (`PROMPT_VERSION`) and the same packet from `build_claim_packet`, so the allowlist and redaction are unchanged.
  - The same forced `record_answer` tool, validated against `ANSWER_SCHEMA`, with one corrected retry.
  - The same request order: stable parts first, cache boundaries after the system prompt and after the packet.
  - The same token budget, the decision guard on the way in and the way out, the unsupported-figure check, the citation check, and `UsageLedger` metering.
- Gateway transport rules:
  - The SDK's own retries are off. `_call` retries once, only on HTTP 429 and 5xx, after a jittered backoff.
  - A 429 with `x-should-retry: false` is the daily cap. It is never retried, and the page shows a plain reason: "today's AI allowance has been used up; it resets tomorrow".
  - Timeouts are not retried. `max_tokens` is capped at 1024.
  - Every request carries `x-fde-feature: loss-desk-claim-qa`, a fixed tag that is never user data, so the program's traces can group it.
- Bedrock (Nova Lite) stays available as mode `bedrock`, and it also runs through the gateway, as in the program's own example:
  - When `AWS_BEARER_TOKEN_BEDROCK` holds a gateway key (prefix `fdeg_`) and `FDE_GATEWAY_BASE_URL` is set, `BedrockAnswerer` sends Converse calls to `{FDE_GATEWAY_BASE_URL}/bedrock`. The region defaults to `us-east-1`. A real Amazon key still goes to Amazon. Only the public key prefix is compared, never the key.
  - That route takes "text and your own tools only". So the cache points and the optional Bedrock guardrail are left out there. The request order and every code-side check stay the same.
  - A gateway key in `AWS_BEARER_TOKEN_BEDROCK` without the gateway address stops `bedrock` mode at boot, because Amazon rejects that key (HTTP 403, checked live).
- Optional Amazon Bedrock Guardrails apply only when Bedrock is called directly.

## Consequences

- Redacted claim data now goes to the program gateway (a Cloudflare Workers address) and from there to Anthropic, instead of to Amazon Bedrock in our own AWS account. Client material that says data stays "inside our own AWS account" must change when the gateway is the default.
- Haiku 5.5 caches prefixes from 512 tokens, so follow-up questions on the same claim should read the packet from the cache, as on Nova Lite. This needs confirming in the live run.
- Haiku 5.5 uses a newer tokenizer, which counts the same text as roughly 30% more tokens than Haiku 4.5. The token budget estimate is deliberately high, so it still holds.
- The `anthropic` package is a dependency again. Tests stay offline: an autouse fixture hides the gateway settings from every test, and the gateway tests use a scripted client.
- Nova Lite through the gateway has no prompt caching, so every question pays full input price.
- First live runs (one pass each, 2026-12-15):
  - Claude Haiku 5.5 through the gateway passed 15 of 16 cases, with cache reads. The one miss was wording that changed between two identical asks: Haiku 5.5 rejects `temperature`, so word-for-word repeats are not guaranteed.
  - Nova Lite through the gateway's Bedrock route passed 12 of 16. It missed citations on three cases, and one call was throttled.
  - So Claude Haiku stays first in `auto`.
- Changing the model means re-running the regression set (`scripts.eval_claims --mode gateway --repeat 2`, or `--mode bedrock`).
