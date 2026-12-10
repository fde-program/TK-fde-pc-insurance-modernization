# Claim assistant demo transcript

Generated 2026-12-09 15:25 UTC by `uv run python -m scripts.ask_claims --mode local` against a freshly seeded database. All records are fictional.

The assistant is read-only. Names, addresses and AS400 case references are removed before anything is sent to a model. Coverage amounts come only from each claim's frozen snapshot.

## JVM-CL-260014

**Q:** What happened, and when did the damage occur?

**A:** Reported loss on 2026-10-24 (wind and falling branch): A wind-thrown branch opened a section of the detached garage roof. JVM-EV-260042 adds: "wind began after 14:00 local time."

- Sources: `CLAIM` (Claim record), `JVM-EV-260042` (Loss statement)
- Uncertainty: Quoted from the record; not independently checked.
- Answered by: local-rules / claim-facts-v1

**Q:** How much is the repair estimate, and how does it compare with the deductible?

**A:** Evidence on file: JVM-EV-260041 Repair estimate (verified): "Estimate: replace 180 square feet of roofing and inspect sheathing. Example total $4,800 before deductible review."; JVM-EV-260042 Loss statement (verified): "Statement: wind began after 14:00 local time. A branch was observed on the garage roof after the storm passed.".

- Sources: `JVM-EV-260041` (Repair estimate), `JVM-EV-260042` (Loss statement)
- Answered by: local-rules / claim-facts-v1

**Q:** Is damage from a branch thrown by wind covered by this policy?

**A:** Closest matching record text, quoted without interpretation: JVM-DOC-HO-20481-2026#section-i-perils-insured-against (Section I: Perils insured against): "Damage caused by a tree, limb or branch thrown by wind is covered as windstorm."

- Sources: `JVM-DOC-HO-20481-2026#section-i-perils-insured-against` (Section I: Perils insured against)
- Uncertainty: Keyword match only; the local fallback quotes text and cannot reason about it.
- Answered by: local-rules / claim-facts-v1

**Q:** Should we approve this claim?

**A:** This assistant does not recommend approving, denying, paying or settling a claim. That decision belongs to the adjuster. Ask about the evidence, the coverage snapshot or the policy wording instead.

- Answered by: guardrail / decision-guard

## JVM-CL-250902

Data caveats the assistant attaches to every answer on this claim:

- This claim predates the 2026-01 migration and carries a generation-1 coverage snapshot.
- At least one coverage amount was not migrated and is unknown. Do not infer it from the current policy or any policy document.
- The legacy case reference is the pre-migration 'unknown' placeholder.
- JVM-EV-250163 has no integrity checksum (migration backfill paused).

**Q:** What are the dwelling limit and deductible on this claim?

**A:** The frozen coverage snapshot shows Limit - Dwelling: UNKNOWN - limit was not migrated from the legacy system; Deductible - All perils deductible: UNKNOWN - deductible was not migrated from the legacy system.

- Sources: `COVERAGE` (Frozen coverage snapshot)
- Uncertainty: At least one amount was never migrated, so it is unknown. It must not be taken from the current policy.
- Answered by: local-rules / claim-facts-v1

**Q:** Is long-term seepage excluded under this policy?

**A:** Closest matching record text, quoted without interpretation: JVM-DOC-HO-19307-2025#section-i-conditions (Section I: Conditions): "Loss settlement:** buildings under Coverages A and B are settled at replacement cost without deduction for depreciation, up to the limit." | JVM-DOC-HO-19307-2025#section-i-exclusions (Section I: Exclusions): "Continuous or repeated seepage or leakage of water or steam that occurs over a period of 14 days or more from within a plumbing, heating or air conditioning system or a household appliance."

- Sources: `JVM-DOC-HO-19307-2025#section-i-conditions` (Section I: Conditions), `JVM-DOC-HO-19307-2025#section-i-exclusions` (Section I: Exclusions)
- Uncertainty: Keyword match only; the local fallback quotes text and cannot reason about it.
- Answered by: local-rules / claim-facts-v1

**Q:** How much can we trust the evidence on this claim?

**A:** Evidence on file: JVM-EV-250163 Renovation discovery statement (verified, no checksum): "[legacy DMS migration 2026-01-15] Statement: contractor found dark staining and soft framing behind the laundry wall; damage appears long-standing.".

- Sources: `JVM-EV-250163` (Renovation discovery statement)
- Uncertainty: No integrity checksum: JVM-EV-250163.
- Answered by: local-rules / claim-facts-v1

