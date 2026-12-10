from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True, slots=True)
class Settings:
    database_path: Path = PROJECT_ROOT / ".local" / "loss-desk.db"
    session_secret: str = "local-dev-session-secret"  # noqa: S105
    environment_name: str = "local"
    seed_on_start: bool = True
    bridge_key: str = "local-dev-bridge-key"
    outbox_ledger_path: Path = PROJECT_ROOT / ".local" / "outbox-dispatch.log"
    # Claim assistant: "auto" (the model when credentials exist, else local rules), "claude",
    # "local" (no network) or "off". The dataclass default stays offline for tests.
    assistant_mode: str = "local"
    # Model provider: "bedrock" (Amazon Bedrock Converse API, default model Amazon Nova Lite) or
    # "anthropic" (Claude API). An empty model means the provider's default model.
    assistant_provider: str = "bedrock"
    assistant_model: str = ""

    @classmethod
    def from_env(cls) -> Settings:
        database_path = Path(
            os.getenv("LOSS_DESK_DB", str(PROJECT_ROOT / ".local" / "loss-desk.db"))
        )
        return cls(
            database_path=database_path,
            session_secret=os.getenv("LOSS_DESK_SESSION_SECRET", "local-dev-session-secret"),
            environment_name=os.getenv("LOSS_DESK_ENV", "local"),
            seed_on_start=os.getenv("LOSS_DESK_SEED", "1") != "0",
            bridge_key=os.getenv("LOSS_DESK_BRIDGE_KEY", "local-dev-bridge-key"),
            outbox_ledger_path=Path(
                os.getenv(
                    "LOSS_DESK_OUTBOX_LEDGER",
                    str(PROJECT_ROOT / ".local" / "outbox-dispatch.log"),
                )
            ),
            assistant_mode=os.getenv("LOSS_DESK_ASSISTANT", "auto"),
            assistant_provider=os.getenv("LOSS_DESK_MODEL_PROVIDER", "bedrock"),
            assistant_model=os.getenv("LOSS_DESK_MODEL", ""),
        )


TEMPLATES_DIR = PROJECT_ROOT / "app" / "templates"
STATIC_DIR = PROJECT_ROOT / "app" / "static"
FIXTURES_DIR = PROJECT_ROOT / "fixtures"
