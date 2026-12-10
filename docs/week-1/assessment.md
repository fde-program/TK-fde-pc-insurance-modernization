# Honest read of the Loss Desk system

For Dana Whitfield, Claims Operations Director. Written in Week 1 from reading the code, running it, and running its tests. All data in this repository is fictional.

## The short version

- **The desk itself is built carefully.** Every change to a claim goes through a server-side permission check, is written in one database transaction, and leaves an audit record. Evidence can't be edited after it's added. Decided claims can't be reopened. I would keep this core.
- **The data is not clean, and that matters for AI.** You said the older claims came over to Polaris in January and the data is clean. In this system, every claim from before the migration has a known gap. One has a coverage limit that was never migrated. Two of the three migrated evidence records can't be integrity-checked. Anything that reads claims to people has to say "unknown" in those places, not fill them in. The Week 1 demo does that.
- **Some problems need fixing before any volume goes through the system**, especially duplicate case references and the payment dispatcher. None of them came from this week's work, and none block the read-only demo.
- **The AI stand-ins the last contractor left are placeholders**, not AI. The "summary" just cuts the text short, and "retrieval" is word matching. They also aren't safe to connect to a real model as written: nothing removes policyholder names or addresses.

## What worried me, in order

### 1. The migrated data has gaps nobody is tracking as work

| What | Where | Why it matters |
| --- | --- | --- |
| `JVM-CL-250902` has a dwelling limit and deductible of 0, which is the marker for "not migrated". Its case reference is `AS400-000000`, the "unknown" placeholder. | `app/seed.py:113-114` | Any summary that reads "limit: $0" or fills in today's limit would be wrong. The claim screen shows "Not migrated". The demo says "unknown". |
| 2 of 3 migrated evidence records have no checksum, because the backfill job paused partway and was never restarted. | `backfill_jobs`, `app/seed.py:444-463` | Nobody can prove these records weren't changed. One of them is the estimate behind the $4,125 paid on `JVM-CL-250871`. |
| Status history between first notice and decision was not migrated. Migrated claims have no audit-log rows. | `app/seed.py:382-384` | A supervisor can't see how those claims reached their decision. |
| The policy document for the `JVM-CL-250902` term lists a $365,000 dwelling limit. | `fixtures/policy_documents/JVM-DOC-HO-19307-2025.md` | The real number may be recoverable, but only by a person checking the archived form. It must not be copied in automatically, because the frozen snapshot is the legal record. |
| One Polaris row (`JVM-HO-22118`) is quarantined, and no workflow exists to fix it. | `fixtures/polaris/extract_0043.psv:5` | Quarantined policies silently disappear from the desk. |

**Recommendation:** track a small data-remediation backlog: restart the checksum backfill, review unmigrated limits by hand, and work the quarantine queue. Until then, every AI feature must report these gaps instead of hiding them.

### 2. Case references will collide

New claims get a made-up `AS400-` reference: `884000` plus the last three digits of the claim number (`app/services/claims.py:90`). The seeded claims already use `AS400-884219`, `884227` and `884233`. Claim `JVM-CL-260219` will get `AS400-884219`, the same reference as `JVM-CL-260014`. Nothing in the database stops duplicates (`app/db.py:52`). The reference goes into payment instructions, so downstream reconciliation could match a payment to the wrong claim. New claims also get "AS400" references even though AS400 has been retired.

### 3. Payment and coverage checks are weaker than they look

- **Two dispatchers can send the same payment.** The outbox dispatcher reads every pending payment and then sends them, without claiming each row first (`app/services/outbox.py:92-117`). Two copies running at once each send every payment. Consumers are supposed to ignore duplicates, but that is a promise, not something the system enforces.
- **The approval limit check uses the largest coverage line, not the one that was damaged.** An other-structures loss can be approved up to the dwelling limit, and the deductible isn't considered (`app/services/claims.py:275`).
- **An empty Polaris coverage field turns the limit check off.** The claim is approved as "legacy-snapshot-unverified" (`app/legacy/polaris.py:83,104`, `app/legacy/coverage.py:60`).
- **Coverage is frozen when the notice is filed, not as of the loss date.** The docs say "at the loss date". For a loss reported after an endorsement change, the two differ: `JVM-HO-20481` was increased on 10/28. Late-reported losses on policies that are now cancelled can't be filed at all.

### 4. Evidence and role rules have holes