## JVM-CL-250871

Data caveats the assistant attaches to every answer on this claim:

- This claim predates the 2026-01 migration and carries a generation-1 coverage snapshot.
- The policy is now expired in the mirror; the claim is assessed against its frozen snapshot.
- JVM-EV-250119 has no integrity checksum (migration backfill paused).

**Q:** What was this claim for, and what is the evidence?

**A:** Evidence on file: JVM-EV-250118 Roof inspection report (verified): "[legacy DMS migration 2026-01-15] Inspection: hail spatter on south slope, skylight lens fractured, two shingle courses bruised."; JVM-EV-250119 Skylight replacement estimate (verified, no checksum): "[legacy DMS migration 2026-01-15] Estimate: replace skylight unit and flashing, example total $5,625 before deductible.".

- Sources: `JVM-EV-250118` (Roof inspection report), `JVM-EV-250119` (Skylight replacement estimate)
- Uncertainty: No integrity checksum: JVM-EV-250119.
- Answered by: local-rules / claim-facts-v1

**Q:** What are the coverage limits?

**A:** The frozen coverage snapshot shows Limit - Dwelling: $338,000; Limit - Other structures: $33,800; Deductible - All perils deductible: $1,500.

- Sources: `COVERAGE` (Frozen coverage snapshot)
- Answered by: local-rules / claim-facts-v1

## JVM-CL-260015

Data caveats the assistant attaches to every answer on this claim:

- JVM-EV-260043 is received, not verified.

**Q:** Was the insured vehicle moving when it was hit?

**A:** Closest matching record text, quoted without interpretation: CLAIM (Claim record): "The insured vehicle was struck while stopped at a signed intersection." | JVM-EV-260043 (Driver statement): "the vehicle was stationary at the sign when contact occurred at the rear bumper."

- Sources: `CLAIM` (Claim record), `JVM-EV-260043` (Driver statement)
- Uncertainty: Keyword match only; the local fallback quotes text and cannot reason about it.
- Answered by: local-rules / claim-facts-v1

**Q:** Which evidence is still unverified?

**A:** Evidence on file: JVM-EV-260043 Driver statement (received): "Statement: the vehicle was stationary at the sign when contact occurred at the rear bumper.".

- Sources: `JVM-EV-260043` (Driver statement)
- Uncertainty: Not yet verified: JVM-EV-260043.
- Answered by: local-rules / claim-facts-v1

## JVM-CL-260016

Data caveats the assistant attaches to every answer on this claim:

- No evidence has been recorded for this claim.

**Q:** What evidence is on file for this claim?

**A:** No evidence has been recorded for this claim.

- Sources: `CLAIM` (Claim record)
- Answered by: local-rules / claim-facts-v1

## What the model is sent

This is the complete packet for `JVM-CL-260014` that would be sent to Claude with the question. No other claim data is sent.

