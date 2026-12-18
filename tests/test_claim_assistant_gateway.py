"""Claude Haiku through the FDE program gateway: request shape, failures and fallbacks.

Every test uses a scripted stand-in for the Anthropic client, so the suite needs no key and
makes no network call. The safety checks (redaction, decision guard, citation and figure
checks) are shared with Bedrock and tested in test_claim_assistant.py; here they are only
re-checked where the gateway path could bypass them.
"""

from __future__ import annotations

import json
import logging
from types import SimpleNamespace
from urllib.parse import urlparse

import anthropic
import httpx2
import pytest

from app.config import Settings
from app.modernization import model_log
from app.modernization.claim_assistant import (
    GATEWAY_MAX_TOKENS,
    GATEWAY_MODEL,
    REASON_BLOCKED,
    REASON_BUSY,
    REASON_DAILY_CAP,
    REASON_DECISION_ADVICE,
    REASON_NO_RESPONSE,
    REASON_REFUSED,
    BedrockAnswerer,
    ClaimAssistant,
    GatewayAnswerer,
    bedrock_request,
    gateway_request,
)
from app.modernization.claim_context import build_claim_packet
from app.modernization.usage import UsageLedger
from tests.test_claim_assistant import _sensitive_values

CLAIM = "JVM-CL-260014"
QUESTION = "When did the wind begin at the garage?"
GOOD_ANSWER = {
    "status": "answered",
    "answer": "The loss statement says the wind began after 14:00 on 2026-10-24.",
    "citations": ["JVM-EV-260042"],
    "uncertainty": "",
}
URL = "https://gateway.example.test/gateway"
_ENV_NAMES = (
    "FDE_GATEWAY_BASE_URL",
    "FDE_GATEWAY_KEY",
    "LOSS_DESK_GATEWAY_MODEL",
    "LOSS_DESK_ASSISTANT",
    "AWS_BEARER_TOKEN_BEDROCK",
    "AWS_ACCESS_KEY_ID",
    "AWS_PROFILE",
    "AWS_REGION",
    "AWS_DEFAULT_REGION",
    "AWS_ENDPOINT_URL",
    "AWS_ENDPOINT_URL_BEDROCK_RUNTIME",
    "LOSS_DESK_BEDROCK_GUARDRAIL_ID",
)


@pytest.fixture
def clean_env(monkeypatch):
    for name in _ENV_NAMES:
        monkeypatch.setenv(name, "placeholder")
        monkeypatch.delenv(name)
    return monkeypatch


def _message(payload=GOOD_ANSWER, *, stop_reason="tool_use", usage=None, blocks=None):
    """A reply shaped like anthropic.types.Message, as far as the answerer reads it."""

    if blocks is None:
        blocks = [SimpleNamespace(type="tool_use", name="record_answer", input=payload)]
    usage = usage or SimpleNamespace(
        input_tokens=40, output_tokens=60, cache_read_input_tokens=0, cache_creation_input_tokens=0
    )
    return SimpleNamespace(
        model="claude-haiku-5-5",
        stop_reason=stop_reason,
        content=blocks,
        usage=usage,
        _request_id="req_test",
    )


def _status_error(status: int, *, headers=None, error_type="api_error", message="echoed input"):
    response = httpx2.Response(
        status,
        headers=headers or {},
        request=httpx2.Request("POST", f"{URL}/v1/messages"),
    )
    body = {"type": "error", "error": {"type": error_type, "message": message}}
    classes = {
        401: anthropic.AuthenticationError,
        403: anthropic.PermissionDeniedError,
        429: anthropic.RateLimitError,
        500: anthropic.InternalServerError,
        529: anthropic.OverloadedError,
    }
    return classes.get(status, anthropic.APIStatusError)(message, response=response, body=body)


class _Messages:
    def __init__(self, script):
        self.script = list(script)
        self.requests: list[dict] = []

    def create(self, **kwargs):
        self.requests.append(kwargs)
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        return step


def _gateway(*script, sleeps=None) -> GatewayAnswerer:
    answerer = GatewayAnswerer(sleep=(sleeps.append if sleeps is not None else lambda _s: None))
    answerer._client = SimpleNamespace(messages=_Messages(script))
    return answerer


