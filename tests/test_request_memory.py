"""What was already asked for on a claim, and reminders (W3-07)."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app.db import connect
from app.main import create_app
from app.modernization.missing_items import claim_origin, find_missing
from app.modernization.request_agent import NextStepNote
from app.modernization.request_draft import problem_with, standard_draft
from tests.requests_helpers import add_evidence, approve, saved
from tests.test_missing_items import send_surge
from tests.test_request_agent import (
    CLAIM as INTERNAL,
)
from tests.test_request_agent import (
    agent_with,
    call,
    lookups_for,
    note,
    prepare,
    turn,
)

CLAIM = "JVM-CL-260016"
PARTNER = "JVM-CL-260017"
UNUSUAL_WORDS = "Please send the blue-lantern photo."
ASK = "Dear [policyholder], please send two photos of the damage."


def backdate(app, day="2026-12-20"):
    with connect(app.state.settings.database_path) as connection:
        connection.execute("UPDATE claim_requests SET approved_at = ?", (f"{day}T09:00:00Z",))


def test_a_repeat_is_a_reminder_with_the_first_date(client, app):
    approve(client, CLAIM)
    backdate(app)
    approve(client, CLAIM)  # a second request doesn't move the first date
    page = prepare(client, claim=CLAIM).text
    assert "data-reminder" in page
    assert "It was first asked for on Dec 20, 2026." in page
    assert "This is a reminder. We first asked for this on December 20, 2026." in page


def test_the_first_request_is_not_a_reminder(client):
    page = prepare(client, claim=CLAIM).text
    assert "reminder" not in page and "data-asked-for" not in page


def test_memory_never_crosses_to_another_claim(client, app):
    approve(client, CLAIM, text=UNUSUAL_WORDS)
    send_surge(client)
    for row in app.state.repositories.list_claims():
        other = row["claim_number"]
        if other == CLAIM:
            continue
        assert "blue-lantern" not in client.get(f"/claims/{other}").text
        for name in ("get_earlier_requests", "get_missing_items"):
            reply = lookups_for(app, claim=other).run(name)
            assert "REQUEST-" not in reply.to_json() and "blue-lantern" not in reply.to_json()
    # The same policyholder has another claim here, and it is still a first request.
    assert "data-reminder" not in prepare(client, claim="JVM-CL-260019").text


def test_discarded_drafts_and_the_ais_notes_are_not_remembered(client, app):
    app.state.request_agent, _ = agent_with(
        app, turn(call("get_missing_items"), call("get_claim")), note(ASK, ["CLAIM"])
    )
    assert "two photos of the damage" in prepare(client, claim=CLAIM).text
    assert saved(app, CLAIM) == []
    reply = lookups_for(app, claim=CLAIM).run("get_earlier_requests")
    assert reply.status.value == "nothing_found"
    assert "data-asked-for" not in client.get(f"/claims/{CLAIM}").text


def test_asked_for_is_never_shown_as_received(client, app):
    approve(client, CLAIM)
    page = client.get(f"/claims/{CLAIM}").text
    assert "Nothing has arrived since." in page
    assert 'data-next-item="more_evidence"' in page
    assert "Two verified evidence records are needed." in page
    backdate(app)
    add_evidence(client, CLAIM)
    page = client.get(f"/claims/{CLAIM}").text
    assert "Evidence added since:" in page and "(received)" in page
    assert "Check whether it is what we asked for." in page


def test_whats_missing_always_comes_from_the_current_record(client, app):
    approve(client, CLAIM)
    with_memory = find_missing(app.state.repositories.get_claim(CLAIM))
    with connect(app.state.settings.database_path) as connection:
        connection.execute("DELETE FROM claim_requests")
    assert find_missing(app.state.repositories.get_claim(CLAIM)) == with_memory
    approve(client, CLAIM)
    add_evidence(client, CLAIM)  # now our reviewer is next, whatever was asked before
    page = prepare(client, claim=CLAIM).text
    assert 'data-draft="internal_note"' in page and "data-reminder" not in page


def test_memory_survives_a_restart(client, app):
    approve(client, CLAIM, text=UNUSUAL_WORDS)
    again = create_app(app.state.settings)
    with TestClient(again) as fresh:
        page = prepare(fresh, claim=CLAIM).text
    assert "blue-lantern" in page and "data-reminder" in page


def test_asking_the_partner_is_not_a_reminder_to_the_policyholder(client, app):
    send_surge(client)
    approve(client, PARTNER, recipient="partner")
    backdate(app)
    page = prepare(client, claim=PARTNER).text
    policyholder, partner = page.split('data-text-for="partner"')
    assert "This is a reminder" not in policyholder.split("data-approve-form")[1]
    assert "We first asked for this on December 20, 2026." in partner


def test_a_check_of_newer_evidence_is_not_a_reminder(client, app):
    approve(client, INTERNAL)
    page = prepare(client, claim=INTERNAL).text
    assert "Reminder: we first asked for this check on" in page
    backdate(app, "2020-01-01")  # older than the evidence, so it was about something else
    assert "data-reminder" not in prepare(client, claim=INTERNAL).text


def test_the_wording_of_an_earlier_request_never_reaches_the_ai(client, app):
    """An adjuster can type anyone's name into a request, and no redactor knows them all."""

    record = app.state.repositories.get_claim(CLAIM)
    secrets = [
        record["holder_name"],
        record["property_address"].split(",")[0],
        "riley@example.test",
        "555-201-7788",
        "AS400-123456",
        "Jordan Alvarez",  # not on this claim, so the redactor can't know the name
        "zebra",
    ]
    approve(client, CLAIM, text=f"Dear {', '.join(secrets)}: please send photos.")
    agent, model = agent_with(
        app, turn(call("get_missing_items"), call("get_earlier_requests")), note()
    )
    agent.run(CLAIM, actor_id="eli.brooks", needs_note=True, run_id="t")
    sent = " ".join(str(message.content) for message in model.seen[-1])
    assert "REQUEST-1" in sent and "approved_on" in sent
    assert "More documents or photos" in sent and "more_evidence" not in sent
    for secret in secrets:
        assert secret not in sent


