"""Show the settings the app will run with, after reading .env. Secrets are never printed.

    uv run python -m scripts.show_config

Run it before a demo to confirm whether the claim assistant will call Amazon Bedrock.
"""

from __future__ import annotations

import os

from app.config import ENV_FILE, Settings, load_env_file
from app.modernization.claim_assistant import (
    NOVA_LITE_MODEL,
    _credentials_configured,
    bedrock_guardrail_from_env,
)


def _secret(name: str) -> str:
    return "set (hidden)" if os.getenv(name) else "not set"


def describe() -> list[str]:
    loaded = load_env_file(ENV_FILE)
    settings = Settings.from_env(env_file=None)
    has_aws = _credentials_configured()
    mode = settings.assistant_mode
    if mode == "off":
        verdict = "assistant panel hidden"
    elif mode == "local":
        verdict = "local rules only; no model calls"
    elif has_aws:
        verdict = "answers come from Amazon Bedrock (local rules if a call fails)"
    elif mode == "bedrock":
        verdict = "will try Bedrock but no AWS credentials are set, so every answer falls back"
    else:
        verdict = "no AWS credentials, so local rules answer"
    guardrail = bedrock_guardrail_from_env()
    region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION") or "not set"
    guardrail_note = (
        f"{guardrail['guardrailIdentifier']} / {guardrail['guardrailVersion']}"
        if guardrail
        else "not used"
    )
    app_url = f"http://{settings.host}:{settings.port}/welcome"
    env_note = f"{ENV_FILE.name} found, {len(loaded)} value(s) loaded"
    if not ENV_FILE.is_file():
        env_note = f"no {ENV_FILE.name} (copy .env.example to .env)"
    return [
        f"settings file:      {env_note}",
        f"app:                {app_url}  (env {settings.environment_name})",
        f"database:           {settings.database_path}",
        f"assistant mode:     {mode}",
        f"model:              {settings.assistant_model or NOVA_LITE_MODEL}",
        f"AWS region:         {region}",
        f"Bedrock API key:    {_secret('AWS_BEARER_TOKEN_BEDROCK')}",
        f"guardrail:          {guardrail_note}",
        f"=> {verdict}",
    ]


def main() -> None:
    print("\n".join(describe()))


if __name__ == "__main__":
    main()
