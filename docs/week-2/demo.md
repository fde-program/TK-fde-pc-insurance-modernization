# Week 2 · Demo script, transcript and results

For Dana Whitfield (Claims Operations), Gareth Holloway (Policy Library) and the sign-off reviewers. Ticket: [W2-10](../tickets/W2-10-week-2-demo-and-read-out.md). Rehearsed on 12/17/2026 on a fresh database. All data is fictional.

The question for the week: *could finding the right part of a claim's policy be less painful, and how would we know it's finding the right thing?* The demo answers the first half on real claims. The [results](#results) answer the second.

## Before you start

```bash
uv sync --locked --group dev
uv run python -m scripts.reset_db      # fresh database, same seeded claims every time
uv run python run.py                   # http://127.0.0.1:8765/welcome
```

- Choose **Work as Eli** (claims adjuster).
- Search by meaning and re-ranking need the program gateway set up in `.env` (`FDE_GATEWAY_BASE_URL`, `FDE_GATEWAY_KEY`, `AWS_BEARER_TOKEN_BEDROCK`, and `LOSS_DESK_POLICY_RERANK=on`). `uv run python -m scripts.show_config` should say the search is "combined, then re-ranked by Claude Haiku". Without the gateway the same scenes run on keyword search, and the page says so.
- Each search costs one Titan embedding and one Claude Haiku call. Scene 5 adds one answer call.

## The five scenes

| # | Claim | Type into "Search this claim's policy" (or Ask, for scene 5) | What to point out |
| --- | --- | --- | --- |
| 1 | `JVM-CL-260015` (auto, 10/26/2026) | who pays my doctor bills after the crash | A caller's words, not the policy's. The right passage comes first, marked Strong, labelled form number first, quoted word for word. |
| 2 | `JVM-CL-260014` (wind, 10/24/2026) | a tree hit the garage | The search uses the version in force on the loss date. The amendment from 10/28 is listed as not in force and never searched. |
| 3 | `JVM-CL-250871` (hail, 07/19/2025) | how is the roof paid out | This policy is on the older 07/19 form. The answer is its roof rule (replacement cost), not today's form (actual cash value for roofs over 15 years). |
| 4 | `JVM-CL-260015` | flood damage to the basement | An auto policy says nothing about basements. The page says so plainly and offers the forms list, instead of showing a passage that only looks similar. |
| 5 | `JVM-CL-260014` | Ask: Is the garage covered for the branch damage? | The assistant's answer lists the policy passages under Sources used. Each opens in place with the exact wording, document id, edition and dates in force. |

Then open the evaluation report (see [Results](#results)) and show one miss side by side.

## Transcript (12/17/2026, fresh database)

Copied from the page. Lists of forms are shortened with "…".

### Scene 1: a caller's words, JVM-CL-260015

> **Search:** who pays my doctor bills after the crash
>
> Searches only the wording of JVM-PA-18732 that was in force on the loss date, 2026-10-26. Passages are quoted exactly as the policy document says them; matching words are highlighted. Searching changes nothing.
>
> Policy document JVM-DOC-PA-18732-2026, in force from 04/15/2026.
>
> These results were put in order by Claude Haiku, which can only reorder passages from this policy and leave out ones that don't answer your search. It can't add a passage or change any wording.
>
> **JV-PA PA AM (01/24) Pennsylvania Amendatory Endorsement** · Strong match
> JVM-DOC-PA-18732-2026, in force from 04/15/2026
> • The insured has selected the limited tort option shown on the declarations.
> • First-party medical benefits apply up to the limit shown on the declarations.
> *Found by meaning · Moved up 2 by re-ranking*
>
> **JV-PA 1 (01/24) Personal Auto Policy · Part A: Liability** · Strong match
> JVM-DOC-PA-18732-2026, in force from 04/15/2026
> We pay damages for bodily injury or property damage for which an insured becomes legally responsible because of an auto accident, up to the limit shown, and we defend the insured. […]
> *Found by keyword and by meaning*

Keyword search alone misses this one: "doctor bills" shares no word with "first-party medical benefits".

### Scene 2: the right version, JVM-CL-260014

> **Search:** a tree hit the garage
>
> Searches only the wording of JVM-HO-20481 that was in force on the loss date, 2026-10-24. […]
> Policy document JVM-DOC-HO-20481-2026, in force from 01/01/2026.
>
> **JV-HO 3 (01/24) Homeowners Special Form · Section I: Perils insured against** · Strong match
> Coverages A and B insure against risk of direct physical loss to property, unless the loss is excluded below. […]
> Windstorm or hail damage to the inside of a building is covered only when the wind or hail first makes an opening in the roof or a wall. Damage caused by a tree, limb or branch thrown by wind is covered as windstorm.
> *Found by keyword and by meaning*
>
> **JV-HO 3 (01/24) Homeowners Special Form · Section I: Property coverages** · Strong match
> • Coverage B, Other structures: structures on the residence premises set apart from the dwelling by clear space, such as a detached garage or shed. […]
>
> **JV-HO 3 (01/24) Homeowners Special Form · Section I: Conditions** · Strong match […]
>
> This policy's forms and sections: JV-HO 3 (01/24) Homeowners Special Form · … · JV-HO OR AM (01/24) Oregon Amendatory Endorsement
>
> **Not in force on the loss date**
> JVM-DOC-HO-20481-2026-A1, from 10/28/2026. Not in force on the loss date, so it is never searched.

### Scene 3: the older form, JVM-CL-250871

> **Search:** how is the roof paid out
>
> Searches only the wording of JVM-HO-17254 that was in force on the loss date, 2025-07-19. […]
> Policy document JVM-DOC-HO-17254-2024, in force from 11/01/2024.
>
> **JV-HO 3 (07/19) Homeowners Special Form · Section I: Conditions** · Strong match
> • Loss settlement: buildings under Coverages A and B are settled at replacement cost without deduction for depreciation, up to the limit. Roof surfaces are settled at replacement cost. We do not pay to replace undamaged material to match repaired or replaced material.
> • Suit against us: no action can be brought against us unless it is started within one year after the date of loss. […]
> *Found by keyword and by meaning*

Compare scene 2's policy, on the 01/24 form: "Roof surfaces more than 15 years old on the date of loss are settled at actual cash value." The difference is listed in the [data findings](data-findings.md).

### Scene 4: nothing found, JVM-CL-260015

> **Search:** flood damage to the basement
>
> Policy document JVM-DOC-PA-18732-2026, in force from 04/15/2026.
>
> Claude Haiku checked the closest passages and found none that answers your search. It can't add a passage or change any wording.
>
> No passage in this policy matches your search. Browse the policy's forms below.
>
> This policy's forms and sections: JV-PA 1 (01/24) Personal Auto Policy · Part A: Liability · Part D: Coverage for damage to your auto · Part E: Duties after an accident or loss · JV-PA PA AM (01/24) Pennsylvania Amendatory Endorsement

### Scene 5: an answer that cites the passage, JVM-CL-260014

> **Ask:** Is the garage covered for the branch damage?
>
> Yes, the garage is covered for the branch damage. The loss is due to a wind-thrown branch, which is covered under Coverage B, Other structures, as per the policy wording.
>
> **Sources used**
> ▸ JV-HO 3 (01/24) Homeowners Special Form · Section I: Property coverages `JVM-DOC-HO-20481-2026`
> > Document JVM-DOC-HO-20481-2026, edition 01/24, in force 01/01/2026 to 12/31/2026. Quoted word for word from the policy document.
> > • Coverage B, Other structures: structures on the residence premises set apart from the dwelling by clear space, such as a detached garage or shed. […]
>
> ▸ JV-HO 3 (01/24) Homeowners Special Form · Section I: Perils insured against `JVM-DOC-HO-20481-2026`
>
> Answered by bedrock / us.amazon.nova-lite-v1:0 · prompt claim-qa/v4

The assistant was given only the passages the search found for this question, never the declarations page. It does not approve or deny: the decision stays with the adjuster (see open question 4).

## Results

Our own 40 test questions (`training/evaluation/policy_search_cases.json`): 35 with a right passage, 5 where the policy has nothing to say. 7 of the 35 are asked twice, once in a caller's words and once in the policy's words. Each question is asked of one claim's policy on one loss date, exactly as the page asks it.

```bash
uv run python -m scripts.eval_policy_search                        # keyword only, no network
uv run python -m scripts.eval_policy_search --mode titan           # + meaning and combined
uv run python -m scripts.eval_policy_search --mode titan --rerank  # + re-ranking (40 Haiku calls)
```

Every miss is written side by side, with both passages quoted, to `.local/policy-search-eval.html`.

### Results per search method

Run on 12/17/2026. Keyword, meaning and combined: one run, Titan used for every question. Re-ranked: one run with Haiku; Titan fell back to keyword on 1 of its 40 questions.

| | Keyword | Meaning | Combined | **Combined + re-ranked (the page)** |
| --- | --- | --- | --- | --- |
| Right passage first | 22/35 | 26/35 | 25/35 | **35/35** |
| Right passage in the top 3 | 24/35 | 34/35 | 34/35 | **35/35** |
| Honest "nothing found" | 4/5 | 1/5 | 1/5 | 2/5 |
| Passage from the wrong policy or version (must be 0) | 0 | 0 | 0 | **0** |
| A passage that must never come back came back (must be 0) | 0 | 0 | 0 | **0** |
| Marked Strong, but wrong | 1 | 0 | 0 | 3 |
| Caller's words, found first | 2/7 | 5/7 | 5/7 | **7/7** |
| Same questions in the policy's words, found first | 7/7 | 6/7 | 6/7 | 7/7 |

Re-ranking against combined, question by question: it fixed 11 (10 right passages moved to first, and 1 "nothing found" now right) and broke none.

The contractor's 3 test cases (`rag-001` to `rag-003`) all pass. They search claim evidence, not policy wording, so they are reported apart.

### The misses

**Keyword (12):** the caller-language gap. Found nothing or the wrong passage for:
`260014-how-long-to-report-caller`, `260014-visitor-hurt-caller`, `250871-roof-payout-caller`, `250871-time-to-sue-caller`, `250902-cancel-notice-caller` (wrong), `260016-burst-pipe-caller`, `260015-hit-at-light-caller`, `260015-doctor-bills-caller`, `30682-wind-deductible-caller` (wrong), `30682-stolen-ring-caller`, `32371-home-bakery-caller`; and returned a passage where there is none: `61247-drain-before-amendment`. Its one Strong-but-wrong result is in the report.

**Meaning (5) and combined (5):** the same five. `30682-stolen-ring-caller` returns the wrong passage. Four questions with no answer return a passage: `260014-drain-backup-none`, `260015-flooded-basement-none`, `61247-drain-before-amendment`, `49333-sewage-before-amendment`.

**Combined + re-ranked (3):** all three are questions with no answer, where a passage came back and was marked Strong:
- `260014-drain-backup-none`: drain backup on a policy without the water backup endorsement.
- `61247-drain-before-amendment`: drain backup on a loss before the amendment that added it.
- `49333-sewage-before-amendment`: sewage backup, same pattern.

These are the main known weakness: when a policy is *nearly* about the question (the general water exclusions), re-ranking keeps the passage instead of saying nothing matches. An adjuster reading the passage would see it excludes or doesn't mention the cover, but the Strong mark overstates it.

### Strong and weak levels

The levels in `app/modernization/policy_levels.py` were picked from these questions by the written rules in `scripts.eval_policy_search` (W2-05). On the 12/17 run the rules picked the same levels the app uses, with no warning.

## Open questions for Gareth and Dana

Carried forward from the [spec](spec.md#working-assumptions-not-yet-confirmed-we-proceed-on-these) and the [data findings](data-findings.md).

| # | For | Question | Why it matters |
| --- | --- | --- | --- |
| 1 | Gareth | `JVM-HO-22118` is in Polaris with no policy document. Is that expected, and who can supply it? (A1) | A claim on it gets "No policy document on file". The full book is about 120,000 policies; how many more are like it is unknown. |
| 2 | Gareth | Would the Policy Library review our 40 test questions and their right answers? (A5) | They are our best judgment, not yet the Library's. The results are only as good as the answers we marked right. |
| 3 | Gareth | Is the 07/19 homeowners form still issued, or only on older policies? (A3) | It decides whether new claims can still land on the older roof and seepage rules. |
| 4 | Dana | In scene 5 the assistant said "Yes, the garage is covered". It quoted the right wording, but should it state a coverage reading at all, or only point to the passages? | The assistant never approves or denies; whether a plain-language coverage reading is welcome is a Claims Operations call. |
| 5 | Dana | With re-ranking on, 3 of 5 "nothing matches" questions still return a passage marked Strong. Keep re-ranking on (35/35 found first), or ask for a stricter "nothing found" first? | It is the trade-off between finding the right passage and never overstating a near miss. |
| 6 | Dana | Each search with re-ranking costs one Titan and one Haiku call. Is that acceptable for every search, or only on request? | The gateway has a daily allowance, and a burst of searches can be briefly throttled (the page then falls back to keyword search and says so). |
