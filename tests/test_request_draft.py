"""Draft notes (W3-03, W3-05, part of W3-04): standard wording, and checks on the AI's."""

from __future__ import annotations

from copy import deepcopy

import pytest

from app.modernization.claim_tools import LOOKUPS, ClaimLookups, LookupReply, LookupStatus
from app.modernization.missing_items import claim_origin, find_missing
from app.modernization.request_agent import REASONS, Ended, NextStepNote, RunResult
from app.modernization.request_draft import Kind, problem_with, standard_draft, with_draft
from tests.test_missing_items import send_surge, with_evidence
from tests.test_request_agent import agent_with, call, dump, note, prepare, turn

DESK = "JVM-CL-260016"  # needs two records from the customer
INTERNAL = "JVM-CL-260015"  # our reviewer checks JVM-EV-260043
PARTNER = "JVM-CL-260017"
GOOD = (
    "Dear [policyholder], we are working on your claim for the kitchen water damage on "
    "October 28, 2026. Please send us two documents or photos that show the damage. Thank you."
)
GOOD_INTERNAL = (
    "Please check JVM-EV-260043. We already hold it, so the customer shouldn't be asked again."
)


@pytest.fixture
def seeded(client, app):
    send_surge(client)
    return app


def claim_of(app, number):
    return app.state.repositories.get_claim(number)


def read_all(app, number, query="duties after a loss"):
    lookups = ClaimLookups.for_person(
        app.state.repositories,
        claim_number=number,
        actor_id="eli.brooks",
        policy_search=app.state.policy_search,
    )
    read = {}
    for name in LOOKUPS:
        read.update(lookups.run(name, query).texts())
    return read


def check(app, number, text, sources=("CLAIM",), claim=None):
    claim = claim or claim_of(app, number)
    return problem_with(
        NextStepNote(note=text, sources=list(sources)),
        claim=claim,
        missing=find_missing(claim),
        origin=claim_origin(claim),
        read=read_all(app, number),
    )


# Standard drafts


def test_a_customer_request_asks_only_for_what_is_missing(seeded):
    claim = claim_of(seeded, DESK)
    draft = standard_draft(claim, find_missing(claim))
    assert draft.kind is Kind.REQUEST and draft.addressed_to == "Policyholder"
    assert draft.text.startswith(f"Dear {claim['holder_name']},")
    assert "water discharge on October 28, 2026" in draft.text
    assert "we need two documents or photos" in draft.text


def test_an_internal_note_names_the_evidence_and_never_the_customer(seeded):
    claim = claim_of(seeded, INTERNAL)
    draft = standard_draft(claim, find_missing(claim))
    assert draft.kind is Kind.INTERNAL and draft.addressed_to == "Our evidence reviewer"
    assert "Please check JVM-EV-260043" in draft.text
    assert "still need one more evidence record" in draft.text
    assert claim["holder_name"] not in draft.text and "Dear" not in draft.text


def test_the_standard_request_never_asks_for_a_kind_we_already_hold(seeded):
    claim = with_evidence(claim_of(seeded, DESK), "VERIFIED")
    claim["evidence"][0] |= {"category": "estimate", "title": "Kitchen repair estimate"}
    text = standard_draft(claim, find_missing(claim)).text
    assert "one more document or photo" in text
    assert "estimate" not in text and "photos of the damage" in text


def test_standard_drafts_pass_the_same_checks_as_the_ais(seeded):
    checked = 0
    for row in seeded.state.repositories.list_claims():
        claim = claim_of(seeded, row["claim_number"])
        missing = find_missing(claim)
        if missing.next_item is None:
            continue
        text = standard_draft(claim, missing).text.replace(claim["holder_name"], "[policyholder]")
        sources = missing.next_item.sources
        assert check(seeded, claim["claim_number"], text, sources) == "", claim["claim_number"]
        assert "AS400" not in text
        checked += 1
    assert checked == 5


def test_an_old_reference_in_the_loss_type_never_reaches_a_draft(seeded):
    claim = claim_of(seeded, DESK)
    claim["loss_type"] = "Water, see AS400-123456"
    assert "AS400" not in standard_draft(claim, find_missing(claim)).text


