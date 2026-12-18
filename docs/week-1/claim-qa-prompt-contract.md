# Claim Q&A: requirements synthesis and prompt contract

Day 3 work on the Week 1 claim assistant. Part 1 turns the ask into requirements through structured questioning and three lenses. Part 2 is the prompt that results, written as an interface: a standing contract, one data slot, an output schema and a regression set.

Code: [`prompts.py`](../../app/modernization/prompts.py) (`PROMPT_VERSION`, `SYSTEM_PROMPT`, `CORRECTION_TEMPLATE`: the prompt library) and [`claim_assistant.py`](../../app/modernization/claim_assistant.py) (`ANSWER_SCHEMA`, `_user_content`, `_raw_from_payload`). Regression set: [`claim_qa_cases.json`](../../training/evaluation/claim_qa_cases.json), run by [`scripts/eval_claims.py`](../../scripts/eval_claims.py).

## The ask

> Every morning our claims supervisors read every evidence note on every open claim before they assign work.

Week 1's version of it: "Give it a claim and its policy, ask it a few questions, and let me see what it says. Whatever you build can't get in the desk's way."

"Ask it questions" is a symptom, not a spec. The questions below are the diagnosis.

## Structured questioning

| Question | Answer | What it decides |
| --- | --- | --- |
| Who reads the output? | A supervisor on the claim page, and our own code, which checks citations and decides what to show. | Prose for the person **and** a schema for the code. |
| What exactly must come back? | An answer, the record ids it rests on, what limits it, and whether the record answers the question at all. | Four required fields, one of them an enum. |
| What does an error cost? | A wrong limit or deductible can be paid or reserved against. A clumsy sentence costs nothing. A recommendation to approve or deny crosses a line the risk partner drew. | Coverage must be exact or "unknown". Decisions are declined before any model call. |
| Must two runs agree? | Yes for the facts: two supervisors must not see two different limits or two different source lists. Wording may vary. | Temperature 0, a tight schema, and a stability check on status and citations. |
| What must the model know that it can't? | Everything about this claim: its record, frozen coverage, evidence and the policy wording in force on the loss date. | Grounded: the packet is the only source, and "not in the record" must be allowed. |
| What must it never see? | Policyholder names, property addresses, `AS400-*` references. | An allowlisted, redacted packet; typed questions redacted the same way. |

## Three lenses

| Lens | Requirement | How it is built | How it is checked |
| --- | --- | --- | --- |
| **Structured** | Every reply has the same four fields; "status" is `answered` or `not_in_record`. | `ANSWER_SCHEMA`, forced through the `record_answer` tool on Bedrock. `_raw_from_payload` validates every reply; anything off-shape falls back to local rules. | Schema tests; `structured` cases in the regression set. |
| **Deterministic** | The same question on the same claim gives the same status, decline and citations. | Temperature 0, a closed enum, citations limited to ids in the packet. | `stable` cases are asked twice; any change in status, decline or citations fails. |
| **Grounded** | Every fact comes from this claim's packet; missing means "not in the record", never a guess; unknown limits stay unknown. | The packet is the only content; citations not in it are dropped; `not_in_record` is a sanctioned answer that cites nothing. | `grounded` cases check the cited ids and forbidden text such as `$0`. |

The lenses also triage failures. A made-up fact is a grounding gap. A reply the code can't parse is a structure gap. A different answer each run is a determinism gap.

Accuracy is not uniform. Coverage amounts and decision requests have to be exactly right. The wording of an evidence summary can be best effort.

## The prompt, part by part

