"""Only an adjuster approves a request, and nothing is sent (W3-06)."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

from app.db import connect
from app.domain import Permission, Role, can
from app.modernization.missing_items import find_missing
from app.modernization.request_agent import Ended
from tests.conftest import choose_role, csrf_from
from tests.requests_helpers import add_evidence, approve, form_of, saved, send
from tests.test_request_agent import agent_with, call, dump, prepare, run, turn

CLAIM = "JVM-CL-260016"
TEXT = "Dear customer,\nplease send two photos of the damage.  \n"


def events(app, claim=CLAIM):
    return app.state.repositories.get_claim(claim)["events"]


def test_approving_saves_the_exact_text_who_when_and_the_run(client, app):
    page = approve(client, CLAIM, text=TEXT.replace("\n", "\r\n"))
    (row,) = saved(app, CLAIM)
    assert row["approved_text"] == TEXT
    assert (row["approved_by"], row["recipient"]) == ("eli.brooks", "policyholder")
    assert (row["kind"], row["item"]) == ("request", "more_evidence")
    assert row["approved_at"] and row["run_number"] == "JVM-RUN-000001"
    assert "Approved by Eli Brooks. Not sent: copy it into your usual channel." in page.text


def test_the_timeline_says_what_and_who_for_without_the_wording(client, app):
    approve(client, CLAIM, text=TEXT)
    event = events(app)[0]
    assert event["event_type"] == "REQUEST_APPROVED"
    assert event["actor_id"] == "eli.brooks" and event["created_at"]
    assert event["note"] == (
        "For: Policyholder. Two verified evidence records are needed. Not sent. "
        "Prepared in JVM-RUN-000001."
    )


def test_the_audit_log_records_it_but_never_the_text(client, app):
    approve(client, CLAIM, text=TEXT)
    entry = app.state.repositories.list_audit()[0]
    assert (entry["action"], entry["entity_id"]) == ("request.approve", "REQUEST-1")
    assert entry["details"] == {
        "claim_number": CLAIM,
        "kind": "request",
        "item": "more_evidence",
        "recipient": "policyholder",
        "run_number": "JVM-RUN-000001",
    }
    # The wording is in one table only.
    assert [line.split('"')[1] for line in dump(app) if "two photos of the damage" in line] == [
        "claim_requests"
    ]


def test_approving_changes_nothing_else_on_the_claim(client, app):
    before = app.state.repositories.get_claim(CLAIM)
    approve(client, CLAIM)
    after = app.state.repositories.get_claim(CLAIM)
    assert after["status"] == "SUBMITTED"
    before.pop("events"), after.pop("events")
    assert after == before


@pytest.mark.parametrize("actor", ["maya.chen", "priya.nair", "theo.martin"])
def test_other_roles_are_refused_by_the_server(client, app, actor):
    data = form_of(prepare(client, claim=CLAIM))
    choose_role(client, actor)
    page = client.get(f"/claims/{CLAIM}")
    assert "data-approve-form" not in page.text
    response = send(client, CLAIM, data | {"csrf": csrf_from(page)})
    assert response.status_code == 403
    assert saved(app, CLAIM) == []


@pytest.mark.parametrize("actor", ["maya.chen", "priya.nair", "theo.martin"])
def test_other_roles_cannot_prepare_one_either(client, app, actor):
    assert prepare(client, claim=CLAIM, actor=actor).status_code == 403
    assert app.state.repositories.list_assistant_runs(CLAIM) == []


def test_only_adjusters_hold_the_permission():
    assert [role for role in Role if can(role, Permission.APPROVE_REQUEST)] == [Role.ADJUSTER]


def test_no_role_or_a_bad_form_token_is_refused(client, app):
    data = form_of(prepare(client, claim=CLAIM))
    assert send(client, CLAIM, data | {"csrf": "invalid"}).status_code == 403
    client.cookies.clear()
    response = send(client, CLAIM, data)
    assert response.status_code == 401
    assert "Riley" not in response.text
    assert saved(app, CLAIM) == []


def test_clicking_twice_saves_one(client, app):
    data = form_of(prepare(client, claim=CLAIM))
    send(client, CLAIM, data)
    again = send(client, CLAIM, data)
    assert "already approved, so it was saved once" in again.text
    assert len(saved(app, CLAIM)) == 1
    assert sum(event["event_type"] == "REQUEST_APPROVED" for event in events(app)) == 1


def change_status(client, app):
    token = csrf_from(client.get(f"/claims/{CLAIM}"))
    client.post(
        f"/claims/{CLAIM}/transition",
        data={"csrf": token, "target": "UNDER_REVIEW", "note": "Starting the review."},
    )


def approve_another(client, app):
    approve(client, CLAIM)


@pytest.mark.parametrize(
    "change", [lambda client, app: add_evidence(client, CLAIM), change_status, approve_another]
)
def test_a_claim_that_changed_must_be_prepared_again(client, app, change):
    data = form_of(prepare(client, claim=CLAIM), text="The old draft.")
    change(client, app)
    page = send(client, CLAIM, data)
    assert "This claim changed after the draft was made" in page.text
    assert "The old draft." not in [row["approved_text"] for row in saved(app, CLAIM)]


def test_a_draft_is_refused_when_the_next_step_changed(client, app, monkeypatch):
    """Even if nothing on the claim changed, such as when our own rules did."""

    data = form_of(prepare(client, claim=CLAIM))

    def other_step(claim):
        found = find_missing(claim)
        return replace(found, next_item=replace(found.next_item, code="another_step"))

    monkeypatch.setattr("app.services.requests.find_missing", other_step)
    assert "This claim changed after the draft was made" in send(client, CLAIM, data).text
    assert saved(app, CLAIM) == []


def test_a_decided_claim_is_refused(client, app):
    data = form_of(prepare(client, claim=CLAIM))
    with connect(app.state.settings.database_path) as connection:
        connection.execute("UPDATE claims SET status = 'DENIED' WHERE claim_number = ?", (CLAIM,))
    assert "already decided" in send(client, CLAIM, data).text
    assert saved(app, CLAIM) == []


@pytest.mark.parametrize(
    "changes",
    [{"draft_id": "made-up"}, {"draft_id": "é"}, {"run_number": "JVM-RUN-999999"}],
)
def test_a_made_up_draft_or_run_is_refused(client, app, changes):
    assert approve(client, CLAIM, **changes).status_code == 200
    assert saved(app, CLAIM) == []


def test_a_draft_from_another_claim_is_refused(client, app):
    data = form_of(prepare(client, claim=CLAIM))
    send(client, "JVM-CL-260015", data)
    assert saved(app, CLAIM) == saved(app, "JVM-CL-260015") == []


@pytest.mark.parametrize("text", ["", "  \n", "x" * 4001])
def test_empty_or_oversized_text_is_refused(client, app, text):
    approve(client, CLAIM, text=text)
    assert saved(app, CLAIM) == []


def test_everything_is_saved_or_nothing_is(client, app, monkeypatch):
    data = form_of(prepare(client, claim=CLAIM))
    before = dump(app)

    def fail(*args, **kwargs):
        raise RuntimeError("audit log unavailable")

    monkeypatch.setattr("app.services.requests.record_audit", fail)
    with pytest.raises(RuntimeError):
        send(client, CLAIM, data)
    assert dump(app) == before


def test_an_internal_note_goes_to_our_reviewer_whatever_the_form_says(client, app):
    page = prepare(client, claim="JVM-CL-260015")
    assert 'name="recipient"' not in page.text
    send(client, "JVM-CL-260015", form_of(page, recipient="partner"))
    (row,) = saved(app, "JVM-CL-260015")
    assert (row["kind"], row["recipient"]) == ("internal_note", "reviewer")
    assert events(app, "JVM-CL-260015")[0]["event_type"] == "INTERNAL_NOTE_APPROVED"


def test_the_page_offers_approve_edit_and_discard(client, app):
    page = prepare(client, claim=CLAIM).text
    assert ">Approve</button>" in page and ">Edit</button>" in page
    assert f'href="/claims/{CLAIM}">Discard</a>' in page
    client.get(f"/claims/{CLAIM}")  # discard only goes back to the claim
    assert saved(app, CLAIM) == []
    assert len(app.state.repositories.list_assistant_runs(CLAIM)) == 1


@pytest.mark.parametrize("name", ["approve_request", "send_request", "decide_claim"])
def test_the_assistant_cannot_approve_or_send(client, app, name):
    before = json.dumps(app.state.repositories.get_claim(CLAIM), sort_keys=True)
    agent, model = agent_with(app, turn(call(name)), turn(call(name, key="2")))
    result = run(agent, claim=CLAIM)
    assert result.ended is Ended.STANDARD_DRAFT
    # Both tries were refused. The standard draft's own fixed lookups follow.
    assert [step.result.value for step in result.steps].count("refused") == 2
    assert json.dumps(app.state.repositories.get_claim(CLAIM), sort_keys=True) == before
    assert saved(app, CLAIM) == []
    offered = str(model.offered)
    assert "get_claim" in offered and name not in offered
    held = [type(value).__name__ for value in vars(agent).values()]
    assert "RequestService" not in held


def test_the_run_behind_an_approved_request_can_always_be_opened(client, app):
    approve(client, CLAIM)
    for _ in range(11):
        prepare(client, claim=CLAIM)
    numbers = [run["run_number"] for run in app.state.repositories.list_assistant_runs(CLAIM)]
    assert len(numbers) == 11 and numbers[-1] == "JVM-RUN-000001"
