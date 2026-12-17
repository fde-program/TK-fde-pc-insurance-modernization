from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = PROJECT_ROOT / ".env"

ASSISTANT_MODES = ("auto", "gateway", "bedrock", "local", "off")
# Policy search (W2-02): search by meaning with Titan ("auto" = when set up), and re-ranking.
POLICY_MEANING_MODES = ("auto", "off")
POLICY_RERANK_MODES = ("off", "on")
MODEL_LOG_LEVELS = ("off", "on", "verbose")
# Any one of these is enough for boto3 to find AWS credentials for Bedrock.
BEDROCK_CREDENTIAL_VARS = ("AWS_BEARER_TOKEN_BEDROCK", "AWS_ACCESS_KEY_ID", "AWS_PROFILE")
BEDROCK_REGION_VARS = ("AWS_REGION", "AWS_DEFAULT_REGION")
# The FDE program model gateway (docs/model-access.md): Claude Haiku over the Anthropic
# Messages API, with the learner's own key. Both values come only from the environment.
GATEWAY_URL_VAR = "FDE_GATEWAY_BASE_URL"
GATEWAY_KEY_VAR = "FDE_GATEWAY_KEY"
# Gateway keys start with this (a public prefix, like a key type, not part of the secret). Amazon
# rejects them, so a Bedrock key with this prefix is sent to the gateway's Bedrock address.
GATEWAY_KEY_PREFIX = "fdeg_"
# The gateway's Bedrock route: {FDE_GATEWAY_BASE_URL}/bedrock, region as in the program's example.
GATEWAY_BEDROCK_PATH = "/bedrock"
GATEWAY_BEDROCK_REGION = "us-east-1"
# Read timeout for one Bedrock call. Nova Lite answers in a few seconds; a call that takes
# longer than this is abandoned and the page answers from local rules instead.
DEFAULT_MODEL_TIMEOUT_SECONDS = 30.0
# Room reserved for the model's answer (Converse maxTokens). Answers are two to five sentences.
DEFAULT_MODEL_MAX_TOKENS = 1000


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


def _choice(name: str, default: str, allowed: tuple[str, ...]) -> str:
    value = os.getenv(name, default).strip().lower() or default
    if value not in allowed:
        raise ValueError(f"{name}={value!r} is not valid; use one of {allowed}.")
    return value


def _flag(name: str, default: str) -> bool:
    return os.getenv(name, default).strip().lower() not in ("0", "false", "no", "off")


def _positive_number(name: str, default: float, kind: type) -> float | int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = kind(raw)
    except ValueError:
        value = 0
    if value <= 0:
        raise ValueError(f"{name}={raw!r} is not valid; use a positive {kind.__name__}.")
    return value


def _bedrock_key_is_gateway_key() -> bool:
    # Only the public prefix is compared; the key itself is never read out or logged.
    return os.getenv("AWS_BEARER_TOKEN_BEDROCK", "").strip().startswith(GATEWAY_KEY_PREFIX)


def bedrock_via_gateway() -> bool:
    """True when Bedrock calls go to the FDE gateway's Bedrock route instead of Amazon.

    That is the program's setup: the gateway key in AWS_BEARER_TOKEN_BEDROCK, plus the gateway
    address. A real Amazon key keeps going to Amazon.
    """

    return _bedrock_key_is_gateway_key() and bool(os.getenv(GATEWAY_URL_VAR, "").strip())


def gateway_bedrock_endpoint() -> str:
    return os.getenv(GATEWAY_URL_VAR, "").strip().rstrip("/") + GATEWAY_BEDROCK_PATH


def bedrock_setup_problem() -> str | None:
    """What is missing for a Bedrock call, by variable name only (never a value)."""

    if not any(os.getenv(name) for name in BEDROCK_CREDENTIAL_VARS):
        return "no AWS credentials (set AWS_BEARER_TOKEN_BEDROCK in .env)"
    if _bedrock_key_is_gateway_key() and not bedrock_via_gateway():
        return (
            "AWS_BEARER_TOKEN_BEDROCK holds an FDE gateway key, which Amazon rejects "
            f"(set {GATEWAY_URL_VAR} in .env to use the gateway's Bedrock route)"
        )
    if bedrock_via_gateway():
        return None  # the gateway route has a default region
    if not any(os.getenv(name) for name in BEDROCK_REGION_VARS):
        return "no AWS region (set AWS_REGION in .env)"
    return None


