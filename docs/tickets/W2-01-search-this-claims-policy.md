# W2-01 · Search this claim's policy

**Status:** Approved by Tomás Reyes, 12/15 · **For:** the desk (adjusters) · **Size:** M

## Who it helps

Adjusters on a call who need the policy wording for the claim in front of them.

## On a busy morning

They type a few words on the claim page and see the passage of this claim's policy that deals with it. They don't open the whole policy and scroll.

## What the user sees

A **Search this claim's policy** box on each claim page. Each result shows, in this order:

1. **The form number first**, then the form or endorsement name and the section, for example:
   - Main form: "JV-HO 3 (01/24) Homeowners Special Form · Section I: Perils insured against"
   - Endorsement: "JV-HO 208 (01/24) Water Backup and Sump Discharge · Endorsement"
   - State endorsement: "JV-HO OR AM (01/24) Oregon Amendatory Endorsement"
2. The document and the version in force on the loss date, e.g. "`JVM-DOC-HO-20481-2026`, in force from 01/01/2026".
3. The passage, quoted exactly as the document says it, with the words that matched the search highlighted.
4. Where an endorsement changes the main form, a note quoting the endorsement's own words, e.g. "in place of the all-perils deductible". Nothing is added or summarised.

Under the results: **the full list of this policy's forms and sections**, form number first, so the adjuster can go straight to another page instead of searching again.

## Acceptance criteria

- [ ] The search box appears on each claim page, for every role that can view the claim.
- [ ] The policy wording is split into passages: one per section of the main form, one per attached endorsement, and one for the state amendatory endorsement. Endorsements are searchable, not only the main form.
- [ ] Every label starts with the form number.
- [ ] Labels are read from the document itself (its forms list and section headings) when the documents are loaded. The search never writes or changes a label.
- [ ] A check runs on every passage in all 215 documents: the label's form number is in that document's own forms list, and the label matches the heading the passage sits under.
- [ ] Passages are shown word for word as in the document. Highlighting is the only change.
- [ ] The "changes the main form" note only quotes the endorsement's own words.
- [ ] The list of forms under the results comes from the claim's own policy, in the version in force on the loss date. It never shows another policy's forms (W2-03).
- [ ] Results are limited to this claim's policy and the version in force on the loss date (W2-03, W2-04).
- [ ] Keyword search works with no model key at all.
- [ ] Searching never changes the claim, its evidence, its history or the audit log.

Confirmed with Gareth Holloway (Policy Library) on 12/15: endorsements are findable; form number first; labels read from the document; exact quotes; the note quotes the endorsement only; the list of forms under the results.

## How to check

Open `JVM-CL-260014`, search "tree branch garage", and check that:

- the results come from `JVM-DOC-HO-20481-2026`
- they include Coverage B (other structures), labelled "JV-HO 3 (01/24) Homeowners Special Form · Section I: Property coverages"
- the list of forms below matches that document's declarations

Tests (planned): `tests/test_policy_search.py`.