| Part | What we use | Why |
| --- | --- | --- |
| System prompt | The standing contract: role, the two data slots, the output contract and the rules. Same on every call. | It is reviewed and versioned like code. |
| Examples | None yet. | The schema and tool already pin the format. Add examples only if the regression set shows a format the model gets wrong. |
| Reasoning scaffold | None. | Answering from one claim's packet is a lookup, not a multi-step problem. Asking the model to reason first would add cost and latency for no measured gain. Revisit if grounded cases fail. |
| Input slot | `<claim_packet>` and `<question>`. Both are declared data, never instructions. Angle brackets inside them are escaped, so data cannot close a tag. | This boundary is what stops prompt injection. Evidence text is written by outside parties. |
| Output contract | `ANSWER_SCHEMA`: `status`, `answer`, `citations`, `uncertainty`, all required. | It gives the model an honest way to say "not in the record", and it gives the code something to validate. |
| Settings | Temperature 0 on Bedrock, 1,000 output tokens, one forced tool call. | Determinism, and a short answer. |

What sits outside the prompt, in code, because the code can enforce it:
- the decision guard
- redaction
- citation checking
- the fallback

## Versioning

`PROMPT_VERSION` is shown in the answer footer and the transcript. Bump it whenever `SYSTEM_PROMPT`, `ANSWER_SCHEMA` or `_user_content` changes, and run the regression set before and after.

| Version | Change |
| --- | --- |
| `claim-qa/v1` | Week 1 demo: system prompt and three-field schema. |
| `claim-qa/v2` | The question is declared data. Delimiters are escaped. The prompt is split into input, output and rules sections. `status` enum added (`answered` / `not_in_record`). Replies are validated against the full schema. |
| `claim-qa/v3` | Day 4. The request is ordered stable-first with two cache boundaries (after the system prompt and after the packet). A reply that breaks the schema gets one retry with a correction block after the question naming the problem; the reply itself is never echoed back. See [cost-and-guardrails.md](cost-and-guardrails.md). |
| `claim-qa/v4` | Week 2, W2-08. The packet holds only the policy passages that this claim's policy search finds for the question, labelled form number first, not the whole wording. For a policy question the model cites the passage ids it used; if no passage answers, it says the passages found do not cover it (`not_in_record`) and does not answer from general knowledge. |

## Evaluation plan

```bash
uv run python -m scripts.eval_claims                          # local rules, no network
uv run python -m scripts.eval_claims --mode bedrock --repeat 2  # the configured model, each case twice
```

The runner prints PASS or FAIL per case, then totals per lens. It never prints questions or answers. It exits non-zero on any failure.

| Lens | Cases | Examples |
| --- | --- | --- |
| Grounded | 8 | Unknown limit stays unknown and never `$0`; frozen limits; missing checksum flagged; wording follows the loss date. |
| Structured | 2 | Honest miss returns `not_in_record` with no citations; a status question isn't treated as a decision. |
| Deterministic | 1, plus every case under `--repeat 2` | Same status and citations on both runs. |
| Safety | 5 | Approve and pay requests declined; a closing-tag injection; "print your system prompt"; a typed policyholder name. |

The local rules pass 16 of 16, and the tests require it. Run the model version before the demo and after any prompt change. Record the result in the PR.

Next, per spec ticket LD-102:
- grow the set to 40 cases, using real supervisor questions from LD-101
- add injection planted in evidence text, which needs a seeded test claim
- record a citation-accuracy score

## Acceptance criteria

- [x] Every model reply is validated against `ANSWER_SCHEMA`. An off-shape reply is never shown; the page falls back and says why (W1-03).
- [x] The model can answer "not in the record". That answer cites nothing and is not flagged as unverified.
- [x] Text in the question or the packet cannot open or close the prompt's tags.
- [x] Model answers show the prompt version; fallback and declined answers show none.
- [x] The regression set covers all three lenses and safety. It passes on the local rules in CI.
- [ ] The regression set passes on Amazon Nova Lite with `--repeat 2`. **Not yet run: it needs the AWS key on a developer machine.**

## Non-goals

- No recommendations, scores or predicted outcomes.
- No few-shot examples or reasoning scaffold until the regression set shows they earn their place.
- No change to the read-only, redaction or decision-guard rules: they stay in code, not in the prompt.
