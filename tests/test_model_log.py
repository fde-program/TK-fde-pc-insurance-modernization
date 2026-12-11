"""The opt-in developer log shows each Bedrock call's status, and never any content."""

from __future__ import annotations

import logging

import pytest
from botocore.exceptions import ClientError

from app.config import Settings
from app.modernization import model_log
from app.modernization.claim_assistant import ClaimAssistant
from tests.test_claim_assistant import _ANSWER, _bedrock, _converse_response, _endpoint_error

QUESTION = "When did the wind begin at the garage?"


class _Capture(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lines: list[str] = []

    def emit(self, record):
        self.lines.append(record.getMessage())


@pytest.fixture
def captured():
    handler = _Capture()
    model_log.logger.addHandler(handler)
    yield handler.lines
    model_log.logger.removeHandler(handler)
    model_log.configure_model_log("off")


def _aws_error(code: str, status: int, message: str = "detail from AWS"):
    return ClientError(
        {
            "Error": {"Code": code, "Message": message},
            "ResponseMetadata": {"HTTPStatusCode": status, "RequestId": "req-123"},
        },
        "Converse",
    )


def _ask(app, answerer):
    assistant = ClaimAssistant(app.state.repositories, mode="bedrock", answerer=answerer)
    return assistant.ask("JVM-CL-260014", QUESTION)


@pytest.mark.parametrize(
    ("code", "status"),
    [
        ("ThrottlingException", 429),
        ("AccessDeniedException", 403),
        ("ResourceNotFoundException", 404),
        ("ValidationException", 400),
    ],
)
def test_failed_calls_log_http_status_and_error_code(app, captured, code, status):
    model_log.configure_model_log("on")
    answer = _ask(app, _bedrock(error=_aws_error(code, status)))
    log = "\n".join(captured)
    assert f"bedrock call FAILED http={status} code={code}" in log
    assert "request_id=req-123" in log
    assert f"local rules answered: Bedrock returned {code} (HTTP {status})." in log
    assert f"(HTTP {status})" in answer.fallback_reason
    assert "detail from AWS" not in log  # AWS message text only in verbose


def test_verbose_never_logs_aws_error_text_which_can_echo_claim_text(app, captured):
    model_log.configure_model_log("verbose")
    echo = "Malformed input: wind began after 14:00 at the garage"
    _ask(app, _bedrock(error=_aws_error("ValidationException", 400, echo)))
    log = "\n".join(captured)
    assert "code=ValidationException" in log
    assert "wind began" not in log and "Malformed input" not in log


def test_verbose_adds_network_error_detail(app, captured):
    model_log.configure_model_log("verbose")
    _ask(app, _bedrock(error=_endpoint_error()))
    assert "detail=" in "\n".join(captured)


def test_successful_calls_log_status_latency_and_tokens(app, captured):
    model_log.configure_model_log("on")
    response = _converse_response([{"toolUse": {"name": "record_answer", "input": _ANSWER}}])
    response["usage"] = {"inputTokens": 40, "outputTokens": 60, "cacheReadInputTokens": 1900}
    response["ResponseMetadata"] = {"HTTPStatusCode": 200, "RequestId": "req-ok"}
    _ask(app, _bedrock(response))
    log = "\n".join(captured)
    assert "bedrock call OK http=200" in log
    assert "tokens in=40 out=60 cache_read=1900" in log
    assert "model answered: bedrock/us.amazon.nova-lite-v1:0 status=answered" in log


def test_network_errors_log_no_response(app, captured):
    model_log.configure_model_log("on")
    _ask(app, _bedrock(error=_endpoint_error()))
    assert "bedrock call FAILED no-response error=EndpointConnectionError" in "\n".join(captured)


def test_log_never_contains_the_question_or_answer(app, captured):
    model_log.configure_model_log("verbose")
    response = _converse_response([{"toolUse": {"name": "record_answer", "input": _ANSWER}}])
    _ask(app, _bedrock(response))
    log = "\n".join(captured)
    assert "garage" not in log
    assert _ANSWER["answer"] not in log
    assert "JVM-CL-260014" not in log


def test_off_logs_nothing(app, captured):
    model_log.configure_model_log("off")
    _ask(app, _bedrock(error=_aws_error("ThrottlingException", 429)))
    assert captured == []


def test_setting_is_validated(monkeypatch):
    monkeypatch.setenv("LOSS_DESK_MODEL_LOG", "loud")
    with pytest.raises(ValueError, match="LOSS_DESK_MODEL_LOG"):
        Settings.from_env(env_file=None)
    monkeypatch.setenv("LOSS_DESK_MODEL_LOG", "on")
    assert Settings.from_env(env_file=None).model_log == "on"
