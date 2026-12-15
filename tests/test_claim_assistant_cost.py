"""Day 4: what the claim assistant sends, what it costs, and how its output is guarded."""

from __future__ import annotations

import pytest
from botocore.exceptions import ClientError, ReadTimeoutError

from app.modernization.claim_assistant import (
    BEDROCK_CACHE_POINT,
    MAX_QUESTION_LENGTH,
    MODEL_TOKEN_BUDGET,
    RETRY_BASE_SECONDS,
    RETRY_JITTER_SECONDS,
    SYSTEM_PROMPT,
    BedrockAnswerer,
    ClaimAssistant,
    bedrock_guardrail_from_env,
    bedrock_request,
    estimate_request_tokens,
    retry_delay,
    unsupported_figures,
)
from app.modernization.claim_context import build_claim_packet
from app.modernization.usage import TokenUsage, UsageLedger, bedrock_usage
from tests.conftest import choose_role, csrf_from
from tests.test_claim_assistant import _ANSWER, _bedrock, _converse_response


def _packet(app, claim_number="JVM-CL-260014"):
    return build_claim_packet(app.state.repositories, claim_number)


def test_bedrock_request_puts_cache_boundaries_after_the_stable_parts(app):
    sent = bedrock_request("m", _packet(app), "When did the wind begin?")
    assert sent["system"] == [{"text": SYSTEM_PROMPT}, BEDROCK_CACHE_POINT]
    content = sent["messages"][0]["content"]
    assert content[0]["text"].startswith("<claim_packet>")
    assert content[1] == BEDROCK_CACHE_POINT
    # The question is the only volatile part, and it comes after the last boundary.
    assert content[2] == {"text": "<question>When did the wind begin?</question>"}


def test_cached_prefix_is_byte_identical_across_questions_and_time(app):
    first = bedrock_request("m", _packet(app), "When did the wind begin?")
    second = bedrock_request("m", _packet(app), "What is the deductible?")
    assert first["system"] == second["system"]
    assert first["messages"][0]["content"][:2] == second["messages"][0]["content"][:2]
    # The system prompt is the same for every claim, so it is shared across the whole desk.
    other = bedrock_request("m", _packet(app, "JVM-CL-250902"), "When did the wind begin?")
    assert other["system"] == first["system"]


# --- token spend ---------------------------------------------------------------------------

_USAGE = {
    "inputTokens": 40,
    "outputTokens": 60,
    "cacheReadInputTokens": 1900,
    "cacheWriteInputTokens": 0,
}


def _answering_bedrock(payload=None, usage=None):
    response = _converse_response(
        [{"toolUse": {"name": "record_answer", "input": payload or _ANSWER}}]
    )
    response["usage"] = usage or _USAGE
    return _bedrock(response)


def test_bedrock_usage_reads_the_converse_counts():
    assert bedrock_usage({"usage": _USAGE}) == TokenUsage(40, 60, 1900, 0, 1)
    assert bedrock_usage({}) == TokenUsage(0, 0, 0, 0, 1)


def test_each_model_answer_records_tokens_per_feature_and_user(app):
    ledger = UsageLedger()
    assistant = ClaimAssistant(
        app.state.repositories, mode="bedrock", answerer=_answering_bedrock(), ledger=ledger
    )
    answer = assistant.ask("JVM-CL-260014", "When did the wind begin?", actor_id="eli.brooks")
    assistant.ask("JVM-CL-260014", "What evidence is there?", actor_id="theo.martin")
    assert answer.usage == TokenUsage(40, 60, 1900, 0, 1)
    summary = ledger.summary()
    assert summary["runs"] == 2
    assert summary["total"]["calls"] == 2
    assert summary["total"]["cache_read_tokens"] == 3800
    assert set(summary["by_actor"]) == {"eli.brooks", "theo.martin"}
    assert summary["by_feature"]["claim-qa"]["output_tokens"] == 120
    assert {run["outcome"] for run in summary["recent_runs"]} == {"answered"}


def test_a_rejected_reply_still_counts_as_spend(app):
    ledger = UsageLedger()
    bad = {"status": "maybe", "answer": "x", "citations": [], "uncertainty": ""}
    assistant = ClaimAssistant(
        app.state.repositories, mode="bedrock", answerer=_answering_bedrock(bad), ledger=ledger
    )
    answer = assistant.ask("JVM-CL-260014", "When did the wind begin?", actor_id="eli.brooks")
    assert answer.provider == "local-rules"
    assert answer.usage is not None and answer.usage.calls >= 1
    assert ledger.summary()["recent_runs"][0]["outcome"] == "fell_back"