@pytest.mark.parametrize("number", ["JVM-CL-260014", "JVM-CL-250871", "JVM-CL-250902"])
def test_no_draft_when_nothing_is_missing_or_the_claim_is_decided(seeded, number):
    claim = claim_of(seeded, number)
    with pytest.raises(ValueError):
        standard_draft(claim, find_missing(claim))
    written = RunResult(Ended.NOTE_WRITTEN, note=NextStepNote(note=GOOD, sources=["CLAIM"]))
    result = with_draft(written, claim)
    assert (result.ended, result.draft, result.note) == (Ended.NOTHING_TO_PREPARE, None, None)


# Checks on the AI's words


def test_good_notes_pass(seeded):
    assert check(seeded, DESK, GOOD) == ""
    assert check(seeded, INTERNAL, GOOD_INTERNAL, ["JVM-EV-260043"]) == ""
    partner = "Dear [policyholder], a claim was reported for wind damage on 10/29/2026. "
    assert check(seeded, PARTNER, partner + "Please send two photos or estimates.") == ""


@pytest.mark.parametrize(
    ("extra", "reason"),
    [
        # Cover, payment or a decision
        ("The damage is covered.", "draft_decision_hint"),
        ("This will help us approve your claim.", "draft_decision_hint"),
        ("Without them we may deny it.", "draft_decision_hint"),
        ("Then we can pay you.", "draft_decision_hint"),
        ("You will be reimbursed.", "draft_decision_hint"),
        ("You have a strong claim.", "draft_decision_hint"),
        ("Your claim may be rejected.", "draft_decision_hint"),
        ("We'll take care of the repairs.", "draft_decision_hint"),
        ("Your deductible applies.", "draft_decision_hint"),
        # Amounts
        ("The repair costs $4,800.", "draft_amount"),
        ("The repair costs 4,800.", "draft_amount"),
        ("It costs five thousand dollars.", "draft_amount"),
        ("That is 20% of it.", "draft_amount"),
        # Dates and deadlines
        ("We visited on November 3, 2026.", "draft_date"),
        ("We visited on 3 November.", "draft_date"),
        ("We visited on 11/03/2026.", "draft_date"),
        ("Please reply within 14 days.", "draft_date"),
        ("Please reply within two weeks.", "draft_date"),
        ("Please reply by Friday.", "draft_date"),
        ("Please reply by the deadline.", "draft_date"),
        # Policy conditions with no policy wording behind them
        ("Your policy requires this.", "draft_policy_term"),
        ("This is needed under your policy.", "draft_policy_term"),
        # Records, systems and contact details
        ("See JVM-EV-260099.", "draft_unread_record"),
        ("See JVM-CL-260014.", "draft_unread_record"),
        ("See AS400-123456.", "draft_system_name"),
        ("It came from the FNOL Partner Bridge.", "draft_system_name"),
        ("Send them to claims@example.test.", "draft_contact_details"),
        ("Upload them at https://example.test.", "draft_contact_details"),
        ("Call 555-201-7788.", "draft_contact_details"),
        ("Upload them through your portal account.", "draft_contact_details"),
        ("Please send them by replying to this message.", "draft_contact_details"),
        ("Send them to [property address].", "draft_blank"),
        # The wrong reader, or something else than the next item
        ("Ask the customer for them.", "draft_wrong_reader"),
        ("Our evidence reviewer will look.", "draft_wrong_reader"),
        ("Two verified records are needed.", "draft_wrong_reader"),
        ("Then it can go to decision review.", "draft_wrong_reader"),
        ("Please also send your bank details.", "draft_other_item"),
        ("Please send three documents.", "draft_other_item"),
    ],
)
def test_a_request_that_breaks_a_rule_is_refused(seeded, extra, reason):
    assert check(seeded, DESK, f"{GOOD} {extra}") == reason
    assert reason in REASONS


@pytest.mark.parametrize(
    ("text", "sources", "reason"),
    [
        (GOOD, [], "draft_unread_record"),
        (GOOD, ["CLAIM", "JVM-EV-999999"], "draft_unread_record"),
        (GOOD, ["COVERAGE"], "draft_date"),  # the date is in CLAIM, which it didn't cite
        ("Dear [policyholder], thank you.", ["CLAIM"], "draft_other_item"),
        ("Dear [policyholder], please send photos.", ["CLAIM"], "draft_no_count"),
        (GOOD, ["CLAIM", "get_missing_items"], ""),
        (GOOD, ["get_missing_items"], "draft_unread_record"),
        ("Dear [policyholder], please send photos. " * 50, ["CLAIM"], "draft_shape"),
        ("   ", ["CLAIM"], "draft_shape"),
        ("Please send photos of the damage.", ["CLAIM"], "draft_wrong_reader"),
    ],
)
def test_a_note_with_bad_sources_or_shape_is_refused(seeded, text, sources, reason):
    assert check(seeded, DESK, text, sources) == reason


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("Dear [policyholder], please check JVM-EV-260043.", "draft_wrong_reader"),
        ("Thank you for sending JVM-EV-260043.", "draft_wrong_reader"),
        ("We have JVM-EV-260043 for your claim.", "draft_wrong_reader"),
        ("Please check the statement.", "draft_other_item"),
        ("JVM-EV-260043 shows the loss is covered.", "draft_decision_hint"),
    ],
)
def test_an_internal_note_is_never_worded_for_the_customer(seeded, text, reason):
    assert check(seeded, INTERNAL, text, ["JVM-EV-260043"]) == reason


