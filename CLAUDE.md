# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

Juniper Vale Mutual **Loss Desk**: an inherited P&C policy/claim/evidence app. Python 3.12, FastAPI, server-rendered Jinja + progressive JS, SQLite. One process, one DB file, no background worker. All data is fictional.

## Project rules

**Development**
- Understand the existing architecture before changing code; follow the existing structure and conventions.
- Write maintainable, testable Python. Add or update tests for relevant changes.
- Do not modify unrelated functionality.
- Run the relevant tests after code changes, then explain what changed and which tests passed.

**Data security** (applies to any model/LLM feature)
- Never send policyholder names, property addresses, or `AS400-*` references to an LLM.
- Build model inputs from an explicit allowlist of fields.
- Do not log prompts, model outputs, names, or sensitive claim data.

**Claims safety** (applies to any AI/assistant feature)
- The assistant demo is read-only: it never approves or denies claims and never changes claim state.
- Every factual answer must cite evidence.
- Represent unmigrated coverage limits as unknown.
- Never replace historical (frozen snapshot) coverage with current policy values.

## Commands

Uses `uv` (no Docker/Node/cloud/model credentials needed).

```bash
uv sync --locked --group dev
uv run python -m scripts.reset_db          # recreate + reseed .local/loss-desk.db
uv run python run.py                       # http://127.0.0.1:8765/welcome (pick a role)
curl -s http://127.0.0.1:8765/api/health

uv run ruff check .
uv run ruff format --check .
uv run pytest                              # all tests
uv run pytest tests/test_fnol_v1.py        # one file
uv run pytest tests/test_outbox.py -k name # one test
uv run python -m scripts.check_docs        # required docs exist + local md links resolve
uv run python -m scripts.ask_claims --mode local   # claim-assistant demo transcript, no network
uv run python -m scripts.eval_claims               # claim-assistant regression set (local rules; --mode gateway or --mode bedrock, --repeat 2, for the model)
uv run python -m scripts.eval_policy_search        # policy search test questions (W2-07); every miss side by side in .local/policy-search-eval.html (--mode titan adds meaning + combined; --rerank adds Haiku re-ranking off vs on, one call per question; also picks the strong/weak levels by its written rules and warns if the app's differ)
uv run python -m scripts.policy_data_findings        # every figure in docs/week-2/data-findings.md, from the files (W2-09; no names, no network)
uv run python -m scripts.show_config               # what the app will use after reading .env (key hidden)
```

Operational pressure reproductions (details in `docs/operations.md`):

```bash
uv run python -m scripts.pressure surge
uv run python -m scripts.mirror_import fixtures/polaris/extract_0043.psv
uv run python -m scripts.dispatch_outbox --crash-after 1
uv run python -m scripts.dispatch_outbox
```

Config comes from env vars in `app/config.py`; `Settings.from_env()` first loads a git-ignored `.env` (template: committed `.env.example`; shell values win) (`LOSS_DESK_DB`, `LOSS_DESK_SEED`, `LOSS_DESK_BRIDGE_KEY`, `LOSS_DESK_OUTBOX_LEDGER`, `LOSS_DESK_ASSISTANT` = `auto`/`gateway`/`bedrock`/`local`/`off`, `FDE_GATEWAY_BASE_URL`/`FDE_GATEWAY_KEY` (FDE program gateway, Claude Haiku), `LOSS_DESK_GATEWAY_MODEL`, `LOSS_DESK_MODEL` (Bedrock), `LOSS_DESK_MODEL_LOG` = `off`/`on`/`verbose` (developer log of each Bedrock call to stderr: HTTP status, error code, latency, tokens; never content or AWS error message text; `app/modernization/model_log.py`), `LOSS_DESK_POLICY_MEANING` (`auto`/`off`), `LOSS_DESK_POLICY_RERANK` (`off`/`on`), `LOSS_DESK_MODEL_TIMEOUT` (seconds, default 30), `LOSS_DESK_MODEL_MAX_TOKENS` (answer room, default 1000), optional `LOSS_DESK_BEDROCK_GUARDRAIL_ID`/`_VERSION` for Amazon Bedrock Guardrails, ...). `LOSS_DESK_ASSISTANT=bedrock` without credentials or region (or `gateway` without its address and key) fails at boot (`auto` falls back instead). The `Settings` dataclass default for the assistant is `local`, so tests never call a model. Tests build an isolated app via `create_app(Settings(database_path=tmp_path/...))` in `tests/conftest.py`; use its `client`, `choose_role(client, actor_id)` and `csrf_from(response)` helpers for mutation tests.