# The AI's reminders


def check(app, text, sources):
    claim = app.state.repositories.get_claim(CLAIM)
    read = {}
    for name in ("get_claim", "get_earlier_requests"):
        read.update(lookups_for(app, claim=CLAIM).run(name).texts())
    return problem_with(
        NextStepNote(note=text, sources=sources),
        claim=claim,
        missing=find_missing(claim),
        origin=claim_origin(claim),
        read=read,
        requests=saved(app, CLAIM),
    )


@pytest.mark.parametrize(
    ("extra", "sources", "reason"),
    [
        ("We first asked for this on December 20, 2026.", ["CLAIM", "REQUEST-1"], ""),
        ("", ["CLAIM", "REQUEST-1"], "draft_not_a_reminder"),
        ("This is a reminder.", ["CLAIM", "REQUEST-1"], "draft_not_a_reminder"),
        ("We first asked for this on December 20, 2026.", ["CLAIM"], "draft_date"),
        ("We first asked for this on December 19, 2026.", ["REQUEST-1"], "draft_date"),
    ],
)
def test_a_repeat_from_the_ai_must_say_when_we_first_asked(client, app, extra, sources, reason):
    approve(client, CLAIM)
    backdate(app)
    assert check(app, f"{ASK} {extra}", sources) == reason


@pytest.mark.parametrize(
    "extra",
    [
        "This is a reminder.",
        "We already asked you for this.",
        "See our earlier letter.",
        "Nothing has been requested from you on this claim before.",
    ],
)
def test_the_ai_cant_say_we_asked_when_we_didnt(client, app, extra):
    assert check(app, ASK, ["CLAIM"]) == ""
    assert check(app, f"{ASK} {extra}", ["CLAIM"]) == "draft_false_reminder"


def test_the_ai_is_told_the_first_date_by_the_app(client, app):
    def next_item():
        reply = lookups_for(app, claim=CLAIM).run("get_missing_items")
        return json.loads(reply.to_json())["content"]["next"]

    assert "first_asked_on" not in next_item()
    approve(client, CLAIM)
    backdate(app)
    assert next_item()["first_asked_on"] == "2026-12-20"
    assert next_item()["first_asked_in"] == "REQUEST-1"


@pytest.mark.parametrize("number", [CLAIM, INTERNAL])
def test_standard_reminders_pass_the_same_checks(client, app, number):
    approve(client, number)
    backdate(app, "2026-12-20")
    claim = app.state.repositories.get_claim(number)
    missing, requests = find_missing(claim), saved(app, number)
    draft = standard_draft(claim, missing, requests)
    read = {}
    for name in ("get_claim", "list_evidence", "get_earlier_requests"):
        read.update(lookups_for(app, claim=number).run(name).texts())
    text = draft.text.replace(claim["holder_name"], "[policyholder]")
    result = problem_with(
        NextStepNote(note=text, sources=list(draft.sources)),
        claim=claim,
        missing=missing,
        origin=claim_origin(claim),
        read=read,
        requests=requests,
    )
    assert result == ""
    assert "December 20, 2026" in text
