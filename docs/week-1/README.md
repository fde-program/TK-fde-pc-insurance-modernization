# Week 1: quick proof of concept

Dana's ask: *"Give it a claim and its policy, ask it a few questions, and let me see what it says. Whatever you build can't get in the desk's way … please get to know the system the last contractor left us."*

| Deliverable | Where |
| --- | --- |
| Claim Q&A demo, in the app | **Ask about this claim** panel on every claim page (`/claims/<number>`) |
| Claim Q&A demo, transcript on five seeded claims | [demo-transcript.md](demo-transcript.md) |
| Honest read of the inherited system | [assessment.md](assessment.md) |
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

The demo calls Claude (`claude-opus-5-5`) when Anthropic credentials are available, and answers from local rules otherwise. To run it live:

```bash
ant auth login        # or set ANTHROPIC_API_KEY
uv run python -m scripts.ask_claims --mode claude --out docs/week-1/demo-transcript-claude.md
```

`LOSS_DESK_ASSISTANT` sets the app's mode: `auto` (default), `claude`, `local` or `off`. `off` removes the panel completely.

The committed transcript was generated in `local` mode because no credentials were available on the build machine. The local mode quotes matching record text and can't reason, so the Claude run is the one to show Dana. Run it before the demo and read it through first.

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