Ruff: line length 100, rules `E,F,I,B,UP,S` (bandit; `S101` ignored).

## Architecture

Dependency direction: `run.py -> app.main (create_app) -> routes -> auth/domain + services -> repositories -> app/db.py transaction helper -> SQLite`. Templates only consume route-provided view models; they never touch the DB or own authorization. Services/adapters are wired onto `app.state` in `app/main.py`.

- **Authorization**: `app/domain.py` holds roles, permissions, statuses and `ALLOWED_TRANSITIONS`; `app/auth.py` is the decisive server check (actor cookie + HMAC CSRF bound to actor). Hidden UI controls are not the boundary — `tests/test_security.py` calls forbidden endpoints directly. Mutations are form endpoints in `app/routes/web.py`; the JSON API (`app/routes/api.py`) is read-only.
- **Mutations**: every claim/evidence write goes through `app/services/` inside one transaction that also appends `claim_events` and `audit_log` (`services/common.record_audit`). Evidence is append-only; decided claims are immutable; audit log is append-only.
- **Claims**: creation freezes the *current* `policies.coverage_json` into `claims.coverage_snapshot_json` when first notice is recorded (not as of the loss date; see `docs/week-1/assessment.md`) — later policy changes never alter existing claims. Two verified evidence records are required before decision review; only adjusters change state/decide. An approval checks the settlement against the frozen snapshot and enqueues a `payment-instruction/v1` outbox row in the same transaction (`services/outbox.py`); `scripts/dispatch_outbox.py` dispatches at-least-once to `.local/outbox-dispatch.log` (consumers dedupe on `instructionId`).
- **Legacy (`app/legacy/`)** — executable constraints, each with tests:
  - `coverage.py` is the **only** reader of coverage JSON. Snapshots come in two permanent generations: gen-1 (`schemaVersion: 1`, cents, mainframe codes, `lim: 0` = unmigrated-limit sentinel → must be shown as unknown) and gen-2 (`schema_version: 2`, flat dollars). Never "upgrade" old snapshots with current policy values.
  - `polaris.py`: policies are a read-only mirror fed by sequenced pipe-delimited extracts (`fixtures/polaris/*.psv`). Stale/gapped files rejected whole, malformed rows quarantined, re-applying a file is an idempotent no-op.
  - `fnol_v1.py` + `routes/api_v1.py`: frozen 2019 partner contract at `POST /api/v1/fnol` (`X-Bridge-Key`, MMDDYYYY dates, cause codes, pinned acks, `submissionId` dedupe, audited payload-drift conflicts). Do not change the wire format.
  - `AS400-*` legacy case refs stay visible (`AS400-000000` = pre-migration unknown); migrated evidence may have an empty sha256 because the checksum backfill is paused (`backfill_jobs`).
