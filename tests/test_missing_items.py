"""What's missing (W3-01, W3-05) and who reported it (W3-04): rules and page."""

from __future__ import annotations

import json
from copy import deepcopy
from html import unescape

import pytest

from app.config import FIXTURES_DIR
from app.db import connect
from app.domain import ClaimStatus
from app.modernization.claim_context import build_claim_packet
from app.modernization.missing_items import State, Who, claim_origin, find_missing
from tests.conftest import choose_role

BRIDGE = {"X-Bridge-Key": "local-dev-bridge-key"}


def claim_of(app, number):
    return app.state.repositories.get_claim(number)


def with_evidence(claim, *statuses):
    claim = deepcopy(claim)
    claim["evidence"] = [
        {"evidence_number": f"JVM-EV-9900{i:02}", "status": status}
        for i, status in enumerate(statuses, 1)
    ]
    return claim


def send_surge(client):
    lines = (FIXTURES_DIR / "fnol_v1" / "surge_wind_event.jsonl").read_text().splitlines()
    return [
        client.post("/api/v1/fnol", json=json.loads(line), headers=BRIDGE).json() for line in lines
    ]


@pytest.fixture
def seeded(client, app):
    """The app after start-up, with the recorded overnight partner traffic applied."""
    send_surge(client)
    return app


def all_claims(app):
    return [claim_of(app, row["claim_number"]) for row in app.state.repositories.list_claims()]


def test_nothing_is_missing_with_two_verified_records(seeded):
    found = find_missing(claim_of(seeded, "JVM-CL-260014"))
    assert found.state is State.NOTHING_MISSING
    assert found.next_item is None and found.later == ()
    assert found.headline == "Nothing is missing for decision review."


def test_evidence_we_hold_is_for_our_reviewer_before_the_customer(seeded):
    found = find_missing(claim_of(seeded, "JVM-CL-260015"))
    assert found.next_item.code == "verify_evidence"
    assert found.next_item.who is Who.REVIEWER
    assert found.next_item.sources == ("JVM-EV-260043",)
    assert [item.code for item in found.later] == ["more_evidence"]
    assert found.later[0].title == "One more verified evidence record is needed."


def test_a_claim_with_no_evidence_needs_two_records_from_the_customer(seeded):
    found = find_missing(claim_of(seeded, "JVM-CL-260016"))
    assert found.next_item.code == "more_evidence"
    assert found.next_item.who is Who.CUSTOMER
    assert found.next_item.title == "Two verified evidence records are needed."


@pytest.mark.parametrize(
    ("statuses", "next_code", "later"),
    [
        (("VERIFIED",), "more_evidence", []),
        (("RECEIVED", "RECEIVED"), "verify_evidence", []),
        (("VERIFIED", "RECEIVED"), "verify_evidence", []),
        (("VERIFIED", "VERIFIED", "RECEIVED"), "verify_evidence", []),
        (("REJECTED", "REJECTED"), "more_evidence", []),
        (("VERIFIED", "REJECTED"), "more_evidence", []),
    ],
)
def test_the_order_of_the_rules(seeded, statuses, next_code, later):
    found = find_missing(with_evidence(claim_of(seeded, "JVM-CL-260016"), *statuses))
    assert found.next_item.code == next_code
    assert [item.code for item in found.later] == later


def test_rejected_evidence_is_listed_but_never_counted(seeded):
    found = find_missing(with_evidence(claim_of(seeded, "JVM-CL-260016"), "REJECTED", "VERIFIED"))
    assert found.rejected == ("JVM-EV-990001",)
    assert found.next_item.title == "One more verified evidence record is needed."
    assert "JVM-EV-990001" in found.next_item.sources


@pytest.mark.parametrize("status", [ClaimStatus.APPROVED, ClaimStatus.DENIED])
@pytest.mark.parametrize("evidence", [(), ("RECEIVED",), ("VERIFIED",)])
def test_nothing_is_asked_for_on_a_decided_claim(seeded, status, evidence):
    claim = with_evidence(claim_of(seeded, "JVM-CL-260016"), *evidence)
    claim["status"] = status.value
    found = find_missing(claim)
    assert found.state is State.DECIDED
    assert found.next_item is None and found.later == ()


