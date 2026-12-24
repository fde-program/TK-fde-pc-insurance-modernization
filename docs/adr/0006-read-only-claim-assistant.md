# ADR 0006: Read-only claim assistant with allowlisted model input

- **Status:** Accepted for the Week 1 proof of concept
- **Date:** 2026-12-09

## Context

Claims Operations asked to see "something quick": give an AI a claim and its policy, ask questions, see what it says, without getting in the desk's way. The repository already has a `ModelGateway` placeholder, but nothing removes personal data before text reaches it. The migrated data has gaps: unmigrated limits, missing checksums and placeholder case references. The risk partner asked for no decision recommendations in a first release.

## Decision

- Add `ClaimAssistant` (`app/modernization/claim_assistant.py`), which answers one question about one claim and never writes.
- Build model input only from `build_claim_packet` (`app/modernization/claim_context.py`). It is an explicit field allowlist, plus redaction of the policyholder's name, address and `AS400-*` references in free text.
- Coverage comes only from the frozen snapshot via `app/legacy/coverage.py`. Unknown amounts stay unknown.
- Policy wording comes from `app/modernization/policy_documents.py`, which uses the document version in force on the loss date and never the declarations page.
- The model answers through one `Answerer` interface with a fixed `answer`, `citations` and `uncertainty` format. The code keeps only citations that exist in the packet.
  - **Default (amended 2026-12-09):** Amazon Nova Lite (`us.amazon.nova-lite-v1:0`) on Amazon Bedrock through the Converse API, with a forced answer tool. Credentials and region come from the environment only.
  - **Amended 2026-12-10:** the Claude API path was removed. Amazon Bedrock is the only model provider; `LOSS_DESK_MODEL` can name another Bedrock model.
  - **Amended 2026-12-15:** Claude Haiku through the FDE program gateway is added as a second provider, chosen first in `auto` mode. See [ADR 0007](0007-fde-gateway-claude-haiku.md).
- A deterministic `LocalAnswerer` handles missing credentials, API errors, refusals and timeouts. `LOSS_DESK_ASSISTANT=off` removes the feature.
- Decision-seeking questions are declined before any model call.
- The UI is one CSRF-protected `POST /claims/<n>/ask` that renders the answer in place and stores nothing.

## Consequences

- The feature can't change claim state, and tests check that.
- Behind the `Answerer` interface, other Bedrock models or a Google Cloud provider can be added without touching the packet or the UI (spec ticket LD-205). Changing the model needs the evaluation set (LD-102) to be re-run.
- Answers cost one model call per question. There is no caching yet.
- The local fallback is weak at open questions. It quotes matching text and says it can't reason.
- Name redaction works on known values from the policy row, and on the names and addresses it had before a Polaris extract changed them (kept since 12/24/2026; earlier changes were not recorded). A name that appears only in free text and nowhere in the policy row would not be caught. The allowlist keeps the main free-text fields small, and LD-104 adds a CI guard.
