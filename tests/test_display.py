from __future__ import annotations

import re

import pytest

from app.display import plain_date, plain_time
from tests.conftest import choose_role, csrf_from


@pytest.mark.parametrize(
    ("stored", "shown"),
    [
        ("2026-10-26T21:42:00Z", "Oct 26, 2026, 9:42 PM UTC"),
        ("2026-01-05T00:05:00Z", "Jan 5, 2026, 12:05 AM UTC"),
        ("2026-01-05T12:00:00Z", "Jan 5, 2026, 12:00 PM UTC"),
        ("unknown", "unknown"),
        ("", ""),
        (None, ""),
    ],
)
def test_times_are_written_in_plain_words(stored, shown):
    assert plain_time(stored) == shown


def test_dates_are_written_in_plain_words():
    assert plain_date("2026-10-08") == "Oct 8, 2026"
    assert plain_date("not a date") == "not a date"
    assert plain_date(None) == ""


def test_whats_missing_comes_first_on_a_claim(client):
    choose_role(client, "eli.brooks")
    page = client.get("/claims/JVM-CL-260016").text
    order = ["<h1>", ">What's missing<", ">Prepare the next step<", ">Coverage snapshot<"]
    places = [page.index(text) for text in order]
    assert places == sorted(places)


def test_long_sections_start_closed_and_open_with_a_result(client):
    choose_role(client, "eli.brooks")
    claim = "/claims/JVM-CL-260016"
    page = client.get(claim)
    assert "<details data-policy-panel>" in page.text
    assert "<details data-ask-panel>" in page.text
    token = csrf_from(page)
    found = client.post(f"{claim}/policy-search", data={"csrf": token, "query": "water damage"})
    assert "<details data-policy-panel open>" in found.text
    asked = client.post(f"{claim}/ask", data={"csrf": token, "question": "What happened?"})
    assert "<details data-ask-panel open>" in asked.text


@pytest.mark.parametrize("path", ["/", "/claims", "/claims/JVM-CL-260015", "/claims/JVM-CL-250902"])
def test_no_computer_style_times_are_shown(client, path):
    choose_role(client, "eli.brooks")
    shown = re.sub(r"<[^>]+>", " ", client.get(path).text)
    assert not re.search(r"\d{4}-\d\d-\d\dT\d\d:", shown)
