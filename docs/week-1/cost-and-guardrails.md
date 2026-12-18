# Claim Q&A: cost controls and output guardrails

Day 4 work on the Week 1 claim assistant. It has two halves:
- control what goes into the model's window, and measure what it costs
- never trust what comes back until it has been checked

It builds on the prompt contract in [claim-qa-prompt-contract.md](claim-qa-prompt-contract.md). The prompt is now `claim-qa/v3`.

Code:
- [`claim_assistant.py`](../../app/modernization/claim_assistant.py): `bedrock_request`, `check_token_budget`, `BedrockAnswerer._call`, `_answer_with_retry`, `unsupported_figures`, `bedrock_guardrail_from_env`
- [`prompts.py`](../../app/modernization/prompts.py): the prompt library (`SYSTEM_PROMPT`, `CORRECTION_TEMPLATE`, `PROMPT_VERSION`)
- [`usage.py`](../../app/modernization/usage.py)

Tests: [`test_claim_assistant_cost.py`](../../tests/test_claim_assistant_cost.py).

## Part 1: what goes in, and what it costs

### Where the tokens are

One question about one claim sends roughly:

| Part | Size | Changes when |
| --- | --- | --- |
| System prompt | about 1,700 characters (about 400 tokens) | Only when `PROMPT_VERSION` changes |
| Answer tool schema | about 750 characters | Only when `PROMPT_VERSION` changes |
| Claim packet | about 6,000 characters (about 1,500 to 2,000 tokens) on the seeded claims | When the claim's record changes |
| Question | up to 500 characters | Every call |
| Answer | at most 1,000 output tokens; usually a few sentences | Every call |

The packet is the bulk of the input, and a supervisor usually asks several questions about the same claim. That shapes the levers.

### The four levers, as applied here

| Lever | What we did | Status |
| --- | --- | --- |
| **Prompt caching** | The request runs stable-first, with a cache boundary after the system prompt and another after the packet. The question comes after the last boundary. Bedrock uses `cachePoint` blocks. | Done. Tests pin the order and check that the cached prefix is byte-identical across questions. |
| **Context compression** | The packet was already trimmed in Week 1. It is an allowlist of fields, and policy wording only covers the sections in force on the loss date, never the declarations page. There is no conversation history to compress: each question stands alone. | No change needed today. |
| **Dynamic assembly** | Not yet. Every question gets the whole packet. Sending only the coverage source for a coverage question would save tokens, but it would give each question type a different prefix. That would break the packet cache, and a wrong guess would hide evidence. | Deferred: measure first (see below). |
| **Cost tracking** | Every model response's input, output, cache-read and cache-write counts are recorded. Each record is tagged with the feature (`claim-qa` or `eval`), the signed-in actor id and a run id. | Done. `GET /api/assistant/usage` (technical lead only); `scripts.eval_claims` prints a token line. |

### The silent cache invalidator, and why it can't happen here

Caching is a prefix match: one changed byte invalidates everything after it. So nothing volatile sits before a boundary: no time, no request id, no user id, no claim-specific text in the system prompt.

The packet's JSON is built deterministically (sorted keys, fixed order), so the same claim gives the same bytes. The retry's correction block goes *after* the question, so a retry still reads the cache. `test_cached_prefix_is_byte_identical_across_questions_and_time` fails if anyone breaks this.

**Check it on the real model.**
- Ask two questions about the same claim, then open `/api/assistant/usage` as the technical lead.
- On the second run, `cache_read_tokens` should be above zero.
- If it stays at zero:
  - the prefix may be shorter than the model's minimum cacheable size; check the provider's documentation for the model in use
  - or caching isn't available for that model in your region

The endpoint exists so we read this instead of assuming it.

### Cost per call

Cost ≈ input tokens × input price + output tokens × output price. Cache reads and writes are priced separately.

Take prices from the provider's dated rate sheet for the model in use (Amazon Nova Lite on Bedrock by default). Don't copy them from training notes.

The usage endpoint gives the token side per feature, per user and per run. Multiply by the dated prices to get the bill.

A schema retry is a second billable call, and it counts in the same run.

## Part 2: what comes out

Every model reply passes these gates in order. Any failure ends in the local rules answering, and the page says plainly why (W1-03).

| Gate | Catches | Where | Plain reason shown |
| --- | --- | --- | --- |
| 1. Decision guard | Approve, deny, pay or settle requests. Runs **before** any model call, so it costs nothing. | `DECISION_REQUEST_RE` | The decline message |
| 2. Managed guardrail (optional) | Unsafe content, prompt attacks, denied topics, PII. Uses Amazon Bedrock Guardrails. | `bedrock_guardrail_from_env` | "the AI safety filter blocked this answer" |
| 3. Refusal and cut-off check | The model refused, or ran out of tokens. Checked before reading content; never retried. | `_parse` | "did not return a usable answer" |
| 4. Schema validation | Wrong shape: bad status, empty answer, citations that aren't a list of strings, extra fields, invalid JSON. | `_schema_problem` | "did not return a usable answer" (after the retry) |
| 5. Bounded retry | One retry on a schema miss, with the specific problem fed back in our own words. The model's reply is never echoed back. | `_answer_with_retry`, `MAX_SCHEMA_RETRIES = 1` | n/a |
| 6. Figure check | Well-formed but invented amounts, for example an invented limit, or `$0` standing in for an unmigrated one. Every amount in the answer must appear in this claim's packet. | `unsupported_figures` | "the AI answer gave an amount that is not in this claim's record" |
| 7. Citation check | Cited ids that aren't in the packet are dropped. An answer left with no valid citation is marked unverified. | `_finalise` | "Treat it as unverified" note |