def _requests(answerer: GatewayAnswerer) -> list[dict]:
    return answerer._client.messages.requests


def _ask(app, answerer, question=QUESTION, ledger=None):
    assistant = ClaimAssistant(
        app.state.repositories, mode="gateway", answerer=answerer, ledger=ledger
    )
    return assistant.ask(CLAIM, question, actor_id="theo.martin")


def test_request_is_stable_first_with_cache_boundaries_and_a_forced_answer_tool(app):
    packet = build_claim_packet(app.state.repositories, CLAIM)
    request = gateway_request(GATEWAY_MODEL, packet, QUESTION, max_tokens=4000)
    assert request["model"] == "claude-haiku-5-5"
    assert request["thinking"] == {"type": "disabled"}
    assert request["max_tokens"] == GATEWAY_MAX_TOKENS == 1024  # the gateway's ceiling
    assert request["system"][0]["cache_control"] == {"type": "ephemeral"}
    packet_block, question_block = request["messages"][0]["content"]
    assert packet_block["text"].startswith("<claim_packet>")
    assert packet_block["cache_control"] == {"type": "ephemeral"}
    assert question_block == {"type": "text", "text": f"<question>{QUESTION}</question>"}
    assert request["tool_choice"] == {"type": "tool", "name": "record_answer"}
    assert request["tools"][0]["input_schema"]["required"] == [
        "status",
        "answer",
        "citations",
        "uncertainty",
    ]
    # The 1.x SDK no longer takes sampling parameters; sending one would be a TypeError.
    assert not {"temperature", "top_p", "top_k"} & set(request)


def test_gateway_input_never_carries_the_holder_name_address_or_legacy_ref(app):
    answerer = _gateway(_message())
    _ask(app, answerer, "What did Avery Holloway report at the garage?")
    sent = json.dumps(_requests(answerer)[0])
    for value in _sensitive_values(app.state.settings.database_path):
        assert value not in sent, f"{value!r} reached the gateway request"
    assert "AS400" not in sent
    assert "[policyholder]" in sent


def test_an_answer_comes_back_with_its_sources_and_tokens_are_metered(app):
    ledger = UsageLedger()
    usage = SimpleNamespace(
        input_tokens=50, output_tokens=70, cache_read_input_tokens=0, cache_creation_input_tokens=0
    )
    answerer = _gateway(_message(usage=usage))
    result = _ask(app, answerer, ledger=ledger)
    assert result.provider == "fde-gateway"
    assert result.model == "claude-haiku-5-5"
    assert result.ai_not_used_reason is None
    assert [c.source_id for c in result.citations] == ["JVM-EV-260042"]
    request = _requests(answerer)[0]
    assert request["extra_headers"] == {"x-fde-feature": "loss-desk-claim-qa"}
    summary = ledger.summary()
    assert summary["total"]["input_tokens"] == 50
    assert summary["total"]["output_tokens"] == 70
    assert summary["recent_runs"][0]["provider"] == "fde-gateway"
    assert summary["by_actor"]["theo.martin"]["calls"] == 1


def test_the_daily_spend_cap_is_never_retried_and_says_so_plainly(app):
    sleeps: list[float] = []
    cap = _status_error(429, headers={"x-should-retry": "false"}, error_type="rate_limit_error")
    answerer = _gateway(cap, _message(), sleeps=sleeps)
    result = _ask(app, answerer)
    assert len(_requests(answerer)) == 1
    assert sleeps == []
    assert result.provider == "local-rules"
    assert result.ai_not_used_reason == REASON_DAILY_CAP
    assert "daily spend cap" in result.fallback_reason


def test_a_busy_gateway_is_retried_once_after_a_backoff(app):
    sleeps: list[float] = []
    answerer = _gateway(
        _status_error(429, error_type="rate_limit_error"), _message(), sleeps=sleeps
    )
    result = _ask(app, answerer)
    assert len(_requests(answerer)) == 2
    assert len(sleeps) == 1
    assert result.provider == "fde-gateway"


