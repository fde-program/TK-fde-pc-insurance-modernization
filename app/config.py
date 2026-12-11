from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = PROJECT_ROOT / ".env"

ASSISTANT_MODES = ("auto", "bedrock", "local", "off")
MODEL_LOG_LEVELS = ("off", "on", "verbose")


def load_env_file(path: Path | None = ENV_FILE) -> list[str]:
    """Load KEY=VALUE lines from a local .env file into the process environment.

    Variables already set in the shell win, so a one-off override still works. Blank values
    are skipped, so an unfilled line in .env never hides a real setting. Returns the names it
    set (never the values). The file is git-ignored; .env.example is the committed template.
    """

    if path is None or not path.is_file():
        return []
    loaded = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        name = name.removeprefix("export ").strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].rstrip()
        if name and value and name not in os.environ:
            os.environ[name] = value
            loaded.append(name)
    return loaded


def _flag(name: str, default: str) -> bool:
    return os.getenv(name, default).strip().lower() not in ("0", "false", "no", "off")


@dataclass(frozen=True, slots=True)
class Settings:
    database_path: Path = PROJECT_ROOT / ".local" / "loss-desk.db"
    session_secret: str = "local-dev-session-secret"  # noqa: S105
    environment_name: str = "local"
    seed_on_start: bool = True
    bridge_key: str = "local-dev-bridge-key"
    outbox_ledger_path: Path = PROJECT_ROOT / ".local" / "outbox-dispatch.log"
    # Claim assistant: "auto" (Amazon Bedrock when AWS credentials exist, else local rules),
    # "bedrock" (always try Bedrock), "local" (no network) or "off" (hide the panel).
    # The dataclass default stays offline so tests never call a model.
    assistant_mode: str = "local"
    # Bedrock model id; empty means Amazon Nova Lite (us.amazon.nova-lite-v1:0).
    assistant_model: str = ""
    host: str = "127.0.0.1"
    port: int = 8765
    # Developer log of model calls to stderr: "off", "on" (HTTP status, error code, latency,
    # tokens) or "verbose" (plus AWS error text). Never questions, packets or answers.
    model_log: str = "off"

    @classmethod
    def from_env(cls, env_file: Path | None = ENV_FILE) -> Settings:
        """Settings from the environment, after loading the local .env file if there is one."""

        load_env_file(env_file)
        mode = os.getenv("LOSS_DESK_ASSISTANT", "auto").strip().lower()
        if mode not in ASSISTANT_MODES:
            raise ValueError(
                f"LOSS_DESK_ASSISTANT={mode!r} is not valid; use one of {ASSISTANT_MODES}."
            )
        model_log = os.getenv("LOSS_DESK_MODEL_LOG", "off").strip().lower() or "off"
        if model_log not in MODEL_LOG_LEVELS:
            raise ValueError(
                f"LOSS_DESK_MODEL_LOG={model_log!r} is not valid; use one of {MODEL_LOG_LEVELS}."
            )
        database_path = Path(
            os.getenv("LOSS_DESK_DB", str(PROJECT_ROOT / ".local" / "loss-desk.db"))
        )
        return cls(
            database_path=database_path,
            session_secret=os.getenv("LOSS_DESK_SESSION_SECRET", "local-dev-session-secret"),
            environment_name=os.getenv("LOSS_DESK_ENV", "local"),
            seed_on_start=_flag("LOSS_DESK_SEED", "1"),
            bridge_key=os.getenv("LOSS_DESK_BRIDGE_KEY", "local-dev-bridge-key"),
            outbox_ledger_path=Path(
                os.getenv(
                    "LOSS_DESK_OUTBOX_LEDGER",
                    str(PROJECT_ROOT / ".local" / "outbox-dispatch.log"),
                )
            ),
            assistant_mode=mode,
            assistant_model=os.getenv("LOSS_DESK_MODEL", "").strip(),
            host=os.getenv("LOSS_DESK_HOST", "127.0.0.1"),
            port=int(os.getenv("LOSS_DESK_PORT", "8765")),
            model_log=model_log,
        )


TEMPLATES_DIR = PROJECT_ROOT / "app" / "templates"
STATIC_DIR = PROJECT_ROOT / "app" / "static"
FIXTURES_DIR = PROJECT_ROOT / "fixtures"