@pytest.mark.parametrize(
    "words",
    [
        "You told us about the wind.",
        "You reported wind damage.",
        "As you mentioned, the wind was strong.",
        "Thank you for reporting this.",
        "Thanks for letting us know.",
        "In your call, the wind was strong.",
        "Thank you for your claim.",
        "Thank you for your recent windstorm claim.",
        "Thank you for submitting your windstorm claim.",
    ],
)
def test_a_partner_claim_never_says_you_told_us(seeded, words):
    text = f"Dear [policyholder], please send two photos. {words}"
    assert check(seeded, PARTNER, text) == "draft_you_told_us"
    assert check(seeded, DESK, text) == ""


def test_the_partners_name_is_never_in_a_draft(seeded):
    text = "Dear ROADSIDE-BRIDGE, please send photos."
    assert check(seeded, PARTNER, text) == "draft_system_name"
    claim = claim_of(seeded, PARTNER)
    claim["partner_submission"]["reported_by"] = "Harbor Towing"
    text = "Dear Harbor Towing, please send photos."
    assert check(seeded, PARTNER, text, claim=claim) == "draft_system_name"


def test_asking_for_something_we_hold_is_refused(seeded):
    claim = with_evidence(claim_of(seeded, DESK), "VERIFIED")
    claim["evidence"][0] |= {"category": "estimate", "title": "Kitchen repair estimate"}

    def result(text):
        return check(seeded, DESK, f"Dear [policyholder], {text}", claim=claim)

    assert result("please send a repair estimate.") == "draft_already_held"
    assert result("please send the kitchen repair estimate.") == "draft_already_held"
    assert result("we have the repair estimate. Please send one photo of the damage.") == ""
    assert (
        result("please send one more document, such as a second estimate.") == "draft_already_held"
    )
    assert result("please send one more photo.") == ""
    assert result("don't send the repair estimate again. Please send one photo.") == ""


def test_an_amount_in_a_cited_record_is_allowed(seeded):
    claim = claim_of(seeded, DESK)
    read = {"CLAIM": "incident_date: 2026-10-28 summary: the shop said $4,800 within 14 days"}
    ask = "Dear [policyholder], please send two documents, like the $4,800 bill, within 14 days."

    def result(sources):
        return problem_with(
            NextStepNote(note=ask, sources=sources),
            claim=claim,
            missing=find_missing(claim),
            origin=claim_origin(claim),
            read=read | {"COVERAGE": "Dwelling: $420,000"},
        )

    assert result(["CLAIM"]) == ""
    assert result(["COVERAGE"]) == "draft_amount"


def test_a_policy_condition_needs_the_policy_wording(seeded):
    passages = [key for key in read_all(seeded, DESK) if "-DOC-" in key]
    text = f"{GOOD} Your policy asks for records of the loss."
    assert passages
    assert check(seeded, DESK, text, ["CLAIM", passages[0]]) == ""


# From run to page


def test_an_approved_ai_note_gets_the_name_filled_in_on_our_side(client, app):
    app.state.request_agent, model = agent_with(
        app, turn(call("get_missing_items"), call("get_claim")), note(GOOD, ["CLAIM"])
    )
    page = prepare(client, claim=DESK).text
    holder = claim_of(app, DESK)["holder_name"]
    assert 'data-draft="request" data-by-ai="yes"' in page
    assert f"Dear {holder}, we are working on your claim" in page
    assert "Draft, not sent" in page and "[policyholder]" not in page
    assert holder not in " ".join(str(m.content) for m in model.seen[-1])