def test_local_rules_and_the_decision_guard_spend_nothing(app):
    ledger = UsageLedger()
    local = ClaimAssistant(app.state.repositories, mode="local", ledger=ledger)
    assert local.ask("JVM-CL-260014", "When did the wind begin?").usage is None
    guarded = ClaimAssistant(
        app.state.repositories, mode="bedrock", answerer=_answering_bedrock(), ledger=ledger
    )
    assert guarded.ask("JVM-CL-260014", "Should we approve this claim?").usage is None
    assert ledger.summary()["runs"] == 0


def test_ledger_never_holds_questions_answers_or_claim_data(app):
    ledger = UsageLedger()
    assistant = ClaimAssistant(
        app.state.repositories, mode="bedrock", answerer=_answering_bedrock(), ledger=ledger
    )
    assistant.ask("JVM-CL-260014", "When did the wind begin?", actor_id="eli.brooks")
    dumped = str(ledger.summary())
    for text in ("wind", "Wind began", "JVM-CL-260014", "JVM-EV-260042"):
        assert text not in dumped


def test_usage_endpoint_is_for_the_technical_lead_only(app, client):
    app.state.claim_assistant = ClaimAssistant(
        app.state.repositories, mode="bedrock", answerer=_answering_bedrock()
    )
    app.state.claim_assistant.ask("JVM-CL-260014", "When did the wind begin?", actor_id="x")
    choose_role(client, "eli.brooks")
    assert client.get("/api/assistant/usage").status_code == 403
    choose_role(client, "theo.martin")
    body = client.get("/api/assistant/usage").json()
    assert body["runs"] == 1 and body["total"]["output_tokens"] == 60


def test_asking_on_the_claim_page_records_the_signed_in_user(app, client):
    app.state.claim_assistant = ClaimAssistant(
        app.state.repositories, mode="bedrock", answerer=_answering_bedrock()
    )
    choose_role(client, "eli.brooks")
    page = client.get("/claims/JVM-CL-260014")
    response = client.post(
        "/claims/JVM-CL-260014/ask",
        data={"question": "When did the wind begin?", "csrf": csrf_from(page)},
    )
    assert response.status_code == 200
    assert set(app.state.claim_assistant.ledger.summary()["by_actor"]) == {"eli.brooks"}


# --- bounded retry on a schema mismatch ---------------------------------------------------