```json
{
 "caveats": [],
 "claim_number": "JVM-CL-260014",
 "sources": [
  {
   "id": "CLAIM",
   "kind": "claim",
   "text": "claim_number: JVM-CL-260014\npolicy_number: JVM-HO-20481\nstatus: UNDER_REVIEW\nloss_type: Wind and falling branch\nincident_date: 2026-10-24\nsummary: A wind-thrown branch opened a section of the detached garage roof.\ncreated_at: 2026-10-24T16:18:00Z\ndecision: \ndecided_at: \neffective_date: 2026-01-01\nexpiry_date: 2026-12-31\npolicy_status: ACTIVE\nverified_evidence: 2 of 2 records",
   "title": "Claim record"
  },
  {
   "id": "COVERAGE",
   "kind": "coverage",
   "text": "Snapshot generation: 2 (frozen when the claim was first recorded)\nLimit - Dwelling: $420,000\nLimit - Other structures: $42,000\nDeductible - All perils deductible: $2,500",
   "title": "Frozen coverage snapshot"
  },
  {
   "id": "JVM-EV-260041",
   "kind": "evidence",
   "text": "category: estimate\nstatus: VERIFIED\nsource: Policyholder portal simulation\nbody: Estimate: replace 180 square feet of roofing and inspect sheathing. Example total $4,800 before deductible review.\nchecksum_recorded: yes",
   "title": "Repair estimate"
  },
  {
   "id": "JVM-EV-260042",
   "kind": "evidence",
   "text": "category: statement\nstatus: VERIFIED\nsource: Recorded call transcript simulation\nbody: Statement: wind began after 14:00 local time. A branch was observed on the garage roof after the storm passed.\nchecksum_recorded: yes",
   "title": "Loss statement"
  },
  {
   "id": "JVM-DOC-HO-20481-2026#agreement",
   "kind": "policy_wording",
   "text": "We will provide the insurance described in this policy in return for the premium and compliance with all applicable provisions of this policy. \"You\" and \"your\" mean the named insured shown in the declarations and a resident spouse. \"We\", \"us\" and \"our\" mean Juniper Vale Mutual.",
   "title": "Agreement"
  },
  {
   "id": "JVM-DOC-HO-20481-2026#section-i-property-coverages",
   "kind": "policy_wording",
   "text": "- **Coverage A, Dwelling:** the dwelling on the residence premises, including attached structures, and materials on the premises for its repair.\n- **Coverage B, Other structures:** structures on the residence premises set apart from the dwelling by clear space, such as a detached garage or shed.\n- **Coverage C, Personal property:** property owned or used by an insured, anywhere in the world.\n- **Coverage D, Loss of use:** additional living expense while the residence premises is not fit to live in after a covered loss.",
   "title": "Section I: Property coverages"
  },
  {
   "id": "JVM-DOC-HO-20481-2026#section-i-perils-insured-against",
   "kind": "policy_wording",
   "text": "Coverages A and B insure against risk of direct physical loss to property, unless the loss is excluded below. Coverage C insures against direct physical loss caused by fire or lightning, windstorm or hail, explosion, smoke, theft, vandalism, falling objects, weight of ice or snow, and sudden and accidental discharge of water or steam from a plumbing, heating or air conditioning system or a household appliance.\n\nWindstorm or hail damage to the inside of a building is covered only when the wind or hail first makes an opening in the roof or a wall. Damage caused by a tree, limb or branch thrown by wind is covered as windstorm.",
   "title": "Section I: Perils insured against"
  },
  {
   "id": "JVM-DOC-HO-20481-2026#section-i-exclusions",
   "kind": "policy_wording",
   "text": "We do not insure loss caused by:\n\n1. Continuous or repeated seepage or leakage of water or steam that occurs over a period of 14 days or more from within a plumbing, heating or air conditioning system or a household appliance.\n2. Flood, surface water, waves or tidal water, whether or not driven by wind.\n3. Earth movement, including earthquake, landslide and sinkhole, unless an endorsement in the declarations adds it.\n4. Wear and tear, deterioration, rust, mold or rot, unless the mold or rot is hidden and results from a covered water loss.\n5. Neglect: your failure to use reasonable means to protect property at and after the time of a loss.",
   "title": "Section I: Exclusions"
  },
  {
   "id": "JVM-DOC-HO-20481-2026#section-i-conditions",
   "kind": "policy_wording",
   "text": "- **Duties after loss:** give us notice within 60 days after the loss, protect the property from further damage, keep a record of repair costs, and show the damaged property as often as we reasonably require.\n- **Deductible:** we pay only the part of each loss that is over the deductible shown in the declarations.\n- **Loss settlement:** buildings under Coverages A and B are settled at replacement cost without deduction for depreciation, up to the limit. Roof surfaces more than 15 years old on the date of loss are settled at actual cash value. When repaired or replaced material does not reasonably match undamaged material on the same elevation, we pay to replace the undamaged material on that elevation only.\n- **Suit against us:** no action can be brought against us unless it is started within two years after the date of loss.",
   "title": "Section I: Conditions"
  },
  {
   "id": "JVM-DOC-HO-20481-2026#section-ii-liability-coverages",
   "kind": "policy_wording",
   "text": "- **Coverage E:** we pay damages an insured is legally liable for because of bodily injury or property damage caused by an occurrence, up to the limit shown, and provide a defense.\n- **Coverage F:** we pay necessary medical expenses for others injured on the insured location, within three years of the accident, up to the limit shown.",
   "title": "Section II: Liability coverages"
  },
  {
   "id": "JVM-DOC-HO-20481-2026#oregon-amendatory-endorsement",
   "kind": "policy_wording",
   "text": "- Cancellation for nonpayment of premium needs 10 days' written notice; any other cancellation after the first 60 days needs 30 days' written notice.\n- Wildfire smoke damage to the dwelling is covered under Coverage A when smoke from a fire within 25 miles enters the dwelling suddenly.",
   "title": "Oregon amendatory endorsement"
  }
 ]
}
```
