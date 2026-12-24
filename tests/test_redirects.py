"""After a form, the app only ever goes back to its own pages."""

from __future__ import annotations

from urllib.parse import urlsplit

import pytest

from tests.conftest import choose_role, csrf_from

FORMS = {
    "requests": {"run_number": "JVM-RUN-000001", "draft_id": "x", "recipient": "policyholder"},
    "evidence": {
        "title": "Photo",
        "category": "photo_note",
        "source": "Portal",
        "body": "A photo of the kitchen floor.",
    },
    "transition": {"target": "UNDER_REVIEW", "note": "Start the review of this claim."},
    "decision": {"decision": "DENIED", "reason": "A long enough reason for the decision."},
}


@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        ("%5C%5Cevil.example", "/claims/%5C%5Cevil.example"),
        ("https:evil.example", "/claims/https%3Aevil.example"),
        ("JVM-CL-1%3Fnotice=Approved", "/claims/JVM-CL-1%3Fnotice%3DApproved"),
        ("JVM-CL-1%23top", "/claims/JVM-CL-1%23top"),
    ],
)
def test_a_made_up_claim_number_stays_on_this_site(client, form, typed, expected):
    choose_role(client, "eli.brooks")
    token = csrf_from(client.get("/claims/JVM-CL-260016"))
    response = client.post(
        f"/claims/{typed}/{form}", data={"csrf": token, **FORMS[form]}, follow_redirects=False
    )
    assert response.status_code == 303
    target = urlsplit(response.headers["location"])
    assert (target.scheme, target.netloc, target.path) == ("", "", expected)
    assert target.query.startswith("error=") and target.fragment == ""
