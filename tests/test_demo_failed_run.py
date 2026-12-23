"""The failed-run demo (W3-10): it shows the failure, saves the run, and stays out of the app."""

from __future__ import annotations

from app.config import PROJECT_ROOT
from app.modernization.claim_tools import ClaimLookups
from scripts.demo_failed_run import unreadable
from tests.conftest import choose_role, csrf_from

CLAIM = "JVM-CL-260016"


def test_the_demo_shows_no_draft_and_leaves_a_record(client, monkeypatch):
    choose_role(client, "eli.brooks")
    page = client.get(f"/claims/{CLAIM}")
    with monkeypatch.context() as broken:
        broken.setattr(ClaimLookups, "_evidence", unreadable)
        failed = client.post(f"/claims/{CLAIM}/next-step", data={"csrf": csrf_from(page)}).text
    assert "so nothing was drafted" in failed and "data-lookup-failed" in failed
    assert "data-draft=" not in failed

    later = client.get(f"/claims/{CLAIM}").text  # the normal app, afterwards
    assert "Stopped: a lookup failed" in later

    again = client.post(f"/claims/{CLAIM}/next-step", data={"csrf": csrf_from(page)}).text
    assert "data-draft=" in again
    assert "Prepare it again" in again


def test_nothing_in_the_app_can_switch_the_failure_on():
    for path in [PROJECT_ROOT / "run.py", *(PROJECT_ROOT / "app").rglob("*.py")]:
        assert "demo_failed_run" not in path.read_text(encoding="utf-8")
