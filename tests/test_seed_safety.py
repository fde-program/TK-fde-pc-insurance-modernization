"""Starting the app never clears a database that is in use. Only the reset command does."""

from __future__ import annotations

import logging

import pytest
from fastapi.testclient import TestClient

from app import seed
from app.config import Settings
from app.db import connect, initialize
from app.main import create_app
from tests.requests_helpers import approve, saved

CLAIM = "JVM-CL-260016"
KEPT = ("claim_requests", "assistant_runs", "assistant_run_steps", "audit_log", "claim_events")


def rows(path):
    with connect(path) as connection:
        return {
            table: [tuple(row) for row in connection.execute(f"SELECT * FROM {table}")]  # noqa: S608
            for table in KEPT
        }


def start(path):
    settings = Settings(database_path=path, session_secret="test-only-secret")  # noqa: S106
    assert settings.seed_on_start
    app = create_app(settings)
    with TestClient(app):
        pass
    return app


@pytest.fixture
def in_use(app, client):
    from tests.conftest import choose_role

    choose_role(client, "eli.brooks")
    approve(client, CLAIM)
    assert len(saved(app, CLAIM)) == 1
    return app.state.settings.database_path


def test_new_sample_data_never_clears_a_database_in_use(in_use, monkeypatch, caplog):
    before = rows(in_use)
    monkeypatch.setattr(seed, "SEED_VERSION", "a-later-release")
    with caplog.at_level(logging.WARNING, logger="app.seed"):
        app = start(in_use)
    assert rows(in_use) == before
    assert len(saved(app, CLAIM)) == 1
    assert "scripts.reset_db" in caplog.text


def test_a_database_with_no_sample_data_mark_is_left_alone(in_use):
    with connect(in_use) as connection:
        connection.execute("DELETE FROM app_meta WHERE key = 'seed_version'")
        connection.commit()
    before = rows(in_use)
    start(in_use)
    assert rows(in_use) == before


def test_an_empty_database_is_filled(tmp_path):
    path = tmp_path / "new.db"
    initialize(path)
    assert start(path).state.repositories.get_claim(CLAIM) is not None


def test_the_reset_still_clears_everything(in_use):
    seed.seed_database(in_use, force=True)
    assert rows(in_use)["claim_requests"] == []