def test_overloaded_twice_falls_back_as_busy(app):
    answerer = _gateway(_status_error(529), _status_error(529))
    result = _ask(app, answerer)
    assert len(_requests(answerer)) == 2
    assert result.ai_not_used_reason == REASON_BUSY


@pytest.mark.parametrize("status", [401, 403])
def test_a_rejected_or_expired_key_is_not_retried_and_echoes_nothing(app, status):
    answerer = _gateway(_status_error(status, error_type="authentication_error"))
    result = _ask(app, answerer)
    assert len(_requests(answerer)) == 1
    assert result.ai_not_used_reason == REASON_REFUSED
    assert f"HTTP {status}" in result.fallback_reason
    assert "echoed input" not in result.fallback_reason


def test_a_timeout_is_not_retried(app):
    timeout = anthropic.APITimeoutError(request=httpx2.Request("POST", f"{URL}/v1/messages"))
    answerer = _gateway(timeout, _message())
    result = _ask(app, answerer)
    assert len(_requests(answerer)) == 1
    assert result.ai_not_used_reason == REASON_NO_RESPONSE


def test_a_reply_that_breaks_the_schema_gets_one_corrected_retry(app):
    broken = dict(GOOD_ANSWER, status="maybe")
    answerer = _gateway(_message(broken), _message())
    result = _ask(app, answerer)
    first, second = _requests(answerer)
    assert len(second["messages"][0]["content"]) == len(first["messages"][0]["content"]) + 1
    assert result.provider == "fde-gateway"
    assert result.usage.calls == 2


def test_an_odd_reply_shape_is_a_handled_fallback_not_a_crash(app):
    answerer = _gateway(
        SimpleNamespace(model=None, stop_reason="end_turn", content=None, usage=None),
        SimpleNamespace(model=None, stop_reason="end_turn", content="nope", usage=None),
    )
    result = _ask(app, answerer)
    assert result.provider == "local-rules"


def test_a_json_text_reply_is_accepted_when_the_tool_was_not_called(app):
    text = SimpleNamespace(type="text", text=json.dumps(GOOD_ANSWER))
    result = _ask(app, _gateway(_message(blocks=[text], stop_reason="end_turn")))
    assert result.provider == "fde-gateway"


def test_a_refusal_falls_back_without_showing_the_reply(app):
    refused = _message(blocks=[SimpleNamespace(type="text", text="I can't help.")])
    refused.stop_reason = "refusal"
    result = _ask(app, _gateway(refused))
    assert result.ai_not_used_reason == REASON_BLOCKED
    assert "can't help" not in result.answer


def test_decision_advice_from_the_gateway_is_never_shown(app):
    advice = dict(GOOD_ANSWER, answer="The record supports it, so the claim should be paid.")
    result = _ask(app, _gateway(_message(advice)))
    assert result.ai_not_used_reason == REASON_DECISION_ADVICE
    assert "should be paid" not in result.answer


def test_auto_prefers_the_gateway_even_when_the_same_key_is_in_the_bedrock_variable(app, clean_env):
    clean_env.setenv("FDE_GATEWAY_BASE_URL", URL)
    clean_env.setenv("FDE_GATEWAY_KEY", "test-only-not-a-real-key")
    clean_env.setenv("AWS_BEARER_TOKEN_BEDROCK", "test-only-not-a-real-key")
    primary, reason = ClaimAssistant(app.state.repositories, mode="auto")._primary()
    assert reason is None
    assert isinstance(primary, GatewayAnswerer)
    assert primary.model == GATEWAY_MODEL


def test_auto_uses_bedrock_when_only_aws_credentials_are_set(app, clean_env):
    clean_env.setenv("AWS_BEARER_TOKEN_BEDROCK", "test-only-not-a-real-key")
    primary, _reason = ClaimAssistant(app.state.repositories, mode="auto")._primary()
    assert isinstance(primary, BedrockAnswerer)


def test_auto_with_no_key_at_all_answers_from_local_rules(app, clean_env):
    result = ClaimAssistant(app.state.repositories, mode="auto").ask(CLAIM, QUESTION)
    assert result.provider == "local-rules"
    assert "FDE gateway key" in result.fallback_reason