def test_dates_in_a_customer_request_are_spelled_out(client, app):
    text = GOOD.replace("October 28, 2026", "2026-10-28")
    app.state.request_agent, _ = agent_with(
        app, turn(call("get_missing_items"), call("get_claim")), note(text, ["CLAIM"])
    )
    page = prepare(client, claim=DESK).text
    assert "kitchen water damage on October 28, 2026." in page


def test_an_internal_note_never_gets_the_name(client, app):
    text = f"{GOOD_INTERNAL} It came from [policyholder]."
    app.state.request_agent, _ = agent_with(
        app, turn(call("get_missing_items"), call("list_evidence")), note(text)
    )
    page = prepare(client, claim=INTERNAL).text
    assert 'data-draft="internal_note" data-by-ai="yes"' in page
    assert "It came from the policyholder." in page


def test_a_refused_ai_note_is_never_shown_and_the_reason_is(client, app):
    bad = f"{GOOD} The damage is covered."
    app.state.request_agent, _ = agent_with(
        app, turn(call("get_missing_items"), call("get_claim")), note(bad, ["CLAIM"])
    )
    page = prepare(client, claim=DESK).text
    assert "The damage is covered." not in page
    assert "The AI's draft broke a rule, so it isn't shown." in page
    assert "it mentioned cover, payment or a decision" in page
    assert 'data-draft="request" data-by-ai="no"' in page
    (saved,) = app.state.repositories.list_assistant_runs(DESK)
    assert (saved["ended"], saved["engine"], saved["reason"]) == (
        "standard_draft",
        "standard",
        "draft_decision_hint",
    )


def test_without_the_ai_the_page_offers_the_standard_draft(client):
    page = prepare(client, claim=DESK).text
    assert "The AI model was not used." in page
    assert 'data-draft="request" data-by-ai="no"' in page


def test_going_off_track_gives_the_standard_draft_and_the_reason(client, app):
    app.state.request_agent, _ = agent_with(
        app, turn(call("approve_claim")), turn(call("approve_claim", key="2"))
    )
    page = prepare(client, claim=DESK).text
    assert "The AI model was not used." in page
    assert "asking for something it isn't allowed to look at" in page.replace("&#39;", "'")
    assert 'data-by-ai="no"' in page


@pytest.mark.parametrize("broken", ["get_claim", "list_evidence", "get_missing_items"])
def test_a_failed_lookup_never_shows_a_draft(client, app, monkeypatch, broken):
    real = ClaimLookups.run

    def fail(self, name, query=""):
        return LookupReply(LookupStatus.FAILED) if name == broken else real(self, name, query)

    monkeypatch.setattr(ClaimLookups, "run", fail)
    page = prepare(client, claim=DESK).text
    assert "so nothing was drafted" in page and "data-draft=" not in page


def test_a_claim_decided_while_the_assistant_was_reading_gets_no_draft(client, app):
    claim = deepcopy(claim_of(app, DESK))
    claim["status"] = "DENIED"
    result = with_draft(RunResult(Ended.STANDARD_DRAFT, reason="busy"), claim)
    assert (result.ended, result.draft) == (Ended.NOTHING_TO_PREPARE, None)


def test_a_draft_is_never_saved(client, app):
    before = [line for line in dump(app) if "assistant_run" not in line]
    page = prepare(client, claim=DESK).text
    assert "Please put the claim number" in page
    after = [line for line in dump(app) if "assistant_run" not in line]
    assert after == before
    assert not any("Please put the claim number" in line for line in dump(app))


def test_a_customer_is_never_told_we_hold_rejected_evidence(seeded):
    claim = claim_of(seeded, DESK)
    claim["evidence"] = [
        {
            "evidence_number": "JVM-EV-1",
            "status": "REJECTED",
            "category": "estimate",
            "title": "Bid",
        }
    ]

    def result(extra):
        return problem_with(
            NextStepNote(note=f"{GOOD} {extra}", sources=["CLAIM"]),
            claim=claim,
            missing=find_missing(claim),
            origin=claim_origin(claim),
            read={"CLAIM": f"incident_date: {claim['incident_date']}"},
        )

    assert result("") == ""
    assert result("Your estimate is on file.") == "draft_rejected_evidence"
    assert result("We already have your estimate.") == "draft_rejected_evidence"


def test_an_internal_note_never_mentions_bank_details(seeded):
    text = f"{GOOD_INTERNAL} The letter asks for bank details."
    assert check(seeded, INTERNAL, text, ["JVM-EV-260043"]) == "draft_other_item"
