"""The adjuster chooses who a request is for, and a partner gets no customer details (W3-04)."""

from __future__ import annotations

import re

import pytest

from app.modernization.missing_items import find_missing
from app.modernization.request_draft import partner_note
from tests.requests_helpers import approve, saved
from tests.test_missing_items import send_surge
from tests.test_request_agent import prepare

OTHER_VERSION = "JVM-CL-260017"
PARTNER_CLAIMS = [OTHER_VERSION, "JVM-CL-260018", "JVM-CL-260019"]


@pytest.fixture(autouse=True)
def overnight(client):
    send_surge(client)


def test_neither_choice_is_picked_in_advance(client):
    page = prepare(client, claim=OTHER_VERSION).text
    assert "Who is this request for?" in page
    assert 'value="policyholder" required> Policyholder (suggested)' in page
    assert 'value="partner" required> The partner who reported it' in page
    assert "checked" not in page
    assert "No contact details on file." in page


@pytest.mark.parametrize("claim", [OTHER_VERSION, "JVM-CL-260016"])
@pytest.mark.parametrize("choice", ["", "reviewer", "fnol.bridge"])
def test_approving_without_a_real_choice_is_refused(client, app, claim, choice):
    page = approve(client, claim, recipient=choice)
    assert "Choose who the request is for, then approve it." in page.text
    assert saved(app, claim) == []


def test_a_claim_from_our_own_desk_has_no_partner_to_choose(client, app):
    assert 'value="partner"' not in prepare(client, claim="JVM-CL-260016").text
    approve(client, "JVM-CL-260016", recipient="partner")
    assert saved(app, "JVM-CL-260016") == []


@pytest.mark.parametrize("claim", PARTNER_CLAIMS)
def test_the_partner_note_holds_no_policyholder_details(client, app, claim):
    record = app.state.repositories.get_claim(claim)
    approve(client, claim, recipient="partner", text=f"About {record['holder_name']}, covered.")
    (row,) = saved(app, claim)
    text = row["approved_text"]
    assert row["recipient"] == "partner"
    assert claim in text and "two documents or photos" in text
    private = [
        record["policy_number"],
        record["loss_type"],
        record["location"],
        record["summary"],
        record["incident_date"],
        record["partner_submission"]["reported_by"],
        *record["holder_name"].split(),
        *record["property_address"].split(", "),
    ]
    for word in ("cover", "limit", "deductible", "policy", "$", "as400", "customer"):
        assert word not in text.lower()
    for value in private:
        # Whole words, so a state code like "OR" doesn't match an ordinary word.
        assert not re.search(rf"(?<!\w){re.escape(value)}\b", text), value


def test_only_a_partner_with_a_second_version_is_asked_about_it(app):
    def text(number):
        claim = app.state.repositories.get_claim(number)
        return partner_note(claim, find_missing(claim))

    assert "tell us which version is right" in text(OTHER_VERSION)
    assert "version" not in text("JVM-CL-260018")


def test_the_choice_is_saved_and_on_the_timeline(client, app):
    approve(client, OTHER_VERSION, recipient="partner")
    note = app.state.repositories.get_claim(OTHER_VERSION)["events"][0]["note"]
    assert note.startswith("For: The partner who reported it.")
    approve(client, "JVM-CL-260018", recipient="policyholder")
    assert saved(app, "JVM-CL-260018")[0]["recipient"] == "policyholder"
