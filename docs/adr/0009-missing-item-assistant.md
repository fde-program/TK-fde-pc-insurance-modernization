# ADR 0009: Missing-item assistant

**Status:** Accepted for the Week 3 version · **Date:** 12/23/2026 · **Tickets:** [W3-02](../tickets/W3-02-the-assistant-looks-the-claim-up-itself.md), [W3-08](../tickets/W3-08-when-a-lookup-fails-or-the-ai-goes-off-track.md)

## Context

Adjusters want one click that looks a claim up and drafts a note about the next missing item. Dana's rules: it suggests and adjusters decide, it never gains access, and she can see what it looked at. The full design is in [docs/week-3/design.md](../week-3/design.md).

## Decision

- **Fixed rules find what's missing.** The AI only looks things up and writes the note.
- **LangChain runs the loop, and nothing else.** We use `create_agent` with five read-only lookups, offered by an MCP server that lives inside the app for one run and opens no port.
- **The app fixes the claim and the person before the loop starts.** Lookups take neither, so the AI can't change them. Each lookup checks the person's permission again.
- **Our own code checks every lookup before it runs,** counts AI calls, keeps the limits and records what really ran.
- **A lookup has three results:** found, nothing found, or failed. An empty reply is a failure. A failed lookup means no draft.
- **Every run is saved** with a run number, before it starts and when it ends. It holds record numbers, results and timings. It never holds claim text, search words, the note or names.
- **LangChain's tracing service (LangSmith) is switched off in code** for every run, whatever the environment says.

## Limits for one run

| Limit | Value | Why |
| --- | --- | --- |
| AI calls | 6 AI calls | Five lookups can share turns, with room for one correction |
| Same lookup | Once, policy search included | A repeat means it is stuck |
| Requests outside its access | One is refused with a reason. A second ends the run | One mistake is normal. Two means it is off track |
| Total time | 60 seconds | Someone is waiting |
| Size of one AI call | 8,000 tokens, with room for the answer | The Week 1 budget |

These were starting values. The Week 3 test-claim report averaged 2.0 AI calls and about 5,200 tokens a request, so we kept them as ceilings.

When a limit is reached or the AI is unavailable, the app reads the fixed lookups itself, uses the standard draft and says why.

## Consequences

- More packages to keep up to date. `langchain.mcp` is in beta, so LangChain is pinned to 1.6.0, the course's version, and only `request_agent.py` imports it.
- The assistant always uses the program gateway, even with `LOSS_DESK_ASSISTANT=bedrock`, which picks the model for claim questions. Without the gateway's address and key, or with `local` or `off`, it gives the standard draft.
- All runs share one background event loop, because LangChain keeps one connection pool per process.
- The time limit stops the AI, but it waits for a lookup that is already running to finish.
- The assistant has no way to write or send, so there is no approval pause inside the loop. Approval is a separate step by the adjuster ([ADR 0002](0002-human-authority.md)).
