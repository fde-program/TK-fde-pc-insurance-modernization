"""Prepare and approve a request through the pages, as an adjuster would."""

from __future__ import annotations

import re

from tests.conftest import choose_role, csrf_from
from tests.test_request_agent import prepare


def hidden(page, name):
    return re.search(rf'name="{name}" value="([^"]*)"', page.text).group(1)


def form_of(page, **changes):
    data = {
        "csrf": csrf_from(page),
        "run_number": hidden(page, "run_number"),
        "draft_id": hidden(page, "draft_id"),
        "recipient": "policyholder",
        "text": "Dear customer, please send two photos of the damage.",
    }
    return data | changes


def send(client, claim, data):
    return client.post(f"/claims/{claim}/requests", data=data)


def approve(client, claim, **changes):
    return send(client, claim, form_of(prepare(client, claim=claim), **changes))


def saved(app, claim):
    return app.state.repositories.list_claim_requests(claim)


def add_evidence(client, claim, actor="maya.chen"):
    choose_role(client, actor)
    token = csrf_from(client.get(f"/claims/{claim}"))
    response = client.post(
        f"/claims/{claim}/evidence",
        data={
            "csrf": token,
            "title": "Kitchen photo",
            "category": "photo_note",
            "source": "Portal",
            "body": "A photo of the kitchen floor after the leak.",
        },
    )
    assert "Evidence record added." in response.text
    choose_role(client, "eli.brooks")
