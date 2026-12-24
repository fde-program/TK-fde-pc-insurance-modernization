"""A name or address changed by a later Polaris extract stays hidden from every model."""

from __future__ import annotations

import json

import pytest

from app.db import connect
from app.legacy.polaris import import_extract
from app.modernization.claim_context import build_claim_packet
from app.modernization.claim_tools import LOOKUPS, SEARCH_POLICY, ClaimLookups
from tests.conftest import choose_role

CLAIM = "JVM-CL-260015"
OLD = ("Morgan", "Bell")


def policy_of(app):
    return app.state.repositories.get_claim(CLAIM)


def extract(tmp_path, app, sequence, name, address):
    """The next nightly file, with only this claim's policy in it."""

    path = tmp_path / f"extract_{sequence:04d}.psv"
    number = policy_of(app)["policy_number"]
    path.write_text(
        f"H|POLEXTR|{sequence:04d}|202610{sequence - 13}T020000Z|1\n"
        f"P|{number}|{name}|{address}|01012026|12312026|A|PAL=25000000|CDED=100000\n"
        "T|1\n",
        encoding="utf-8",
    )
    result = import_extract(app.state.settings.database_path, path)
    assert (result.status, result.applied_count) == ("applied", 1), result
    return path


def former(app):
    return [
        (item["holder_name"], item["property_address"]) for item in policy_of(app)["former_details"]
    ]


@pytest.fixture
def renamed(app, tmp_path):
    """The claim text names the policyholder and address of the day; then both change, twice."""

    before = policy_of(app)
    street = before["property_address"].split(",")[0]
    text = f"{before['holder_name']} of {street} called. Ms Bell sent a photo of the bumper."
    with connect(app.state.settings.database_path) as connection:
        connection.execute("UPDATE claims SET summary = ? WHERE claim_number = ?", (text, CLAIM))
        connection.execute(
            "UPDATE evidence SET title = ?, body = ? WHERE claim_id = ?",
            (f"Note from {before['holder_name']}", text, before["id"]),
        )
        connection.commit()
    extract(tmp_path, app, 43, "ASHDOWN, MORGANA", "9 QUARRY LANE, ALDER FORK, OR")
    extract(tmp_path, app, 44, "THORNE, MORGANA", "12 HARBOR STREET, ALDER FORK, OR")
    app.private = (*OLD, street, "Ashdown", "Morgana", "Quarry Lane", "Thorne", "Harbor Street")
    return app


def test_the_old_name_and_address_are_kept_in_order(renamed):
    kept = former(renamed)
    assert [name for name, _ in kept] == ["Morgan Bell", "Morgana Ashdown"]
    assert "Quarry Lane" in kept[1][1]


def test_an_extract_that_changes_neither_keeps_nothing(app, tmp_path):
    claim = policy_of(app)
    first, last = claim["holder_name"].split(" ", 1)
    from app.config import FIXTURES_DIR

    row = next(
        line
        for line in (FIXTURES_DIR / "polaris/extract_0042.psv").read_text("utf-8").splitlines()
        if claim["policy_number"] in line
    )
    extract(tmp_path, app, 43, f"{last}, {first}".upper(), row.split("|")[3])
    assert former(app) == []


def test_no_lookup_gives_the_ai_an_old_name_or_address(renamed):
    lookups = ClaimLookups.for_person(
        renamed.state.repositories,
        claim_number=CLAIM,
        actor_id="eli.brooks",
        policy_search=renamed.state.policy_search,
    )
    replies = {
        name: lookups.run(name, "collision" if name == SEARCH_POLICY else "") for name in LOOKUPS
    }
    assert all(reply.status.value != "failed" for reply in replies.values())
    sent = "\n".join(reply.to_json() for reply in replies.values()).lower()
    assert "bumper" in sent and "[policyholder]" in sent and "[property address]" in sent
    assert [word for word in renamed.private if word.lower() in sent] == []


def test_the_claim_questions_hide_them_too(renamed):
    packet = build_claim_packet(renamed.state.repositories, CLAIM)
    sent = packet.to_model_input().lower()
    assert [word for word in renamed.private if word.lower() in sent] == []
    assert packet.clean_question("Did Morgan Bell report it?") == "Did [policyholder] report it?"
    # The packet's own list of fields never names them either.
    assert "former" not in json.dumps(packet.sent_fields)


def test_old_details_are_not_shown_on_the_page(renamed, client):
    with connect(renamed.state.settings.database_path) as connection:
        connection.execute("UPDATE claims SET summary = 'Bumper damage in a car park.'")
        connection.execute("UPDATE evidence SET title = 'Photo', body = 'The bumper.'")
        connection.commit()
    choose_role(client, "eli.brooks")
    page = client.get(f"/claims/{CLAIM}").text
    assert "Morgana Thorne" in page
    assert "Ashdown" not in page and "Morgan Bell" not in page