def test_unmigrated_amounts_are_unknown_and_for_our_team(seeded):
    found = find_missing(claim_of(seeded, "JVM-CL-250902"))
    assert found.state is State.DECIDED
    (item,) = found.team_items
    assert item.who is Who.TEAM
    assert "Dwelling" in item.title and "All perils deductible" in item.title
    assert "$" not in item.title + item.why


def test_known_older_amounts_raise_nothing(seeded):
    assert find_missing(claim_of(seeded, "JVM-CL-250871")).team_items == ()


def test_todays_policy_never_changes_the_result(seeded):
    before = find_missing(claim_of(seeded, "JVM-CL-250902"))
    with connect(seeded.state.settings.database_path) as connection:
        connection.execute(
            "UPDATE policies SET status = 'CANCELLED', coverage_json = ?",
            (json.dumps({"schema_version": 2, "dwelling": 1}),),
        )
        connection.commit()
    assert find_missing(claim_of(seeded, "JVM-CL-250902")) == before


def test_unreadable_coverage_is_unknown_not_an_error(seeded):
    claim = claim_of(seeded, "JVM-CL-260016")
    claim["coverage_snapshot"] = {"schema_version": 9}
    assert [item.code for item in find_missing(claim).team_items] == ["coverage_unreadable"]


UNREADABLE = "The frozen coverage can't be read, so its amounts are unknown."
NO_LIMITS = "The frozen coverage has no limits, so they are unknown."


@pytest.mark.parametrize("number", ["JVM-CL-250902", "JVM-CL-260016"])  # decided, open
@pytest.mark.parametrize(
    ("snapshot", "message", "code"),
    [
        ({"schema_version": 9, "dwelling": 5}, UNREADABLE, "coverage_unreadable"),
        ({"schemaVersion": 9}, UNREADABLE, "coverage_unreadable"),
        ({"schema_version": 2}, NO_LIMITS, "no_limits"),
        ({"schemaVersion": 1}, NO_LIMITS, "no_limits"),
    ],
)
def test_coverage_we_cannot_use_is_plain_on_the_page(
    client, seeded, number, snapshot, message, code
):
    """The page opens, says the amounts are unknown and makes none up, decided or not."""

    with connect(seeded.state.settings.database_path) as connection:
        connection.execute(
            "UPDATE claims SET coverage_snapshot_json = ? WHERE claim_number = ?",
            (json.dumps(snapshot), number),
        )
        connection.commit()
    choose_role(client, "eli.brooks")
    response = client.get(f"/claims/{number}")
    assert response.status_code == 200
    page = unescape(response.text)
    assert f'data-team-item="{code}"' in page
    block = page.split("<h2>Coverage snapshot</h2>")[1].split("<h2>Reported account</h2>")[0]
    assert "data-coverage-unknown" in block and message in block
    assert "$" not in block

    found = find_missing(claim_of(seeded, number))
    assert (message in found.headline) == (found.state is State.DECIDED)
    if found.state is State.DECIDED:
        assert found.headline in page
    packet = build_claim_packet(seeded.state.repositories, number)
    assert any("unknown" in caveat for caveat in packet.caveats if "frozen" in caveat)


def test_every_claim_gets_one_cited_repeatable_result_and_no_decision(seeded):
    claims = all_claims(seeded)
    assert len(claims) == 8
    for claim in claims:
        found = find_missing(claim)
        assert found == find_missing(claim)
        assert (found.next_item is not None) == (found.state is State.ITEM_MISSING)
        known = {"CLAIM", "COVERAGE"} | {item["evidence_number"] for item in claim["evidence"]}
        items = [item for item in (found.next_item, *found.later, *found.team_items) if item]
        for item in items:
            assert item.sources and set(item.sources) <= known
        text = " ".join([found.headline, *(f"{item.title} {item.why}" for item in items)]).lower()
        for word in ("approve", "deny", "denied", "pay"):
            assert word not in text


# Who reported it (W3-04)


def test_a_desk_claim_names_the_person_who_recorded_it(seeded):
    origin = claim_origin(claim_of(seeded, "JVM-CL-260014"))
    assert not origin.from_partner
    assert "Maya Chen" in origin.label