def gateway_configured() -> bool:
    """True when both the FDE gateway address and key are set (values are never read out)."""

    return all(os.getenv(name, "").strip() for name in (GATEWAY_URL_VAR, GATEWAY_KEY_VAR))


def gateway_setup_problem() -> str | None:
    """What is missing for a gateway call, by variable name only (never a value)."""

    if not os.getenv(GATEWAY_KEY_VAR, "").strip():
        return f"no FDE gateway key (set {GATEWAY_KEY_VAR} in .env)"
    if not os.getenv(GATEWAY_URL_VAR, "").strip():
        return f"no FDE gateway address (set {GATEWAY_URL_VAR} in .env)"
    return None


@dataclass(frozen=True, slots=True)
class Settings:
    database_path: Path = PROJECT_ROOT / ".local" / "loss-desk.db"
    session_secret: str = "local-dev-session-secret"  # noqa: S105
    environment_name: str = "local"
    seed_on_start: bool = True
    bridge_key: str = "local-dev-bridge-key"
    outbox_ledger_path: Path = PROJECT_ROOT / ".local" / "outbox-dispatch.log"
    # Claim assistant: "auto" (the FDE gateway when its key is set, else Amazon Bedrock when AWS
    # credentials exist, else local rules), "gateway" (always try the gateway), "bedrock"
    # (always try Bedrock), "local" (no network) or "off" (hide the panel).
    # The dataclass default stays offline so tests never call a model.
    assistant_mode: str = "local"
    # Bedrock model id; empty means Amazon Nova Lite (us.amazon.nova-lite-v1:0).
    assistant_model: str = ""
    # Gateway model id; empty means Claude Haiku 5.5 (claude-haiku-5-5), the gateway's model.
    gateway_model: str = ""
    host: str = "127.0.0.1"
    port: int = 8765
    # Developer log of model calls to stderr: "off", "on" (HTTP status, error code, latency,
    # tokens) or "verbose" (plus network error detail). Never questions, packets, answers or
    # AWS error message text.
    model_log: str = "off"
    # Bedrock read timeout per call, and the room reserved for the answer.
    model_timeout_seconds: float = DEFAULT_MODEL_TIMEOUT_SECONDS
    model_max_tokens: int = DEFAULT_MODEL_MAX_TOKENS
    # Policy search by meaning (Titan through the gateway's Bedrock route) and Haiku re-ranking.
    # The dataclass defaults are off so tests never call a model; from_env reads .env.
    policy_meaning: str = "off"
    policy_rerank: str = "off"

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
        policy_meaning = _choice("LOSS_DESK_POLICY_MEANING", "auto", POLICY_MEANING_MODES)
        policy_rerank = _choice("LOSS_DESK_POLICY_RERANK", "off", POLICY_RERANK_MODES)
        # "bedrock" promises the model, so a missing key or region stops the app at boot
        # instead of every question quietly falling back. "auto" falls back by design (W1-03).
        if mode == "bedrock" and (problem := bedrock_setup_problem()):
            raise ValueError(f"LOSS_DESK_ASSISTANT=bedrock but {problem}.")
        if mode == "gateway" and (problem := gateway_setup_problem()):
            raise ValueError(f"LOSS_DESK_ASSISTANT=gateway but {problem}.")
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
            gateway_model=os.getenv("LOSS_DESK_GATEWAY_MODEL", "").strip(),
            host=os.getenv("LOSS_DESK_HOST", "127.0.0.1"),
            port=int(os.getenv("LOSS_DESK_PORT", "8765")),
            model_log=model_log,
            model_timeout_seconds=_positive_number(
                "LOSS_DESK_MODEL_TIMEOUT", DEFAULT_MODEL_TIMEOUT_SECONDS, float
            ),
            model_max_tokens=_positive_number(
                "LOSS_DESK_MODEL_MAX_TOKENS", DEFAULT_MODEL_MAX_TOKENS, int
            ),
            policy_meaning=policy_meaning,
            policy_rerank=policy_rerank,
        )


TEMPLATES_DIR = PROJECT_ROOT / "app" / "templates"
STATIC_DIR = PROJECT_ROOT / "app" / "static"
FIXTURES_DIR = PROJECT_ROOT / "fixtures"
