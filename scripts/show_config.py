"""Show the settings the app will run with, after reading .env. Secrets are never printed.

    uv run python -m scripts.show_config

Run it before a demo to confirm whether the claim assistant will call a model (the FDE
gateway or Amazon Bedrock) or answer from local rules.
"""

from __future__ import annotations

import os
from pathlib import Path

from app.config import (
    ENV_FILE,
    GATEWAY_KEY_VAR,
    GATEWAY_URL_VAR,
    Settings,
    bedrock_setup_problem,
    bedrock_via_gateway,
    gateway_configured,
    load_env_file,
)
from app.modernization.claim_assistant import (
    GATEWAY_MODEL,
    NOVA_LITE_MODEL,
    _credentials_configured,
    bedrock_guardrail_from_env,
)

# Credentials are only ever checked for presence: their values are never read into this
# script, so nothing printed below can carry one. The gateway address is not a secret.
_BEDROCK_KEY_VAR = "AWS_BEARER_TOKEN_BEDROCK"


def _is_present(name: str) -> bool:
    return bool(os.environ.get(name, "").strip())


def describe(env_file: Path | None = ENV_FILE) -> list[str]:
    loaded = load_env_file(env_file)
    env_note = f"{ENV_FILE.name} found, {len(loaded)} value(s) loaded"
    if env_file is None or not env_file.is_file():
        env_note = f"no {ENV_FILE.name} (copy .env.example to .env)"
    try:
        settings = Settings.from_env(env_file=None)
    except ValueError as exc:
        # The message names variables only, never their values.
        return [f"settings file:      {env_note}", f"=> the app will not start: {exc}"]
    has_aws = _credentials_configured()
    has_gateway = gateway_configured()
    mode = settings.assistant_mode
    gateway_verdict = (
        "answers come from Claude Haiku via the FDE gateway (local rules if a call fails)"
    )
    if mode == "off":
        verdict = "assistant panel hidden"
    elif mode == "local":
        verdict = "local rules only; no model calls"
    elif mode == "gateway" or (mode == "auto" and has_gateway):
        verdict = gateway_verdict
    elif has_aws and bedrock_via_gateway():
        verdict = (
            "answers come from Nova Lite via the FDE gateway's Bedrock route, without prompt "
            "caching (local rules if a call fails)"
        )
    elif has_aws:
        verdict = "answers come from Amazon Bedrock (local rules if a call fails)"
    else:
        verdict = "no FDE gateway key or AWS credentials, so local rules answer"
    key_present = _is_present(_BEDROCK_KEY_VAR)
    guardrail = bedrock_guardrail_from_env()
    region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION") or "not set"
    guardrail_note = (
        f"{guardrail['guardrailIdentifier']} / {guardrail['guardrailVersion']}"
        if guardrail
        else "not used"
    )
    app_url = f"http://{settings.host}:{settings.port}/welcome"
    return [
        f"settings file:      {env_note}",
        f"app:                {app_url}  (env {settings.environment_name})",
        f"database:           {settings.database_path}",
        f"assistant mode:     {mode}",
        f"gateway model:      {settings.gateway_model or GATEWAY_MODEL}",
        "gateway address:    " + (os.getenv(GATEWAY_URL_VAR, "").strip() or "not set"),
        "gateway key:        " + ("set (hidden)" if _is_present(GATEWAY_KEY_VAR) else "not set"),
        f"Bedrock model:      {settings.assistant_model or NOVA_LITE_MODEL}",
        f"AWS region:         {region}",
        "Bedrock API key:    "
        + ("set (hidden)" if key_present else "not set")
        + (", sent to the gateway's Bedrock route" if bedrock_via_gateway() else ""),
        f"guardrail:          {guardrail_note}",
        f"model limits:       {settings.model_timeout_seconds:g}s timeout, "
        f"{settings.model_max_tokens} answer tokens",
        f"model call log:     {settings.model_log}  (LOSS_DESK_MODEL_LOG: off / on / verbose)",
        f"=> {verdict}",
        "",
        f"policy search:      keyword always; by meaning {settings.policy_meaning} "
        "(LOSS_DESK_POLICY_MEANING: auto / off)",
        f"policy re-ranking:  {settings.policy_rerank}  (LOSS_DESK_POLICY_RERANK: off / on)",
        f"=> {_policy_verdict(settings)}",
    ]


def _policy_verdict(settings: Settings) -> str:
    meaning = settings.policy_meaning == "auto" and bedrock_setup_problem() is None
    found = (
        "keyword and meaning (Titan), combined" if meaning else "keyword only (Titan not set up)"
    )
    if settings.policy_meaning == "off":
        found = "keyword only (search by meaning turned off)"
    if settings.policy_rerank == "on":
        found += (
            ", then re-ranked by Claude Haiku"
            if gateway_configured()
            else "; re-ranking is on but the gateway is not set up"
        )
    return f"policy search uses {found}"


def main() -> None:
    print("\n".join(describe()))


if __name__ == "__main__":
    main()
