# Week 1: quick proof of concept

Dana's ask: *"Give it a claim and its policy, ask it a few questions, and let me see what it says. Whatever you build can't get in the desk's way … please get to know the system the last contractor left us."*

| Deliverable | Where |
| --- | --- |
| Claim Q&A demo, in the app | **Ask about this claim** panel on every claim page (`/claims/<number>`) |
| Claim Q&A demo, transcript on five seeded claims | [demo-transcript.md](demo-transcript.md) |
| Honest read of the inherited system | [assessment.md](assessment.md) |
| Week 1 tickets, one file each (W1-01 to W1-07) | [docs/tickets/](../tickets/README.md) |
| Day 3: requirements synthesis, prompt contract and regression set | [claim-qa-prompt-contract.md](claim-qa-prompt-contract.md) |
| Day 4: prompt caching, token tracking and output guardrails | [cost-and-guardrails.md](cost-and-guardrails.md) |
| Spec, user stories and tickets for what comes next | [spec.md](spec.md) |
| Supervisor screen, first sketch | Design canvas *Supervisor Triage Sketch* on claude.ai (private to the author until shared); described below |
| Decision record | [ADR 0006: read-only claim assistant](../adr/0006-read-only-claim-assistant.md) |

## Run the demo

```bash
uv sync --locked --group dev
uv run python -m scripts.reset_db
uv run python run.py                               # open a claim, use "Ask about this claim"
uv run python -m scripts.ask_claims --mode local   # regenerate the transcript with no network
```

The demo runs on **Amazon Bedrock with Amazon Nova Lite** (`us.amazon.nova-lite-v1:0`) when AWS credentials are available, and answers from local rules otherwise.

### Where to put the Bedrock key

Put them in a `.env` file at the project root. Copy the committed template first:

```powershell
Copy-Item .env.example .env
```

Then fill in `.env`. It is git-ignored, so the key never reaches the repository; `.env.example` holds names only and is the file that is committed. Values set in the shell still win over `.env`. Check what the app will use, with the key hidden:

```powershell
uv run python -m scripts.show_config
```

| Variable | Value | Required |
| --- | --- | --- |
| `AWS_BEARER_TOKEN_BEDROCK` | Your Bedrock API key. `AWS_PROFILE` or access keys also work | Yes |
| `AWS_REGION` | The region the key and model access are in, for example `us-west-2` | Yes |
| `LOSS_DESK_MODEL` | Another Bedrock model or inference-profile id | No, default `us.amazon.nova-lite-v1:0` |
| `LOSS_DESK_ASSISTANT` | `auto` (default: Bedrock if credentials are set), `bedrock` (always call the model), `local` (no model) or `off` | No |
| `LOSS_DESK_BEDROCK_GUARDRAIL_ID` / `_VERSION` | An Amazon Bedrock guardrail to screen every call | No |

The full list, with comments, is in [`.env.example`](../../.env.example).

```powershell
uv run python run.py
uv run python -m scripts.ask_claims --mode bedrock --out docs/week-1/demo-transcript-nova.md
```

The answer footer shows `bedrock / us.amazon.nova-lite-v1:0` when Nova answered. If it shows `local-rules`, the reason is printed beside it (no credentials, an AWS error code, a missing region).

How the Bedrock call works: the Converse API, temperature 0, and one forced `record_answer` tool whose input schema is `answer`, `citations` and `uncertainty`. The same allowlisted packet, decision guard and citation check apply as for any model. Only the AWS error code is shown on failure, never the AWS message.

The committed transcript was generated in `local` mode because no credentials were available on the build machine. Local mode quotes matching record text and can't reason, so run the Nova transcript before the demo and read it through first.

## How it stays out of the desk's way

- **Read-only.** One `POST /claims/<n>/ask` endpoint renders an answer and writes nothing. Tests compare row counts on claims, evidence, events, audit and payments before and after.
- **What gets sent.** Model input is built from an explicit allowlist in `app/modernization/claim_context.py`:
  - the claim's fields, with free text scrubbed
  - the frozen coverage snapshot, read through `app/legacy/coverage.py`
  - the evidence records
  - the policy *wording* in force on the loss date

  Names, addresses, loss locations, `AS400-*` references and the declarations page are never sent.
- **Unknowns stay unknown.** Unmigrated coverage amounts are reported as unknown, and the claim's data caveats are attached to every answer.
- **Citations are checked.** Every answer cites record ids. Ids the claim's record doesn't contain are dropped, and an answer left with none is flagged as unsupported.
- **No decisions.** Approve, deny, pay or settle questions are declined before any model call.
- **Failures fall back.** A missing key, an outage, a refusal or a timeout (45 s) falls back to the local answer, with the reason shown.
- **Nothing is logged.** Questions, packets and answers are not logged or stored.

## Supervisor sketch (v0.1)

A read-only **Morning triage** board for a new claims-supervisor role:

- **Summary counts:** open claims, those needing a person first, and those ready for adjuster review.
- **Filters:** all open, needs a person, new since yesterday, legacy data issues.
- **One card per open claim, ranked by what's blocking it.** Each card has the status, flag chips (no evidence, unverified statement, policy amended after the loss), a two-to-three-sentence brief with every sentence linked to its record, and "Ask about this claim".
- **Legacy data watch panel:** the unknown limit on `JVM-CL-250902`, evidence without checksums, and the paused backfill.
- **"What this screen won't do" panel:** no recommendations, no writes, no personal data sent to a model.

It has no approve, deny or pay controls. Spec stories S1–S5 describe it; tickets LD-201 to LD-204 build it.