def test_partner_claims_keep_the_partner_name_and_never_name_a_person(seeded):
    names = {}
    for number in ("JVM-CL-260017", "JVM-CL-260018", "JVM-CL-260019"):
        origin = claim_origin(claim_of(seeded, number))
        assert origin.from_partner
        assert origin.label == "Partner connection, no person recorded"
        names[number] = (origin.partner, origin.has_other_version)
    assert names == {
        "JVM-CL-260017": ("ROADSIDE-BRIDGE", True),
        "JVM-CL-260018": ("AGENCY-BRIDGE", False),
        "JVM-CL-260019": ("ROADSIDE-BRIDGE", False),
    }


@pytest.mark.parametrize("value", [None, "", "   ", 7, ["A"], {"name": "A"}])
def test_a_missing_or_odd_partner_name_changes_nothing_for_the_partner(client, app, value):
    payload = {
        "submissionId": "ODD-1",
        "polNo": "JVM-HO-20481",
        "dtIncident": "10292026",
        "lossCause": "WIND01",
        "lossDesc": "Wind lifted ridge shingles and water entered the attic.",
        "lossLoc": "Roof",
        "reportedBy": value,
    }
    response = client.post("/api/v1/fnol", json=payload, headers=BRIDGE)
    assert response.status_code == 201
    assert claim_origin(claim_of(app, response.json()["claimNo"])).partner is None


def test_a_partner_claim_saved_before_names_were_kept_says_not_recorded(seeded, client):
    with connect(seeded.state.settings.database_path) as connection:
        connection.execute("DELETE FROM fnol_sources")
        connection.commit()
    choose_role(client, "eli.brooks")
    page = client.get("/claims/JVM-CL-260018").text
    assert "<dd data-partner>Not recorded</dd>" in page


def test_the_partner_name_is_escaped_and_cut(client):
    payload = {
        "submissionId": "ODD-2",
        "polNo": "JVM-HO-20481",
        "dtIncident": "10292026",
        "lossCause": "WIND01",
        "lossDesc": "Wind lifted ridge shingles and water entered the attic.",
        "lossLoc": "Roof",
        "reportedBy": "<script>x</script>" + "A" * 200,
    }
    number = client.post("/api/v1/fnol", json=payload, headers=BRIDGE).json()["claimNo"]
    choose_role(client, "eli.brooks")
    page = client.get(f"/claims/{number}").text
    assert "<script>x</script>" not in page
    assert "&lt;script&gt;" in page and "A" * 81 not in page


# The page


def test_the_claim_page_shows_the_next_item_and_who_acts(seeded, client):
    choose_role(client, "eli.brooks")
    page = client.get("/claims/JVM-CL-260015").text
    assert page.count("data-next-item=") == 1
    assert 'data-next-item="verify_evidence"' in page
    assert 'data-later-item="more_evidence"' in page
    assert "None on file" in page


def test_the_second_version_warning_shows_only_where_it_applies(seeded, client):
    choose_role(client, "eli.brooks")
    assert "data-other-version" in client.get("/claims/JVM-CL-260017").text
    assert "data-other-version" not in client.get("/claims/JVM-CL-260018").text
    assert "data-other-version" not in client.get("/claims/JVM-CL-260014").text


def test_a_decided_older_claim_shows_unknown_amounts_and_no_request(seeded, client):
    choose_role(client, "eli.brooks")
    page = client.get("/claims/JVM-CL-250902").text
    assert 'data-missing-state="decided"' in page
    assert 'data-team-item="unknown_amounts"' in page
    assert "data-next-item" not in page


def test_an_older_database_gets_the_new_table_without_reseeding(tmp_path):
    from fastapi.testclient import TestClient

    from app.config import Settings
    from app.main import create_app
    from app.seed import seed_database

    path = tmp_path / "old.db"
    seed_database(path)
    with connect(path) as connection:
        connection.execute("DROP TABLE fnol_sources")
        connection.commit()
    with TestClient(create_app(Settings(database_path=path, seed_on_start=False))) as client:
        choose_role(client, "eli.brooks")
        assert client.get("/claims/JVM-CL-260014").status_code == 200


def test_the_page_says_rejected_evidence_is_not_counted(seeded, client):
    with connect(seeded.state.settings.database_path) as connection:
        connection.execute(
            "UPDATE evidence SET status = 'REJECTED' WHERE evidence_number = 'JVM-EV-260043'"
        )
        connection.commit()
    choose_role(client, "eli.brooks")
    page = client.get("/claims/JVM-CL-260015").text
    assert "1 rejected (not counted)" in page
    assert "Two verified evidence records are needed." in page