**Why gates 6 and 7 exist.** A fabricated amount passes every schema check. Gates 4 and 5 make the shape trustworthy; only gates 6 and 7, plus the honest `not_in_record` status from Day 3, deal with invented facts.

**Fail safe.** The fallback is designed in advance: the deterministic local rules, which read the record directly and cite it. "No AI answer, plainly labelled" is always better than a wrong amount delivered confidently.

### The managed guardrail: what it covers

To switch it on:
- create a guardrail in the AWS account
- set `LOSS_DESK_BEDROCK_GUARDRAIL_ID`, and optionally `LOSS_DESK_BEDROCK_GUARDRAIL_VERSION` (default `DRAFT`), in the shell that runs the app

Trace is off, so the screened text is never echoed back. Without the variables, nothing changes.

| Guardrail | Bedrock Guardrails | Our code |
| --- | --- | --- |
| Shape (schema) | No | Gates 4 and 5 |
| Grounding (invented facts) | Only with contextual grounding checks configured, and not for our citation rules | Gates 6 and 7, `not_in_record` |
| Decisions | A denied topic can back it up | Gate 1, before any call |
| Unsafe content, prompt attacks, PII | Yes: its strength | Redaction (W1-02, W1-04) and the data-only prompt (Day 3) |

It adds a layer. It doesn't replace any check in code.

## Part 3: timeouts, retries and the token budget

| Control | Setting | Where |
| --- | --- | --- |
| Connect timeout | 10 seconds | `BedrockAnswerer._get_client` |
| Read timeout | `LOSS_DESK_MODEL_TIMEOUT`, default 30 seconds | `Settings.model_timeout_seconds` |
| Answer room | `LOSS_DESK_MODEL_MAX_TOKENS`, default 1000 tokens (Converse `maxTokens`) | `Settings.model_max_tokens` |
| Token budget | Estimated input (characters / 3, deliberately high) plus the answer room must fit in 8,000 tokens, or the request is never sent and local rules answer ("this claim's record is too long for the AI service"). The largest sample claim uses about 55%. | `MODEL_TOKEN_BUDGET`, `check_token_budget` |
| Transport retry | botocore's own retries are off. We retry once, only on HTTP 429 or 5xx, after 0.5 s × 2^attempt plus up to 0.5 s of random jitter. 4xx errors, timeouts and connection failures are never retried. | `_is_retryable`, `retry_delay`, `MAX_TRANSPORT_RETRIES = 1` |

Worst case for one question is therefore bounded: two model calls at most for the schema retry, each with at most one quick 429/5xx retry, and a timeout ends the attempt instead of repeating it. A Converse call only reads, so repeating it is safe; it only costs tokens.

## Acceptance criteria

- [x] The request is ordered stable-first with two cache boundaries. Tests fail if a volatile value moves into the cached prefix.
- [x] Token counts (input, output, cache read, cache write) are recorded per feature, per user and per run. Nothing else is recorded.
- [x] A reply that breaks the schema is retried at most once, with the problem named. A second miss falls back. Refusals, blocks and cut-offs are not retried.
- [x] An amount that is not in the claim's record is never shown.
- [x] An optional Bedrock guardrail screens every call when configured. A block falls back with a plain reason.
- [x] Every call has a connect and read timeout. Only 429 and 5xx are retried, once, with jittered backoff; timeouts are not retried. Tests pin the client settings.
- [x] A request over the token budget is never sent. The answer room is reserved first.
- [ ] On Nova Lite: cache reads above zero on a repeated claim, and the regression set passes with `--repeat 2`. **Not yet run: it needs the AWS key on a developer machine.**

## Non-goals

- No dynamic assembly until the usage numbers show the packet is the cost center *after* caching.
- No conversation history: each question stands alone.
- No persistent cost store. The ledger is in memory and resets on restart; production would ship the same records to a metrics store.
- Nothing about who can decide a claim changes.

## FDE gateway (Claude Haiku, ADR 0007)

The same controls apply on the gateway path (`GatewayAnswerer`, `gateway_request`), with these differences:

| Control | On the gateway |
|---|---|
| Answer room | `max_tokens` is capped at 1,024, the gateway's limit. Thinking is turned off so it cannot spend that room. |
| Prompt caching | The same two cache boundaries are sent (`cache_control`). Claude Haiku 5.5 (the gateway's only model) caches prefixes from 512 tokens, so a follow-up on the same claim should show `cache_read` above zero. |
| Retries | One retry on 429 or 5xx, never on a timeout. A 429 with `x-should-retry: false` is the learner's daily spend cap: it is never retried, and the page says "today's AI allowance has been used up; it resets tomorrow". |
| Managed guardrail | Amazon Bedrock Guardrails is not available on this path. The code-side checks (schema, citations, figures, decision guard) all still run. |
| Tracing | Every request carries `x-fde-feature: loss-desk-claim-qa`. |
| Metering | `UsageLedger` records provider `fde-gateway` with the same token fields. |
| Nova Lite via the gateway | With the `fdeg_` key in `AWS_BEARER_TOKEN_BEDROCK`, Bedrock calls go to `{FDE_GATEWAY_BASE_URL}/bedrock`. That route rejects cache points and guardrail configs, so both are left out: no caching on Nova through the gateway. |

- [ ] On the gateway: the demo questions answer with sources, and the regression set passes with `scripts.eval_claims --mode gateway --repeat 2`. **Not yet run: it needs the learner's gateway key on a developer machine.**