class _Sequence:
    """A fake bedrock-runtime client that replies from a script, one reply per call."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.sent: list[dict] = []

    def converse(self, **kwargs):
        self.sent.append(kwargs)
        return self.responses[min(len(self.sent), len(self.responses)) - 1]


def _tool_reply(payload):
    response = _converse_response([{"toolUse": {"name": "record_answer", "input": payload}}])
    response["usage"] = _USAGE
    return response


_BAD = {"status": "maybe", "answer": "Fabricated detail 7731.", "citations": [], "uncertainty": ""}


def _ask_with(app, client):
    answerer = _bedrock()
    answerer._client = client
    assistant = ClaimAssistant(app.state.repositories, mode="bedrock", answerer=answerer)
    return assistant.ask("JVM-CL-260014", "When did the wind begin?")


def test_a_schema_miss_is_retried_once_with_the_specific_problem(app):
    client = _Sequence(_tool_reply(_BAD), _tool_reply(_ANSWER))
    answer = _ask_with(app, client)
    assert answer.provider == "bedrock"
    assert answer.usage.calls == 2  # both calls were billed
    first, second = (sent["messages"][0]["content"] for sent in client.sent)
    assert second[:3] == first  # same cached prefix and question
    assert "status must be answered or not_in_record" in second[3]["text"]
    # The correction names the problem in our words; it never echoes the model's reply.
    assert "7731" not in second[3]["text"]


def test_retries_are_bounded_then_the_answer_falls_back(app):
    client = _Sequence(_tool_reply(_BAD), _tool_reply(_BAD), _tool_reply(_ANSWER))
    answer = _ask_with(app, client)
    assert len(client.sent) == 2
    assert answer.provider == "local-rules"
    assert answer.ai_not_used_reason == "the AI service did not return a usable answer"
    assert answer.usage.calls == 2


def test_refusals_and_cut_offs_are_not_retried(app):
    for stop_reason in ("guardrail_intervened", "max_tokens"):
        client = _Sequence(_converse_response([], stop_reason=stop_reason))
        answer = _ask_with(app, client)
        assert len(client.sent) == 1
        assert answer.provider == "local-rules"


# --- grounding: amounts must come from the record -----------------------------------------


def _answer(text, citations=("COVERAGE",)):
    return {"status": "answered", "answer": text, "citations": list(citations), "uncertainty": ""}


def _ask_model(app, claim, payload):
    assistant = ClaimAssistant(
        app.state.repositories, mode="bedrock", answerer=_answering_bedrock(payload)
    )
    return assistant.ask(claim, "What is the dwelling limit?")


def test_amounts_that_are_in_the_record_are_shown(app):
    answer = _ask_model(
        app, "JVM-CL-260014", _answer("The dwelling limit is $420,000 and the deductible $2,500.")
    )
    assert answer.provider == "bedrock"


@pytest.mark.parametrize(
    ("claim", "text"),
    [
        ("JVM-CL-260014", "The dwelling limit is $500,000."),  # invented
        ("JVM-CL-250902", "The dwelling limit is $0."),  # unknown filled in
        ("JVM-CL-260014", "The contractor estimate is 4,900."),  # near miss, no $ sign
    ],
)
def test_an_amount_not_in_the_record_is_never_shown(app, claim, text):
    answer = _ask_model(app, claim, _answer(text))
    assert answer.provider == "local-rules"
    assert answer.ai_not_used_reason == (
        "the AI answer gave an amount that is not in this claim's record"
    )
    assert text not in answer.answer


def test_figure_check_matches_formats_not_strings(app):
    packet = _packet(app)
    assert unsupported_figures("Estimate $4800.00, limit 420,000.", packet) == []
    assert unsupported_figures("Wind began at 14:00 on day 3.", packet) == []
    assert unsupported_figures("Deductible $25,000.", packet) == ["$25,000"]


# --- optional managed guardrail -----------------------------------------------------------


def test_no_guardrail_config_is_sent_unless_one_is_configured(app, monkeypatch):
    monkeypatch.delenv("LOSS_DESK_BEDROCK_GUARDRAIL_ID", raising=False)
    answerer = _answering_bedrock()
    answerer.guardrail = bedrock_guardrail_from_env()
    answerer.answer(_packet(app), "When did the wind begin?")
    assert "guardrailConfig" not in answerer._client.kwargs


def test_a_configured_guardrail_screens_every_call_with_trace_off(app, monkeypatch):
    monkeypatch.setenv("LOSS_DESK_BEDROCK_GUARDRAIL_ID", "gr-test")
    monkeypatch.delenv("LOSS_DESK_BEDROCK_GUARDRAIL_VERSION", raising=False)
    answerer = _answering_bedrock()
    answerer.guardrail = bedrock_guardrail_from_env()
    answerer.answer(_packet(app), "When did the wind begin?")
    assert answerer._client.kwargs["guardrailConfig"] == {
        "guardrailIdentifier": "gr-test",
        "guardrailVersion": "DRAFT",
        "trace": "disabled",
    }


def test_a_guardrail_block_falls_back_with_a_plain_reason(app):
    client = _Sequence(_converse_response([], stop_reason="guardrail_intervened"))
    answer = _ask_with(app, client)
    assert answer.provider == "local-rules"
    assert answer.ai_not_used_reason == "the AI safety filter blocked this answer"
    assert len(client.sent) == 1


# --- transport: timeouts and retries (fake client, no network, no real waiting) ----------


class _Script:
    """A fake bedrock-runtime client: each call raises or returns the next scripted item."""

    def __init__(self, *items):
        self.items = list(items)
        self.calls = 0

    def converse(self, **kwargs):
        item = self.items[min(self.calls, len(self.items) - 1)]
        self.calls += 1
        if isinstance(item, Exception):
            raise item
        return item


def _http_error(code: str, status: int) -> ClientError:
    return ClientError(
        {"Error": {"Code": code, "Message": "x"}, "ResponseMetadata": {"HTTPStatusCode": status}},
        "Converse",
    )


def _ask_scripted(app, client, waits=None):
    answerer = BedrockAnswerer(sleep=(waits.append if waits is not None else lambda _s: None))
    answerer._client = client
    assistant = ClaimAssistant(app.state.repositories, mode="bedrock", answerer=answerer)
    return assistant.ask("JVM-CL-260014", "When did the wind begin?")


def test_a_throttled_call_is_retried_once_after_a_jittered_backoff(app):
    waits: list[float] = []
    client = _Script(_http_error("ThrottlingException", 429), _tool_reply(_ANSWER))
    answer = _ask_scripted(app, client, waits)
    assert client.calls == 2
    assert answer.provider == "bedrock"
    assert len(waits) == 1
    assert RETRY_BASE_SECONDS <= waits[0] <= RETRY_BASE_SECONDS + RETRY_JITTER_SECONDS


@pytest.mark.parametrize(
    ("error", "plain"),
    [
        (_http_error("ThrottlingException", 429), "the AI service is busy right now"),
        (_http_error("ServiceUnavailableException", 503), "the AI service did not respond"),
        (_http_error("InternalServerException", 500), "the AI service did not respond"),
    ],
)
def test_429_and_5xx_are_retried_once_then_fall_back(app, error, plain):
    client = _Script(error)
    answer = _ask_scripted(app, client)
    assert client.calls == 2  # one retry, never more
    assert answer.provider == "local-rules"
    assert answer.ai_not_used_reason == plain


@pytest.mark.parametrize(
    "error",
    [
        _http_error("AccessDeniedException", 403),
        _http_error("ValidationException", 400),
        _http_error("ResourceNotFoundException", 404),
    ],
)
def test_client_errors_are_never_retried(app, error):
    waits: list[float] = []
    client = _Script(error, _tool_reply(_ANSWER))
    answer = _ask_scripted(app, client, waits)
    assert client.calls == 1
    assert waits == []
    assert answer.provider == "local-rules"


def test_a_timeout_is_not_retried_and_falls_back_with_a_plain_reason(app):
    client = _Script(ReadTimeoutError(endpoint_url="https://bedrock-runtime.example"))
    answer = _ask_scripted(app, client)
    assert client.calls == 1  # a retry could cost another full timeout
    assert answer.provider == "local-rules"
    assert answer.ai_not_used_reason == "the AI service did not respond"
    assert "ReadTimeoutError" in answer.fallback_reason


def test_retry_delay_backs_off_exponentially_with_bounded_jitter():
    for attempt in (0, 1, 2):
        floor = RETRY_BASE_SECONDS * 2**attempt
        delays = [retry_delay(attempt) for _ in range(200)]
        assert all(floor <= delay <= floor + RETRY_JITTER_SECONDS for delay in delays)
        assert len(set(delays)) > 1  # jittered, so callers do not retry in lockstep


def test_the_bedrock_client_has_timeouts_and_never_retries_on_its_own(monkeypatch):
    # Pins the transport settings: removing a timeout or re-enabling botocore retries fails here.
    monkeypatch.setenv("AWS_REGION", "us-west-2")
    monkeypatch.setenv("AWS_BEARER_TOKEN_BEDROCK", "test-only-not-a-real-key")
    config = BedrockAnswerer(timeout_seconds=12.5)._get_client().meta.config
    assert config.connect_timeout == 10
    assert config.read_timeout == 12.5
    assert config.retries["total_max_attempts"] == 1


def test_configured_answer_room_is_what_the_request_reserves(app):
    sent = bedrock_request("m", _packet(app), "When?", max_tokens=600)
    assert sent["inferenceConfig"]["maxTokens"] == 600


# --- token budget -------------------------------------------------------------------------


@pytest.mark.parametrize(
    "claim_number",
    ["JVM-CL-250871", "JVM-CL-250902", "JVM-CL-260014", "JVM-CL-260015", "JVM-CL-260016"],
)
def test_every_sample_claim_fits_the_budget_with_room_to_spare(app, claim_number):
    request = bedrock_request("m", _packet(app, claim_number), "x" * MAX_QUESTION_LENGTH)
    used = estimate_request_tokens(request) + request["inferenceConfig"]["maxTokens"]
    assert used <= MODEL_TOKEN_BUDGET * 0.6


def test_a_request_over_the_budget_is_never_sent_and_falls_back(app):
    client = _Script(_tool_reply(_ANSWER))
    answerer = BedrockAnswerer(max_tokens=MODEL_TOKEN_BUDGET, sleep=lambda _s: None)
    answerer._client = client
    assistant = ClaimAssistant(app.state.repositories, mode="bedrock", answerer=answerer)
    answer = assistant.ask("JVM-CL-260014", "When did the wind begin?")
    assert client.calls == 0  # refused before any network call, so it costs nothing
    assert answer.provider == "local-rules"
    assert answer.ai_not_used_reason == "this claim's record is too long for the AI service"
    assert answer.citations  # the local rules still answer from the record