def test_each_provider_keeps_its_own_model_setting(app, clean_env):
    clean_env.setenv("FDE_GATEWAY_BASE_URL", URL)
    clean_env.setenv("FDE_GATEWAY_KEY", "test-only-not-a-real-key")
    assistant = ClaimAssistant(
        app.state.repositories,
        mode="auto",
        model="us.amazon.nova-pro-v1:0",
        gateway_model="claude-haiku-test-model",
    )
    primary, _reason = assistant._primary()
    assert primary.model == "claude-haiku-test-model"


def test_the_client_points_at_the_gateway_and_does_not_retry_on_its_own(clean_env):
    clean_env.setenv("FDE_GATEWAY_BASE_URL", URL)
    clean_env.setenv("FDE_GATEWAY_KEY", "test-only-not-a-real-key")
    client = GatewayAnswerer()._get_client()
    assert str(client.base_url).rstrip("/") == URL
    assert client.max_retries == 0


def test_a_missing_gateway_key_is_a_handled_fallback(app, clean_env):
    result = ClaimAssistant(app.state.repositories, mode="gateway").ask(CLAIM, QUESTION)
    assert result.provider == "local-rules"
    assert "FDE_GATEWAY_KEY" in result.fallback_reason


def test_gateway_mode_without_a_key_fails_at_boot(clean_env):
    clean_env.setenv("LOSS_DESK_ASSISTANT", "gateway")
    clean_env.setenv("FDE_GATEWAY_BASE_URL", URL)
    with pytest.raises(ValueError, match="FDE_GATEWAY_KEY"):
        Settings.from_env(env_file=None)


def test_settings_read_the_gateway_mode_and_model(clean_env):
    clean_env.setenv("LOSS_DESK_ASSISTANT", "gateway")
    clean_env.setenv("FDE_GATEWAY_BASE_URL", URL)
    clean_env.setenv("FDE_GATEWAY_KEY", "test-only-not-a-real-key")
    clean_env.setenv("LOSS_DESK_GATEWAY_MODEL", "claude-haiku-test-model")
    settings = Settings.from_env(env_file=None)
    assert settings.assistant_mode == "gateway"
    assert settings.gateway_model == "claude-haiku-test-model"
    assert Settings().gateway_model == ""


def test_show_config_reports_the_gateway_key_only_as_present(clean_env):
    from scripts.show_config import describe

    fake_key = "test-only-not-a-real-key-456"
    clean_env.setenv("FDE_GATEWAY_BASE_URL", URL)
    clean_env.setenv("FDE_GATEWAY_KEY", fake_key)
    output = "\n".join(describe(env_file=None))
    assert fake_key not in output
    assert "gateway key:        set (hidden)" in output
    assert "Claude Haiku via the FDE gateway" in output