- Evidence can be added to approved or denied claims (`app/services/evidence.py:32-36`).
- An evidence reviewer can add a record and then verify it themselves.
- Every new claim is assigned to the same adjuster.
- The role switcher accepts the internal `fnol.bridge` system account if it's posted directly (`app/routes/web.py:44-58`). The CSRF token never expires, and default secrets sit in source. This is acceptable only because the role switcher is explicitly a local demo, not real sign-in.
- The JSON API returns raw coverage, so the "0 = not migrated" marker reaches API consumers as a real $0.

### 5. The contractor's placeholder: what worries us

**What it is.** The previous contractor left an "AI layer" that isn't AI. It's wired into the app (`app/main.py:66-67`), but no screen uses it yet.

- The **"summary"** (`DeterministicSummaryGateway`, `app/modernization/local_baseline.py:19`) keeps the first part of the text and cuts the rest.
- The **"search"** (`KeywordEvidenceRetriever`) counts matching words and returns the first 180 characters of each matching record.
- A **relationship export** (`relationship_export`, served at `/api/relationships`) lists policies, claims and evidence for a future graph tool.

**What worries us, most serious first.**

1. **Nothing in it removes personal details.** The model-input contract (`app/modernization/contracts.py`) accepts any text. If someone connected a real AI service to it as written, policyholder names, property addresses and AS400 references in claim and evidence text would be sent out.
2. **The export labels every policy with the policyholder's name** (`app/modernization/local_baseline.py:115`). Anything built on it for AI, such as a graph or retrieval tool, would carry names by default.
3. **Cutting text short can drop the part that matters.** A summary that stops after a fixed number of words, or a 180-character excerpt, can lose "limit not migrated", "checksum missing" or "rejected". The reader sees a confident fragment.
4. **The search treats all evidence as equal.** It returns rejected records and records with no checksum, with no warning.
5. **It looks finished when it isn't.** The output is labelled "summary" and "retrieval", and the gateway marks its result as a fallback internally, but nothing would show that to a supervisor. Someone could put it on a screen thinking it was working AI.
6. **Evidence text is written by outsiders.** Notes on photos, contractor estimates and adjuster notes are untrusted. Passed unchanged to a model, they are a route for instructions hidden in the text.

**What we did about it.** The Week 1 assistant doesn't use any of this. It builds its own input from an explicit list of allowed fields, removes names, addresses and AS400 references from the record **and from the typed question** (ticket [W1-02](../tickets/W1-02-keep-personal-details-away-from-the-ai.md)), checks every citation, and labels the answer's source. Tests cover each of those.

**What we recommend.** Don't connect a real model to the placeholder. Either retire it or rebuild it on the same allowlist and redaction, with the CI guard in spec ticket LD-104.

### 6. Smaller things

- The handoff test fails on a fresh Windows checkout. Git converts line endings to CRLF, which changes the files' SHA-256 hashes (`tests/test_handoff.py:47`). A `.gitattributes` file fixes it.
- SQLite connections are left for Python's garbage collector to close. On Windows that keeps the database file locked (`app/db.py:152`).
- The 30 retrieval evaluation cases in `training/evaluation/rag_cases.json` are never run.
- Git on this workstation can't write branch history (reflog) files. I worked around it with `-c core.logAllRefUpdates=false`. This is local to my machine, not a repository problem.

## What I'd keep

- Server-side permission checks on every action, covered by tests that call forbidden endpoints directly.
- Writes run in `BEGIN IMMEDIATE` transactions. The payment row is written in the same transaction as the decision.
- The Polaris import: it rejects stale or out-of-sequence extracts, quarantines bad rows, and does nothing when an extract is re-applied.
- The partner FNOL bridge: duplicate submissions are detected, and changed resubmissions are recorded as conflicts in the audit log.
- `app/legacy/coverage.py` treats "not migrated" as unknown instead of zero.
- The documentation is honest about what the system is not.

## What the Week 1 demo does about all this

- **Read-only.** It answers questions and writes nothing. Tests confirm that no claim, evidence, event, audit or payment row changes.
- **Allowlist and redaction.** It sends only the fields listed in [`app/modernization/claim_context.py`](../../app/modernization/claim_context.py). Names, addresses, loss locations and `AS400-*` references are removed, from the claim record and from the question a user types, and there is a test for each seeded claim.
- **Coverage from the frozen snapshot only.** It never takes coverage from today's policy. The policy document's declarations page, which carries the name, address and limits, is never sent.
- **Unknowns stay unknown.** "Not migrated" is reported as unknown, with the reason attached to every answer.
- **Citations are checked.** Every factual answer cites record ids. Ids that aren't in the claim's record are dropped, and an answer left with none is flagged.
- **No recommendations.** "Should we approve this?" is declined before any model is called.