- **Modernization seams (`app/modernization/`)**: `contracts.py` defines `ModelGateway`, `EvidenceRetriever`, `ToolSpec`, `WorkflowCheckpointStore` protocols; `local_baseline.py` has deterministic stand-ins (extractive summary gateway, keyword retriever, read-only tool specs). Seams may read repositories but must never record claim decisions. Not built yet: semantic retrieval/eval (cases in `training/evaluation/rag_cases.json`), orchestration.
- **Claim assistant (Week 1, ADR 0006)**: `claim_assistant.py` answers one question about one claim, read-only, via `POST /claims/<n>/ask`. Model input is built **only** by `claim_context.build_claim_packet` (field allowlist + redaction of holder name, address, `AS400-*` refs, email addresses and phone numbers); typed questions are redacted the same way via `ClaimPacket.clean_question` and the page says when something was removed. Add fields there deliberately and extend `tests/test_claim_assistant.py`. Week 1 tickets live in `docs/tickets/`. Policy wording comes from `policy_documents.document_for_loss` (version in force on the loss date, wording sections only, never the declarations page). Since W2-08 the app passes its `PolicySearch` to `ClaimAssistant(policy_search=...)`, so the packet holds only the passages that search finds for the redacted question (`build_claim_packet(..., question=, policy_search=)`); none found → `NOTHING_FOUND_CAVEAT` and the answer says the passages found do not cover it (prompt `claim-qa/v4`). A policy citation carries the passage's exact text, document id, edition and dates in force and opens in place under Sources used; without a `policy_search` the Week 1 whole-wording packet is unchanged. Tests: `tests/test_policy_citations.py`. Two model providers share one contract (ADR 0007): Claude Haiku 5.5 (`claude-haiku-5-5`, the gateway's only model; thinking disabled) through the FDE program gateway (`GatewayAnswerer`, official `anthropic` SDK with `base_url`, forced `record_answer` tool, `max_tokens` capped at 1024, `x-fde-feature` tag, a 429 with `x-should-retry: false` is the daily cap and is never retried; address and key only from env) and Amazon Nova Lite on Bedrock (`BedrockAnswerer`, Converse API, forced `record_answer` tool, credentials and region only from env: `AWS_BEARER_TOKEN_BEDROCK`, `AWS_REGION`). `auto` picks the gateway first, then Bedrock, then local rules. When `AWS_BEARER_TOKEN_BEDROCK` holds an `fdeg_` gateway key and `FDE_GATEWAY_BASE_URL` is set, Bedrock calls go to `{base}/bedrock` (the gateway's Converse route, which rejects cache points and guardrail configs, so both are left out there; Amazon itself rejects that key); each provider has its own model setting. `tests/conftest.py` hides the gateway env from every test; citations not in the packet are dropped; decision-seeking questions are declined before any model call, and a model answer that advises a decision (`DECISION_ADVICE_RE`) is never shown; a reply of unexpected shape is a handled schema miss, never an exception; any failure falls back to `LocalAnswerer`, and the page then says plainly that the AI model was not used (`ClaimAnswer.ai_not_used_reason`, W1-03). Day 4 (`docs/week-1/cost-and-guardrails.md`): requests are ordered stable-first with cache boundaries after the system prompt and the packet (never put volatile values before them); a schema miss gets exactly one corrected retry; an amount not in the packet is never shown (`unsupported_figures`); token counts only go to `UsageLedger` (`GET /api/assistant/usage`); optional Bedrock Guardrails via env. Prompt texts live only in `app/modernization/prompts.py` (`PROMPT_VERSION`). Transport: SDK/botocore retries are off; `_call` retries once, only on 429/5xx, with jittered backoff (`retry_delay`); timeouts are not retried; a request whose estimated input plus `maxTokens` exceeds `MODEL_TOKEN_BUDGET` is never sent. Tests pass `sleep=` so no retry waits for real. Never log questions, packets or answers.
- **Policy search (Week 2, ADR 0008)**: `policy_search.py` cuts each document's wording (never the declarations page) into passages labelled form number first, read from the document's own forms list and headings, text word for word. A search picks the claim's document in force on the loss date *before* ranking (`document_for_loss`); later amendments are listed as not in force and never searched; no document → "no policy document on file". Keyword ranking is BM25 with term statistics over the 22 distinct passage texts. The page is a read-only CSRF `POST /claims/<n>/policy-search`; search text is redacted with the claim's `Redactor` and never stored or logged. Search by meaning (W2-02, `policy_embeddings.py`): Titan Text Embeddings V2 (1,024 dims) through the gateway's Bedrock route; each distinct passage is embedded once and cached in `.local/policy-embeddings.json` (`model:dims:sha256`); the redacted search text is embedded per request and never cached. Keyword and meaning are merged by reciprocal rank fusion, and each hit says which method found it. `LOSS_DESK_POLICY_MEANING` = `auto` (default)/`off`. Optional re-ranking (`policy_rerank.py`, `LOSS_DESK_POLICY_RERANK` = `off` default/`on`): Claude Haiku via the gateway orders the top 8 as short ids P1..P8 with a forced `record_order` tool (prompt in `prompts.py`, `RERANK_PROMPT_VERSION`); unknown ids are dropped, it can only reorder, and passages it leaves out are not shown (an empty list means nothing answers). Any Titan or re-rank failure falls back with a plain notice on the page. `Settings` defaults are `off` for both so tests never call a model; tests use a fake embedder and fake re-rankers (`tests/test_policy_meaning.py`). Strong/weak levels (W2-05, `policy_levels.py`): per method (keyword, meaning, combined, re-ranked) a show level (below it a result is not shown; none left → "nothing matches" plus the forms list) and a strong level (else "Weak match" with a note). The numbers are picked from the test questions by the written `CHOICE_RULES` in `scripts.eval_policy_search`, which warns when the app differs; never change them by hand (`tests/test_policy_levels.py`). `search(..., apply_levels=False)` returns unmarked candidates, for the report only. `tests/test_policy_search.py` checks labels, exact text and privacy over all 215 documents.
- **Missing-item assistant (Week 3, ADR 0009, in progress)**: `missing_items.py` finds what a claim still needs with fixed rules (no AI; the first match is the one next item). `POST /claims/<n>/next-step` (adjusters only, `Permission.PREPARE_REQUEST`) runs `request_agent.RequestAgent`: LangChain `create_agent` (pinned 1.6.0, imported only there, and lazily) over five read-only lookups in `claim_tools.py`, served by an in-process MCP server built for one claim and one person. A lookup is found, nothing found or failed; an empty reply is failed, and a failed lookup means no draft. The `_guard` middleware checks every lookup and AI call and keeps `RunLimits` (values documented in ADR 0009; a test compares them). LangSmith tracing is forced off. It always uses the gateway (Haiku), even with `LOSS_DESK_ASSISTANT=bedrock`; otherwise the fixed lookups are read directly and the page says why. `services/assistant_runs.py` saves every run (`assistant_runs`, `assistant_run_steps`: record numbers, results, timings; never content or names); the assistant has no reference to it. `RunResult.note` is unchecked AI text; only `request_draft.with_draft` reads it, applies `problem_with` (strict pattern checks against the cited records' text) and either fills in the policyholder's name or replaces it with `standard_draft` and a `draft_*` reason. Standard drafts must pass the same checks (tested). Drafts are shown once, never saved or logged. Next-step prompt texts: `NEXT_STEP_PROMPT_VERSION` in `prompts.py`. `fnol_sources` keeps the partner's `reportedBy` for staff only, never for a model. Tests use a scripted chat model (`tests/test_request_agent.py`, `tests/test_request_draft.py`).
- **Seed**: `app/seed.py` is a deterministic mixed-generation seed (e.g. `JVM-HO-20481`; pre-migration claims `JVM-CL-250871`, `JVM-CL-250902`). Tests rely on its exact content.
- **Security headers/CSP** are set in `app/main.py` (same-origin only, no inline scripts/styles); keep JS/CSS in `app/static/`. Jinja autoescape stays on; user content is untrusted.
- **Handoff**: `handoff/*.json` are validated against `engineering-evidence-v1.schema.json` by `tests/test_handoff.py`.

Key decisions are recorded in `docs/adr/` (modular monolith, human authority, Polaris mirror, FNOL v1 compatibility, transactional outbox). `docs/repository-map.md` has a "start here by task" table. If you add docs, keep links valid for `scripts.check_docs`.