class _Capture(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lines: list[str] = []

    def emit(self, record):
        self.lines.append(record.getMessage())


def test_the_model_log_shows_status_and_tokens_but_never_content(app):
    handler = _Capture()
    model_log.logger.addHandler(handler)
    model_log.configure_model_log("on")
    try:
        _ask(app, _gateway(_status_error(429, error_type="rate_limit_error"), _message()))
    finally:
        model_log.logger.removeHandler(handler)
        model_log.configure_model_log("off")
    log = "\n".join(handler.lines)
    assert "gateway call FAILED http=429 type=rate_limit_error" in log
    assert "gateway call OK http=200" in log
    assert "tokens in=40 out=60" in log
    for secret in (QUESTION, "wind began after 14:00", "echoed input", "garage"):
        assert secret not in log


# --- Nova Lite through the gateway's Bedrock route ------------------------------------------

FAKE_GATEWAY_KEY = "fdeg_" + "test-only-not-a-real-key"


def _nova_via_gateway(clean_env, response):
    from tests.test_claim_assistant import _FakeBedrockRuntime

    clean_env.setenv("FDE_GATEWAY_BASE_URL", URL)
    clean_env.setenv("AWS_BEARER_TOKEN_BEDROCK", FAKE_GATEWAY_KEY)
    answerer = BedrockAnswerer(sleep=lambda _s: None)
    answerer._client = _FakeBedrockRuntime(response)
    return answerer


def test_bedrock_request_can_leave_out_cache_points_and_keep_the_order(app):
    packet = build_claim_packet(app.state.repositories, CLAIM)
    request = bedrock_request("us.amazon.nova-lite-v1:0", packet, QUESTION, cache_points=False)
    assert "cachePoint" not in json.dumps(request)
    assert [list(block) for block in request["messages"][0]["content"]] == [["text"], ["text"]]
    assert request["messages"][0]["content"][1]["text"] == f"<question>{QUESTION}</question>"


def test_a_gateway_key_in_the_bedrock_variable_sends_nova_to_the_gateway(app, clean_env):
    from tests.test_claim_assistant import _ANSWER, _converse_response

    clean_env.setenv("LOSS_DESK_BEDROCK_GUARDRAIL_ID", "gr-test")
    answerer = _nova_via_gateway(
        clean_env,
        _converse_response([{"toolUse": {"name": "record_answer", "input": _ANSWER}}]),
    )
    assert answerer.via_gateway
    result = ClaimAssistant(app.state.repositories, mode="bedrock", answerer=answerer).ask(
        CLAIM, QUESTION
    )
    assert result.provider == "bedrock"
    sent = answerer._client.kwargs
    assert "cachePoint" not in json.dumps(sent)  # the gateway route rejects cache points
    assert "guardrailConfig" not in sent  # and takes no guardrail config
    assert sent["toolConfig"]["toolChoice"] == {"any": {}}


def test_the_gateway_bedrock_client_uses_the_bedrock_path_and_a_default_region(clean_env):
    clean_env.setenv("FDE_GATEWAY_BASE_URL", URL)
    clean_env.setenv("AWS_BEARER_TOKEN_BEDROCK", FAKE_GATEWAY_KEY)
    client = BedrockAnswerer()._get_client()
    assert client.meta.endpoint_url == f"{URL}/bedrock"
    assert client.meta.region_name == "us-east-1"


def test_a_real_amazon_key_still_goes_to_amazon_with_cache_points(app, clean_env):
    clean_env.setenv("FDE_GATEWAY_BASE_URL", URL)
    clean_env.setenv("AWS_BEARER_TOKEN_BEDROCK", "test-only-not-a-real-key")
    clean_env.setenv("AWS_REGION", "us-west-2")
    answerer = BedrockAnswerer()
    assert not answerer.via_gateway
    endpoint = urlparse(answerer._get_client().meta.endpoint_url)
    assert endpoint.scheme == "https"
    assert endpoint.hostname == "bedrock-runtime.us-west-2.amazonaws.com"


def test_bedrock_mode_with_a_gateway_key_but_no_gateway_address_fails_at_boot(clean_env):
    clean_env.setenv("LOSS_DESK_ASSISTANT", "bedrock")
    clean_env.setenv("AWS_BEARER_TOKEN_BEDROCK", FAKE_GATEWAY_KEY)
    clean_env.setenv("AWS_REGION", "us-west-2")
    with pytest.raises(ValueError, match="FDE_GATEWAY_BASE_URL"):
        Settings.from_env(env_file=None)


def test_bedrock_mode_through_the_gateway_needs_no_region(clean_env):
    clean_env.setenv("LOSS_DESK_ASSISTANT", "bedrock")
    clean_env.setenv("AWS_BEARER_TOKEN_BEDROCK", FAKE_GATEWAY_KEY)
    clean_env.setenv("FDE_GATEWAY_BASE_URL", URL)
    assert Settings.from_env(env_file=None).assistant_mode == "bedrock"


def test_show_config_says_nova_goes_through_the_gateway(clean_env):
    from scripts.show_config import describe

    clean_env.setenv("LOSS_DESK_ASSISTANT", "bedrock")
    clean_env.setenv("AWS_BEARER_TOKEN_BEDROCK", FAKE_GATEWAY_KEY)
    clean_env.setenv("FDE_GATEWAY_BASE_URL", URL)
    output = "\n".join(describe(env_file=None))
    assert FAKE_GATEWAY_KEY not in output
    assert "Nova Lite via the FDE gateway's Bedrock route" in output
