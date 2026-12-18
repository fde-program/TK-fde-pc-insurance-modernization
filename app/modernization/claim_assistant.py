"""Read-only claim question answering for the Week 1 proof of concept.

``ClaimAssistant.ask`` answers one question about one claim from the redacted packet built by
``app.modernization.claim_context``. It never writes to the database, never changes claim state
and never recommends an approval or denial; those stay with the adjuster.

Three answerers share one contract:

- ``GatewayAnswerer`` calls Claude Haiku through the FDE program model gateway (Anthropic
  Messages API, learner's own key), forcing a structured answer through a single tool.
- ``BedrockAnswerer`` calls a model on Amazon Bedrock through the Converse API (default
  Amazon Nova Lite), forcing a structured answer through a single tool.
- ``LocalAnswerer`` is a deterministic, rule-based fallback that needs no network or key.

Every answer carries the source ids it relies on. Citations are checked against the packet and
any id the packet does not contain is dropped; an answer left with no valid citation is marked
unsupported. Nothing here logs questions, packets or answers.
"""

from __future__ import annotations

import json
import math
import os
import random
import re
import time
import uuid
from dataclasses import dataclass, field, replace
from decimal import Decimal, InvalidOperation
from typing import Protocol

from app.config import (
    BEDROCK_CREDENTIAL_VARS,
    DEFAULT_MODEL_MAX_TOKENS,
    DEFAULT_MODEL_TIMEOUT_SECONDS,
    GATEWAY_BEDROCK_REGION,
    GATEWAY_KEY_VAR,
    GATEWAY_URL_VAR,
    bedrock_via_gateway,
    gateway_bedrock_endpoint,
    gateway_configured,
)
from app.modernization import model_log
from app.modernization.claim_context import ClaimPacket, Source, build_claim_packet
from app.modernization.policy_search import DisplayLine, PolicySearch, display_lines
from app.modernization.prompts import CORRECTION_TEMPLATE, PROMPT_VERSION, SYSTEM_PROMPT
from app.modernization.usage import (
    TokenUsage,
    UsageLedger,
    UsageRecord,
    bedrock_usage,
    gateway_usage,
)
from app.repositories import Repositories

NOVA_LITE_MODEL = "us.amazon.nova-lite-v1:0"
# The FDE gateway serves one model. Its doc (docs/model-access.md on the program repo) still
# says claude-haiku-4-5, but the live gateway answers 400 for anything but claude-haiku-5-5.
GATEWAY_MODEL = "claude-haiku-5-5"
# The gateway refuses max_tokens above 1024, so the answer room is capped there.
GATEWAY_MAX_TOKENS = 1024
# Groups this feature's requests in the program's gateway traces. A fixed tag, never user data.
GATEWAY_FEATURE_HEADER = "x-fde-feature"
GATEWAY_FEATURE_TAG = "loss-desk-claim-qa"
GATEWAY_PROVIDER = "fde-gateway"
MAX_QUESTION_LENGTH = 500
# Token budget for one model call: the estimated request (system prompt, answer tool, claim
# packet, question) plus the room reserved for the answer (maxTokens) must fit. A claim whose
# record would overflow it is answered by the local rules instead of being cut or sent anyway.
# Today's largest sample claim, with a full-length question, uses about 55% of it.
MODEL_TOKEN_BUDGET = 8000
# Characters per token for the estimate. Real English text runs near 4; 3 errs on the safe side.
CHARS_PER_TOKEN_ESTIMATE = 3
# auto: the FDE gateway when its key is set, else Bedrock when AWS credentials exist, else
# local rules. gateway / bedrock: always try that provider.
MODES = ("auto", "gateway", "bedrock", "local", "off")

DECISION_REQUEST_RE = re.compile(
    r"\b(should|recommend\w*|advise|ought|would you|can we|do we|is it ok to)\b.{0,60}"
    r"\b(approv\w*|deny|denied|denial|pay|payout|settle\w*|reject\w*|accept\w*)\b"
    r"|\b(approve|deny|reject|pay out|settle)\s+(it|this|the claim|claim)\b"
    # Payment advice ("should this be paid?", "do you recommend payment?"). Only after an
    # advice word, so "can we see the payment history?" is still answered.
    r"|\b(should|recommend\w*|advise|ought)\b.{0,60}\b(paid|payments?|payable)\b",
    re.IGNORECASE,
)

# The same rule applied to what the model wrote: an answer that advises approving, denying,
# paying or settling is never shown. Facts about a decision already made ("the claim was
# approved on 3 March", "the adjuster denied it") do not match: only advice wording does.
DECISION_ADVICE_RE = re.compile(
    r"\b(recommend\w*|suggest\w*|advis\w*|propose\w*)\b.{0,40}"
    r"\b(approv\w*|deny\w*|denial|reject\w*|pay(ing|ment|out)?|settl\w*)\b"
    r"|\b(should|ought to|must|needs? to)\s+(now\s+)?(be\s+)?"
    r"(approved|denied|rejected|paid|settled|approve|deny|reject|pay|settle)\b"
    r"|^\s*(approve|deny|reject|pay|settle)\b"
    r"|\b(approve|deny|reject|pay out|settle)\s+(it|this claim|the claim)\b",
    re.IGNORECASE | re.MULTILINE,
)


def gives_decision_advice(text: str) -> bool:
    """True when model text advises a claim decision, which the page must never show."""

    return bool(DECISION_ADVICE_RE.search(text))


ANSWER_STATUSES = ("answered", "not_in_record")

# The output contract. Written before the prompt: the enum gives the model a sanctioned honest
# miss, and every field is required so it must commit. Replies are validated against it in code.
ANSWER_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {
            "type": "string",
            "enum": list(ANSWER_STATUSES),
            "description": "answered if the packet answers the question, else not_in_record.",
        },
        "answer": {"type": "string", "description": "Two to five plain sentences."},
        "citations": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Ids of the packet sources that support the answer.",
        },
        "uncertainty": {
            "type": "string",
            "description": "What limits the answer, or an empty string.",
        },
    },
    "required": ["status", "answer", "citations", "uncertainty"],
    "additionalProperties": False,
}


@dataclass(frozen=True, slots=True)
class RawAnswer:
    answer: str
    citations: tuple[str, ...]
    uncertainty: str
    provider: str
    model: str
    status: str = "answered"
    # Tokens the model calls behind this answer consumed; None for the local rules.
    usage: TokenUsage | None = None


@dataclass(frozen=True, slots=True)
class Citation:
    source_id: str
    kind: str
    title: str
    href: str | None
    # Policy passages only (W2-08): what the page opens in place, word for word.
    text: str = ""
    document_id: str = ""
    edition: str = ""
    in_force: str = ""

    @property
    def opens_passage(self) -> bool:
        return bool(self.text and self.document_id)

    @property
    def lines(self) -> tuple[DisplayLine, ...]:
        """The passage as the policy search panel shows it, every word kept, nothing marked."""

        return display_lines(self.text, frozenset())


@dataclass(frozen=True, slots=True)
class ClaimAnswer:
    claim_number: str
    question: str
    answer: str
    citations: tuple[Citation, ...]
    uncertainty: str
    caveats: tuple[str, ...]
    provider: str
    model: str
    fallback_reason: str | None = None
    declined_decision: bool = False
    dropped_citations: tuple[str, ...] = field(default_factory=tuple)
    question_redacted: bool = False
    # Set whenever the built-in rules answered instead of the AI model (W1-03).
    ai_not_used_reason: str | None = None
    # The prompt template version behind a model answer; None when no model was asked.
    prompt_version: str | None = None
    # "answered", or "not_in_record" when the record honestly does not answer the question.
    status: str = "answered"
    # Tokens spent on model calls for this question, including a call whose reply was rejected.
    usage: TokenUsage | None = None

    @property
    def grounded(self) -> bool:
        return bool(self.citations) or self.declined_decision or self.status == "not_in_record"


class Answerer(Protocol):
    def answer(self, packet: ClaimPacket, question: str) -> RawAnswer: ...


# Plain-words reasons shown to supervisors when the AI model was not used (W1-03). The
# technical reason stays in ``fallback_reason`` for the footer and the transcript.
REASON_TURNED_OFF = "the AI service is turned off on this server"
REASON_NOT_SET_UP = "the AI service is not set up on this server"
REASON_NO_RESPONSE = "the AI service did not respond"
REASON_REFUSED = "the AI service refused the request"
REASON_BUSY = "the AI service is busy right now"
REASON_UNUSABLE = "the AI service did not return a usable answer"
REASON_BLOCKED = "the AI safety filter blocked this answer"
REASON_UNSUPPORTED_FIGURE = "the AI answer gave an amount that is not in this claim's record"
REASON_TOO_LARGE = "this claim's record is too long for the AI service"
REASON_DECISION_ADVICE = "the AI answer gave approve or deny advice, which is never shown"
REASON_DAILY_CAP = "today's AI allowance has been used up; it resets tomorrow"

_BEDROCK_BUSY_CODES = frozenset(
    {"ThrottlingException", "ServiceQuotaExceededException", "TooManyRequestsException"}
)
_BEDROCK_DOWN_CODES = frozenset(
    {
        "InternalServerException",
        "ServiceUnavailableException",
        "ModelNotReadyException",
        "ModelTimeoutException",
    }
)


class AnswererUnavailable(RuntimeError):
    """The answerer could not produce an answer; the caller falls back."""

    def __init__(self, message: str, plain_reason: str = REASON_UNUSABLE) -> None:
        super().__init__(message)
        self.plain_reason = plain_reason
        # Set when the model did reply (and was billed) but the reply was rejected.
        self.usage: TokenUsage | None = None


class SchemaMismatch(AnswererUnavailable):
    """The model replied, but not in the agreed shape. Worth one corrected retry."""


# One corrected retry, never more: each retry is another billable call and more waiting.
MAX_SCHEMA_RETRIES = 1

# Transport retries are ours, not botocore's, so exactly which failures repeat is visible here:
# only throttling (HTTP 429) and server errors (5xx), once, after a jittered backoff. Timeouts and
# connection errors are not retried: each could cost another full timeout while a supervisor
# waits. A Converse call is read-only, so repeating one is safe; it only costs tokens.
MAX_TRANSPORT_RETRIES = 1
RETRY_BASE_SECONDS = 0.5
RETRY_JITTER_SECONDS = 0.5


# Valid JSON can still carry an invented fact. Amounts are the high-stakes facts here (a wrong
# limit or deductible can be paid or reserved against), so every amount in a model answer must
# appear in this claim's packet; otherwise the answer is not shown. Money with a currency sign
# and comma-grouped numbers are checked; the packet side also accepts bare numbers of 3+ digits.
_ANSWER_FIGURE_RE = re.compile(r"\$\s?\d[\d,]*(?:\.\d{1,2})?|\b\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?\b")
_PACKET_FIGURE_RE = re.compile(
    r"\$\s?\d[\d,]*(?:\.\d{1,2})?|\b\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?\b|\b\d{3,}\b"
)


def _figure_key(text: str) -> str | None:
    cleaned = text.replace("$", "").replace(",", "").strip()
    try:
        value = Decimal(cleaned)
    except InvalidOperation:
        return None
    return str(int(value)) if value == value.to_integral_value() else f"{value:.2f}"


def unsupported_figures(text: str, packet: ClaimPacket) -> list[str]:
    """Amounts in ``text`` that do not appear anywhere in the claim packet."""

    known = {
        key
        for match in _PACKET_FIGURE_RE.findall(packet.to_model_input())
        if (key := _figure_key(match)) is not None
    }
    return [
        match.strip()
        for match in _ANSWER_FIGURE_RE.findall(text)
        if _figure_key(match) not in known
    ]


def _bedrock_plain_reason(code: str) -> str:
    if code in _BEDROCK_BUSY_CODES:
        return REASON_BUSY
    if code in _BEDROCK_DOWN_CODES:
        return REASON_NO_RESPONSE
    return REASON_REFUSED


def _as_data(text: str) -> str:
    """Escape angle brackets so data can never close or open the prompt's delimiter tags."""

    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _packet_content(packet: ClaimPacket) -> str:
    return f"<claim_packet>\n{_as_data(packet.to_model_input())}\n</claim_packet>"


def _question_content(question: str) -> str:
    return f"<question>{_as_data(question)}</question>"


def _user_content(packet: ClaimPacket, question: str) -> str:
    return f"{_packet_content(packet)}\n\n{_question_content(question)}"


# Prompt caching is a prefix match: one changed byte invalidates everything after it. The
# request is therefore ordered from most to least stable, with a cache boundary after each
# stable part: the system prompt (identical on every call), then this claim's packet
# (identical for every question about the claim), then the question, which is never cached.
# Nothing volatile (time, request ids, user ids) may be added before a boundary.
BEDROCK_CACHE_POINT = {"cachePoint": {"type": "default"}}


def _correction_content(problem: str | None) -> list[str]:
    return [CORRECTION_TEMPLATE.format(problem=problem)] if problem else []


def bedrock_guardrail_from_env() -> dict | None:
    """Optional Amazon Bedrock Guardrails screening, configured only by environment.

    LOSS_DESK_BEDROCK_GUARDRAIL_ID names a guardrail created in the AWS account (content filters,
    prompt-attack filter, denied topics, PII). LOSS_DESK_BEDROCK_GUARDRAIL_VERSION defaults to
    DRAFT. It screens policy-shaped failures; it does not replace the schema check, the
    citation check, the figure check or the decision guard, which stay in code.
    """

    identifier = os.getenv("LOSS_DESK_BEDROCK_GUARDRAIL_ID", "").strip()
    if not identifier:
        return None
    version = os.getenv("LOSS_DESK_BEDROCK_GUARDRAIL_VERSION", "").strip() or "DRAFT"
    # Trace stays off: a trace can echo the screened text back into the response.
    return {"guardrailIdentifier": identifier, "guardrailVersion": version, "trace": "disabled"}


def bedrock_request(
    model: str,
    packet: ClaimPacket,
    question: str,
    correction: str | None = None,
    guardrail: dict | None = None,
    max_tokens: int = DEFAULT_MODEL_MAX_TOKENS,
    cache_points: bool = True,
) -> dict:
    """The Converse request, stable prefix first. Built in one place so tests can pin it.

    A corrected retry adds one text block after the question, so the cached prefix still hits.
    ``cache_points=False`` leaves the boundaries out, for the FDE gateway's Bedrock route,
    which rejects them ("text and your own tools only"); the order stays the same.
    """

    cache = [BEDROCK_CACHE_POINT] if cache_points else []
    request = {
        "modelId": model,
        "system": [{"text": SYSTEM_PROMPT}, *cache],
        "messages": [
            {
                "role": "user",
                "content": [
                    {"text": _packet_content(packet)},
                    *cache,
                    {"text": _question_content(question)},
                    *({"text": text} for text in _correction_content(correction)),
                ],
            }
        ],
        "inferenceConfig": {"maxTokens": max_tokens, "temperature": 0},
        "toolConfig": {"tools": [ANSWER_TOOL], "toolChoice": {"any": {}}},
    }
    if guardrail:
        request["guardrailConfig"] = guardrail
    return request


def estimate_request_tokens(request: dict) -> int:
    """A deliberately high estimate of the input tokens in a Converse or Messages request."""

    text = json.dumps(
        {
            key: request[key]
            for key in ("system", "messages", "toolConfig", "tools")
            if key in request
        }
    )
    return math.ceil(len(text) / CHARS_PER_TOKEN_ESTIMATE)


def _reserved_answer_tokens(request: dict) -> int:
    if "inferenceConfig" in request:  # Converse (Bedrock)
        return request["inferenceConfig"]["maxTokens"]
    return request["max_tokens"]  # Messages (FDE gateway)


def check_token_budget(request: dict, budget: int = MODEL_TOKEN_BUDGET) -> None:
    """Refuse a request whose estimated input plus the reserved answer room exceeds the budget."""

    reserved = _reserved_answer_tokens(request)
    estimated = estimate_request_tokens(request)
    if estimated + reserved > budget:
        raise AnswererUnavailable(
            f"The request would need about {estimated} input tokens plus {reserved} reserved for "
            f"the answer, over the {budget}-token budget.",
            REASON_TOO_LARGE,
        )


def _is_retryable(error_response: dict) -> bool:
    """Throttling (429) and server errors (5xx) only. Never a 4xx such as a bad key."""

    status = (error_response.get("ResponseMetadata") or {}).get("HTTPStatusCode") or 0
    code = (error_response.get("Error") or {}).get("Code", "")
    return status == 429 or status >= 500 or code in _BEDROCK_BUSY_CODES | _BEDROCK_DOWN_CODES


def retry_delay(attempt: int) -> float:
    """Exponential backoff with full jitter, in seconds, for retry number ``attempt`` (0-based)."""

    jitter = random.uniform(0, RETRY_JITTER_SECONDS)  # noqa: S311 - timing jitter, not security
    return RETRY_BASE_SECONDS * (2**attempt) + jitter


def _schema_problem(data: object) -> str | None:
    """Name the first way a reply breaks ANSWER_SCHEMA, in words safe to send back."""

    if not isinstance(data, dict):
        return "the reply was not a JSON object"
    extra = sorted(set(data) - set(ANSWER_SCHEMA["properties"]))
    if extra:
        return "the reply had fields that are not in the schema"
    if data.get("status") not in ANSWER_STATUSES:
        return "status must be answered or not_in_record"
    answer = data.get("answer")
    if not isinstance(answer, str) or not answer.strip():
        return "answer must be non-empty text"
    citations = data.get("citations")
    if not isinstance(citations, list) or not all(isinstance(item, str) for item in citations):
        return "citations must be a list of source id strings"
    if not isinstance(data.get("uncertainty"), str):
        return "uncertainty must be text (use an empty string if nothing limits the answer)"
    return None


def _raw_from_payload(data: object, provider: str, model: str) -> RawAnswer:
    """Validate a reply against ANSWER_SCHEMA; anything off-shape is a handled fallback."""

    problem = _schema_problem(data)
    if problem:
        raise SchemaMismatch(f"The model answer did not match the answer schema ({problem}).")
    assert isinstance(data, dict)
    status, answer = data["status"], data["answer"]
    citations, uncertainty = data["citations"], data["uncertainty"]
    return RawAnswer(
        answer=answer.strip(),
        citations=tuple(citations) if status == "answered" else (),
        uncertainty=uncertainty.strip(),
        provider=provider,
        model=model,
        status=status,
    )


def _answer_with_retry(answerer, packet: ClaimPacket, question: str, read_usage) -> RawAnswer:
    """Call the model; on a schema mismatch, retry once with the specific problem fed back.

    Only shape failures are retried: a refusal, a guardrail block, a cut-off answer or a
    network error goes straight to the fallback. Tokens from every call are summed, because
    every call is billed.
    """

    correction: str | None = None
    spent: TokenUsage | None = None
    for attempt in range(1 + MAX_SCHEMA_RETRIES):
        try:
            response = answerer._call(packet, question, correction)
        except AnswererUnavailable as exc:
            exc.usage = spent
            raise
        usage = read_usage(response)
        spent = usage if spent is None else spent + usage
        try:
            raw = answerer._parse(response)
        except SchemaMismatch as exc:
            if attempt < MAX_SCHEMA_RETRIES:
                correction = _problem_of(exc)
                model_log.logger.info("reply broke the schema (%s); retrying once", correction)
                continue
            exc.usage = spent
            raise
        except AnswererUnavailable as exc:
            exc.usage = spent
            raise
        return replace(raw, usage=spent)
    raise AssertionError("unreachable")  # pragma: no cover


def _elapsed_ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)


def _problem_of(exc: SchemaMismatch) -> str:
    match = re.search(r"\((.+)\)\.?$", str(exc))
    return match.group(1) if match else "the reply did not match the answer schema"


ANSWER_TOOL_NAME = "record_answer"
ANSWER_TOOL = {
    "toolSpec": {
        "name": ANSWER_TOOL_NAME,
        "description": "Record the answer to the supervisor's question, with the source ids cited.",
        "inputSchema": {"json": ANSWER_SCHEMA},
    }
}


class BedrockAnswerer:
    """Calls a Bedrock model through the Converse API. Raises ``AnswererUnavailable`` on failure.

    Credentials and region come from the environment, never from code or files in the repo:
    ``AWS_BEARER_TOKEN_BEDROCK`` (a Bedrock API key) or standard AWS credentials, and
    ``AWS_REGION``.

    With the FDE program's setup (the ``fdeg_`` gateway key in ``AWS_BEARER_TOKEN_BEDROCK`` and
    ``FDE_GATEWAY_BASE_URL`` set), calls go to the gateway's Bedrock route instead of Amazon.
    That route takes text and tools only, so cache points and the optional Bedrock guardrail
    are left out there; every code-side check still runs.
    """

    provider = "bedrock"

    def __init__(
        self,
        *,
        model: str = NOVA_LITE_MODEL,
        timeout_seconds: float = DEFAULT_MODEL_TIMEOUT_SECONDS,
        max_tokens: int = DEFAULT_MODEL_MAX_TOKENS,
        guardrail: dict | None = None,
        sleep=time.sleep,
        via_gateway: bool | None = None,
    ) -> None:
        self.model = model
        self.timeout_seconds = timeout_seconds
        self.max_tokens = max_tokens
        self.via_gateway = bedrock_via_gateway() if via_gateway is None else via_gateway
        if self.via_gateway:
            self.guardrail = None  # the gateway route does not take a guardrail config
        else:
            self.guardrail = guardrail if guardrail is not None else bedrock_guardrail_from_env()
        self._sleep = sleep
        self._client = None

    def _get_client(self):
        if self._client is None:
            try:
                import boto3
                from botocore.config import Config
            except ImportError as exc:  # pragma: no cover - dependency is declared
                raise AnswererUnavailable("boto3 is not installed.", REASON_NOT_SET_UP) from exc
            # botocore only reads AWS_DEFAULT_REGION (or a profile), so pass AWS_REGION through.
            region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION") or None
            endpoint = None
            if self.via_gateway:
                endpoint = gateway_bedrock_endpoint()
                region = region or GATEWAY_BEDROCK_REGION
            try:
                self._client = boto3.client(
                    "bedrock-runtime",
                    region_name=region,
                    endpoint_url=endpoint,
                    config=Config(
                        connect_timeout=10,
                        read_timeout=self.timeout_seconds,
                        # botocore must not retry on its own: _call decides (429 and 5xx only).
                        retries={"total_max_attempts": 1, "mode": "standard"},
                    ),
                )
            except Exception as exc:  # noqa: BLE001 - botocore raises on a missing region
                raise AnswererUnavailable(
                    "The Bedrock client could not be configured "
                    f"({type(exc).__name__}); set AWS_REGION.",
                    REASON_NOT_SET_UP,
                ) from exc
        return self._client

    def answer(self, packet: ClaimPacket, question: str) -> RawAnswer:
        return _answer_with_retry(self, packet, question, bedrock_usage)

    def _call(self, packet: ClaimPacket, question: str, correction: str | None) -> dict:
        from botocore.exceptions import BotoCoreError, ClientError

        request = bedrock_request(
            self.model,
            packet,
            question,
            correction,
            self.guardrail,
            self.max_tokens,
            cache_points=not self.via_gateway,
        )
        check_token_budget(request)  # before any network call, so an oversized claim costs nothing
        client = self._get_client()
        for attempt in range(1 + MAX_TRANSPORT_RETRIES):
            started = time.monotonic()
            try:
                response = client.converse(**request)
            except ClientError as exc:
                model_log.log_call_error(self.model, exc.response, _elapsed_ms(started))
                if attempt < MAX_TRANSPORT_RETRIES and _is_retryable(exc.response):
                    delay = retry_delay(attempt)
                    model_log.logger.info("retrying the bedrock call once in %.1fs", delay)
                    self._sleep(delay)
                    continue
                # Only the error code is surfaced: AWS messages can echo request details.
                code = exc.response.get("Error", {}).get("Code", "an error")
                status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
                http = f" (HTTP {status})" if status else ""
                raise AnswererUnavailable(
                    f"Bedrock returned {code}{http}.", _bedrock_plain_reason(code)
                ) from exc
            except BotoCoreError as exc:
                model_log.log_call_unreachable(self.model, exc, _elapsed_ms(started))
                raise AnswererUnavailable(
                    f"Bedrock could not be reached ({type(exc).__name__}).", REASON_NO_RESPONSE
                ) from exc
            if not isinstance(response, dict):
                # Not what botocore promises, but never trust the shape: fall back, do not crash.
                model_log.logger.info("bedrock call returned a reply that was not an object")
                raise AnswererUnavailable(
                    "Bedrock returned a reply that was not an object.", REASON_UNUSABLE
                )
            model_log.log_call_ok(self.model, response, _elapsed_ms(started))
            return response
        raise AssertionError("unreachable")  # pragma: no cover

    def _parse(self, response: dict) -> RawAnswer:
        stop_reason = response.get("stopReason")
        if stop_reason in ("guardrail_intervened", "content_filtered"):
            # The blocked text and any canned message are discarded, never shown or logged.
            raise AnswererUnavailable("The model declined to answer.", REASON_BLOCKED)
        if stop_reason == "max_tokens":
            raise AnswererUnavailable("The model answer was cut off.")
        # Every layer is checked before it is read: an odd envelope (a null "output", a content
        # list holding strings) is a handled schema miss, never an exception.
        output = response.get("output")
        message = output.get("message") if isinstance(output, dict) else None
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, list):
            raise SchemaMismatch("The model reply had no content list (unexpected reply shape).")
        blocks = [block for block in content if isinstance(block, dict)]
        for block in blocks:
            tool_use = block.get("toolUse")
            if isinstance(tool_use, dict) and tool_use.get("name") == ANSWER_TOOL_NAME:
                return _raw_from_payload(tool_use.get("input"), "bedrock", self.model)
        text = "".join(block["text"] for block in blocks if isinstance(block.get("text"), str))
        return _raw_from_text(text, "bedrock", self.model)


def _raw_from_text(text: str, provider: str, model: str) -> RawAnswer:
    """The answer when a model wrote JSON as text instead of calling the answer tool."""

    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        raise SchemaMismatch("The model answer was not valid JSON (no JSON object found).")
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError as exc:
        raise SchemaMismatch("The model answer was not valid JSON (it did not parse).") from exc
    return _raw_from_payload(data, provider, model)


# The same answer tool in the Anthropic Messages shape. Forced with tool_choice, which Claude
# Haiku 5.5 accepts; the reply is still validated against ANSWER_SCHEMA in code.
GATEWAY_ANSWER_TOOL = {
    "name": ANSWER_TOOL_NAME,
    "description": ANSWER_TOOL["toolSpec"]["description"],
    "input_schema": ANSWER_SCHEMA,
}


def _ephemeral() -> dict:
    return {"type": "ephemeral"}


def gateway_request(
    model: str,
    packet: ClaimPacket,
    question: str,
    correction: str | None = None,
    max_tokens: int = DEFAULT_MODEL_MAX_TOKENS,
) -> dict:
    """The Messages request for the FDE gateway, built in one place so tests can pin it.

    Same order as ``bedrock_request``: the tool and system prompt (identical on every call),
    a cache boundary, this claim's packet, a cache boundary, then the question. Nothing volatile
    goes before a boundary. No sampling parameters: the SDK no longer takes them, and Haiku 5.5
    rejects non-default values.
    """

    return {
        "model": model,
        "max_tokens": min(max_tokens, GATEWAY_MAX_TOKENS),
        "system": [{"type": "text", "text": SYSTEM_PROMPT, "cache_control": _ephemeral()}],
        "messages": [
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": _packet_content(packet),
                        "cache_control": _ephemeral(),
                    },
                    {"type": "text", "text": _question_content(question)},
                    *({"type": "text", "text": text} for text in _correction_content(correction)),
                ],
            }
        ],
        "tools": [GATEWAY_ANSWER_TOOL],
        "tool_choice": {"type": "tool", "name": ANSWER_TOOL_NAME},
        # Haiku 5.5 thinks by default. The answer is a short extraction from the packet, so
        # thinking is turned off: it would spend the 1024-token answer room and add latency.
        "thinking": {"type": "disabled"},
    }


_GATEWAY_ERROR_TYPE_RE = re.compile(r"[a-z_]{1,40}")


def _gateway_error_type(exc: Exception) -> str:
    """The error type from a gateway error body (e.g. rate_limit_error), never its message."""

    body = getattr(exc, "body", None)
    error = body.get("error") if isinstance(body, dict) else None
    kind = error.get("type") if isinstance(error, dict) else None
    return kind if isinstance(kind, str) and _GATEWAY_ERROR_TYPE_RE.fullmatch(kind) else ""


def _gateway_header(exc: Exception, name: str) -> str:
    headers = getattr(getattr(exc, "response", None), "headers", None)
    try:
        value = headers.get(name) if headers is not None else None
    except Exception:  # noqa: BLE001 - an odd headers object is just "no header"
        value = None
    return value.strip().lower() if isinstance(value, str) else ""


def _gateway_plain_reason(status: int) -> str:
    if status in (429, 529):
        return REASON_BUSY
    if status >= 500:
        return REASON_NO_RESPONSE
    return REASON_REFUSED


class GatewayAnswerer:
    """Calls Claude Haiku through the FDE program gateway. Raises ``AnswererUnavailable``.

    The gateway speaks the Anthropic Messages API, so the official SDK is used with the
    gateway's address and the learner's key, both only from the environment
    (``FDE_GATEWAY_BASE_URL``, ``FDE_GATEWAY_KEY``). Gateway limits: Haiku only, ``max_tokens``
    up to 1024, no streaming, and a daily spend cap answered with HTTP 429 and
    ``x-should-retry: false``, which is never retried.
    """

    provider = GATEWAY_PROVIDER

    def __init__(
        self,
        *,
        model: str = GATEWAY_MODEL,
        timeout_seconds: float = DEFAULT_MODEL_TIMEOUT_SECONDS,
        max_tokens: int = DEFAULT_MODEL_MAX_TOKENS,
        sleep=time.sleep,
    ) -> None:
        self.model = model
        self.timeout_seconds = timeout_seconds
        self.max_tokens = max_tokens
        self._sleep = sleep
        self._client = None

    def _get_client(self):
        if self._client is None:
            try:
                import anthropic
            except ImportError as exc:  # pragma: no cover - dependency is declared
                raise AnswererUnavailable(
                    "The anthropic package is not installed.", REASON_NOT_SET_UP
                ) from exc
            base_url = os.getenv(GATEWAY_URL_VAR, "").strip()
            key = os.getenv(GATEWAY_KEY_VAR, "").strip()
            if not base_url or not key:
                raise AnswererUnavailable(
                    f"The FDE gateway is not set up ({GATEWAY_URL_VAR} and {GATEWAY_KEY_VAR}).",
                    REASON_NOT_SET_UP,
                )
            self._client = anthropic.Anthropic(
                base_url=base_url,
                api_key=key,
                timeout=anthropic.Timeout(self.timeout_seconds, connect=10.0),
                # The SDK must not retry on its own: _call decides (429 and 5xx, once).
                max_retries=0,
            )
        return self._client

    def answer(self, packet: ClaimPacket, question: str) -> RawAnswer:
        return _answer_with_retry(self, packet, question, gateway_usage)

    def _call(self, packet: ClaimPacket, question: str, correction: str | None):
        import anthropic

        request = gateway_request(self.model, packet, question, correction, self.max_tokens)
        check_token_budget(request)  # before any network call, so an oversized claim costs nothing
        client = self._get_client()
        for attempt in range(1 + MAX_TRANSPORT_RETRIES):
            started = time.monotonic()
            try:
                response = client.messages.create(
                    **request, extra_headers={GATEWAY_FEATURE_HEADER: GATEWAY_FEATURE_TAG}
                )
            except anthropic.APIStatusError as exc:
                status, kind = exc.status_code, _gateway_error_type(exc)
                model_log.log_gateway_error(
                    self.model, status, kind, _elapsed_ms(started), getattr(exc, "request_id", None)
                )
                if status == 429 and _gateway_header(exc, "x-should-retry") == "false":
                    # The learner's daily spend cap: retrying cannot help until it resets.
                    raise AnswererUnavailable(
                        "The FDE gateway daily spend cap was reached (HTTP 429).", REASON_DAILY_CAP
                    ) from exc
                if attempt < MAX_TRANSPORT_RETRIES and (status == 429 or status >= 500):
                    delay = retry_delay(attempt)
                    model_log.logger.info("retrying the gateway call once in %.1fs", delay)
                    self._sleep(delay)
                    continue
                # Only the status and error type are surfaced: messages can echo the request.
                raise AnswererUnavailable(
                    f"The FDE gateway returned {kind or 'an error'} (HTTP {status}).",
                    _gateway_plain_reason(status),
                ) from exc
            except anthropic.APIConnectionError as exc:  # includes timeouts; never retried
                model_log.log_gateway_unreachable(self.model, exc, _elapsed_ms(started))
                raise AnswererUnavailable(
                    f"The FDE gateway could not be reached ({type(exc).__name__}).",
                    REASON_NO_RESPONSE,
                ) from exc
            model_log.log_gateway_ok(
                self.model,
                getattr(response, "stop_reason", None),
                gateway_usage(response),
                _elapsed_ms(started),
                getattr(response, "_request_id", None),
            )
            return response
        raise AssertionError("unreachable")  # pragma: no cover

    def _parse(self, response) -> RawAnswer:
        stop_reason = getattr(response, "stop_reason", None)
        if stop_reason == "refusal":
            # The refused text is discarded, never shown or logged.
            raise AnswererUnavailable("The model declined to answer.", REASON_BLOCKED)
        if stop_reason == "max_tokens":
            raise AnswererUnavailable("The model answer was cut off.")
        model = getattr(response, "model", None)
        model = model if isinstance(model, str) and model else self.model
        content = getattr(response, "content", None)
        if not isinstance(content, list):
            raise SchemaMismatch("The model reply had no content list (unexpected reply shape).")
        for block in content:
            if (
                getattr(block, "type", None) == "tool_use"
                and getattr(block, "name", None) == ANSWER_TOOL_NAME
            ):
                return _raw_from_payload(getattr(block, "input", None), GATEWAY_PROVIDER, model)
        text = "".join(
            block.text
            for block in content
            if getattr(block, "type", None) == "text"
            and isinstance(getattr(block, "text", None), str)
        )
        return _raw_from_text(text, GATEWAY_PROVIDER, model)


_TOKEN_RE = re.compile(r"[a-z0-9]{3,}")
_STOPWORDS = frozenset(
    "the and was what were did does for with this that claim claims from have has how any are "
    "which who when there their they about into been being policy".split()
)


def _terms(text: str) -> set[str]:
    return {token for token in _TOKEN_RE.findall(text.lower()) if token not in _STOPWORDS}


def _field(source: Source, name: str) -> str:
    for line in source.text.splitlines():
        if line.startswith(f"{name}: "):
            return line[len(name) + 2 :]
    return ""


class LocalAnswerer:
    """Deterministic, rule-based answers built straight from the packet. Not a language model."""

    provider = "local-rules"
    model = "claim-facts-v1"

    def answer(self, packet: ClaimPacket, question: str) -> RawAnswer:
        q = question.lower()
        claim = packet.source("CLAIM")
        evidence = [item for item in packet.sources if item.kind == "evidence"]
        if any(word in q for word in ("evidence", "estimate", "verified", "trust", "checksum")):
            return self._evidence(evidence)
        if any(word in q for word in ("limit", "deductible", "how much", "coverage amount")):
            return self._coverage(packet)
        if any(word in q for word in ("status", "stage", "decided", "decision", "approved")):
            return self._status(claim)
        if any(word in q for word in ("what happened", "when did", "what caused")):
            return self._account(claim, packet, question)
        return self._search(packet, question)

    def _raw(
        self, answer: str, citations: list[str], uncertainty: str = "", status: str = "answered"
    ) -> RawAnswer:
        return RawAnswer(answer, tuple(citations), uncertainty, self.provider, self.model, status)

    def _coverage(self, packet: ClaimPacket) -> RawAnswer:
        coverage = packet.source("COVERAGE")
        if coverage is None:
            return self._raw("The coverage snapshot could not be read.", [], "Limits unknown.")
        facts = [line for line in coverage.text.splitlines()[1:]]
        unknown = any("UNKNOWN" in line for line in facts)
        answer = "The frozen coverage snapshot shows " + "; ".join(facts) + "."
        uncertainty = (
            "At least one amount was never migrated, so it is unknown. It must not be taken from "
            "the current policy."
            if unknown
            else ""
        )
        return self._raw(answer, ["COVERAGE"], uncertainty)

    def _status(self, claim: Source | None) -> RawAnswer:
        if claim is None:
            return self._raw("The claim record is not available.", [])
        status = _field(claim, "status")
        decided = _field(claim, "decided_at")
        verified = _field(claim, "verified_evidence")
        answer = f"The claim is {status.replace('_', ' ').lower()}"
        answer += f" (decided {decided})." if decided else "."
        answer += f" Verified evidence: {verified}."
        return self._raw(answer, ["CLAIM"])

    def _evidence(self, evidence: list[Source]) -> RawAnswer:
        if not evidence:
            return self._raw("No evidence has been recorded for this claim.", ["CLAIM"])
        parts = []
        for item in evidence:
            checksum = _field(item, "checksum_recorded")
            note = "" if checksum == "yes" else ", no checksum"
            body = _field(item, "body")[:200].strip()
            parts.append(
                f'{item.source_id} {item.title} ({_field(item, "status").lower()}{note}): "{body}"'
            )
        unverified = [item.source_id for item in evidence if _field(item, "status") != "VERIFIED"]
        unchecked = [
            item.source_id for item in evidence if _field(item, "checksum_recorded") != "yes"
        ]
        notes = []
        if unverified:
            notes.append(f"Not yet verified: {', '.join(unverified)}.")
        if unchecked:
            notes.append(f"No integrity checksum: {', '.join(unchecked)}.")
        uncertainty = " ".join(notes)
        return self._raw(
            "Evidence on file: " + "; ".join(parts) + ".",
            [item.source_id for item in evidence],
            uncertainty,
        )

    def _account(self, claim: Source | None, packet: ClaimPacket, question: str) -> RawAnswer:
        if claim is None:
            return self._search(packet, question)
        answer = (
            f"Reported loss on {_field(claim, 'incident_date')} "
            f"({_field(claim, 'loss_type').lower()}): {_field(claim, 'summary')}"
        )
        citations = ["CLAIM"]
        terms = _terms(question) | {"statement", "began", "after", "before", "observed"}
        statements = [item for item in packet.sources if item.kind == "evidence"]
        best = max(statements, key=lambda item: _best_sentence(item, terms)[1], default=None)
        if best is not None and _best_sentence(best, terms)[1]:
            answer += f' {best.source_id} adds: "{_best_sentence(best, terms)[0]}"'
            citations.append(best.source_id)
        return self._raw(answer, citations, "Quoted from the record; not independently checked.")

    def _search(self, packet: ClaimPacket, question: str) -> RawAnswer:
        terms = _terms(question)
        wants_wording = any(
            word in question.lower() for word in ("exclu", "covered", "peril", "wording", "policy")
        )
        has_wording = any(item.kind == "policy_wording" for item in packet.sources)
        if wants_wording and packet.policy_searched and not has_wording:
            # W2-08: the policy search found nothing for this question; say so, never guess.
            return self._raw(
                "The policy passages found by the search do not cover this question. Browse the "
                "policy's forms under Search this claim's policy.",
                [],
                "No policy passage matched the question.",
                status="not_in_record",
            )
        scored = []
        for item in packet.sources:
            if item.kind == "coverage":
                continue
            sentence, overlap = _best_sentence(item, terms)
            if overlap:
                preferred = (item.kind == "policy_wording") == wants_wording
                scored.append((overlap, not preferred, item.source_id, item, sentence))
        scored.sort(key=lambda row: (row[1], -row[0], row[2]))
        if not scored:
            return self._raw(
                "I could not find anything in this claim's record that answers that.",
                [],
                "No matching source.",
                status="not_in_record",
            )
        best = [row for row in scored[:2] if row[1] == scored[0][1] and row[0] >= scored[0][0] - 1]
        excerpts = [f'{row[2]} ({row[3].title}): "{row[4]}"' for row in best]
        return self._raw(
            "Closest matching record text, quoted without interpretation: " + " | ".join(excerpts),
            [row[2] for row in best],
            "Keyword match only; the local fallback quotes text and cannot reason about it.",
        )


_SENTENCE_RE = re.compile(r"(?<=[.;:])\s+|\n+")


def _best_sentence(source: Source, terms: set[str]) -> tuple[str, int]:
    if source.kind == "claim":
        text = _field(source, "summary")
    else:
        text = _field(source, "body") or source.text
    best, best_overlap = "", 0
    for sentence in _SENTENCE_RE.split(text):
        sentence = sentence.strip(" -*")
        overlap = len(terms & _terms(sentence))
        if overlap > best_overlap:
            best, best_overlap = sentence, overlap
    return best[:280], best_overlap


def _credentials_configured() -> bool:
    """True when AWS credentials for Bedrock are in the environment (a key, keys or a profile)."""

    return any(os.getenv(name) for name in BEDROCK_CREDENTIAL_VARS)


def _citation(packet: ClaimPacket, source: Source, href: str | None) -> Citation:
    """A citation; a policy passage also carries its exact wording and where it comes from."""

    passage = packet.passages.get(source.source_id)
    document = packet.policy_document
    if passage is None or document is None or passage.doc_id != document.doc_id:
        return Citation(source.source_id, source.kind, source.title, href)
    edition = _EDITION_RE.search(passage.form_number)
    return Citation(
        source.source_id,
        source.kind,
        passage.label,
        None,
        text=passage.text,
        document_id=document.doc_id,
        edition=edition.group(1) if edition else "",
        in_force=(
            f"{document.effective_from.strftime('%m/%d/%Y')} to "
            f"{document.term_end.strftime('%m/%d/%Y')}"
        ),
    )


_EDITION_RE = re.compile(r"\((\d{2}/\d{2})\)")


class ClaimAssistant:
    def __init__(
        self,
        repositories: Repositories,
        *,
        mode: str = "auto",
        model: str = "",
        gateway_model: str = "",
        answerer: Answerer | None = None,
        local: Answerer | None = None,
        ledger: UsageLedger | None = None,
        timeout_seconds: float = DEFAULT_MODEL_TIMEOUT_SECONDS,
        max_tokens: int = DEFAULT_MODEL_MAX_TOKENS,
        policy_search: PolicySearch | None = None,
    ) -> None:
        if mode not in MODES:
            raise ValueError(f"Unknown assistant mode {mode!r}; expected one of {MODES}.")
        self.repositories = repositories
        self.mode = mode
        # Each provider has its own model setting, so a Bedrock model id never reaches the
        # gateway (or the other way round) when auto switches provider.
        self.model = model or NOVA_LITE_MODEL
        self.gateway_model = gateway_model or GATEWAY_MODEL
        self.answerer = answerer
        self.local = local or LocalAnswerer()
        self.ledger = ledger or UsageLedger()
        self.timeout_seconds = timeout_seconds
        self.max_tokens = max_tokens
        # W2-08: with a policy search, the packet holds only the passages it finds for the
        # question; without one (older callers), the whole wording as in Week 1.
        self.policy_search = policy_search

    @property
    def enabled(self) -> bool:
        return self.mode != "off"

    def _primary(self) -> tuple[Answerer | None, str | None]:
        if self.mode == "local":
            return None, None
        if self.answerer is not None:
            return self.answerer, None
        use_gateway = self.mode == "gateway" or (self.mode == "auto" and gateway_configured())
        if use_gateway:
            # Checked before Bedrock: the program's setup also puts the gateway key in
            # AWS_BEARER_TOKEN_BEDROCK, which Amazon itself would reject.
            self.answerer = GatewayAnswerer(
                model=self.gateway_model,
                timeout_seconds=self.timeout_seconds,
                max_tokens=self.max_tokens,
            )
            return self.answerer, None
        if self.mode == "auto" and not _credentials_configured():
            return None, (
                "No FDE gateway key or AWS Bedrock credentials are configured, so local rules "
                "answered."
            )
        self.answerer = BedrockAnswerer(
            model=self.model, timeout_seconds=self.timeout_seconds, max_tokens=self.max_tokens
        )
        return self.answerer, None

    def ask(
        self,
        claim_number: str,
        question: str,
        *,
        actor_id: str = "unknown",
        feature: str = "claim-qa",
    ) -> ClaimAnswer | None:
        if not self.enabled:
            return None
        question = " ".join(question.split())[:MAX_QUESTION_LENGTH]
        declined = bool(DECISION_REQUEST_RE.search(question))
        packet = build_claim_packet(
            self.repositories,
            claim_number,
            # A declined question is never searched: no model call at all.
            question=None if declined else question,
            policy_search=self.policy_search,
        )
        if packet is None:
            return None
        if declined:
            model_log.log_outcome(feature, "declined by the decision guard (no model call)")
            return ClaimAnswer(
                claim_number=packet.claim_number,
                question=question,
                answer=(
                    "This assistant does not recommend approving, denying, paying or settling a "
                    "claim. That decision belongs to the adjuster. Ask about the evidence, the "
                    "coverage snapshot or the policy wording instead."
                ),
                citations=(),
                uncertainty="",
                caveats=packet.caveats,
                provider="guardrail",
                model="decision-guard",
                declined_decision=True,
            )
        # Names, addresses and legacy refs typed into the question are removed the same way
        # as in the packet; answerers only ever see the cleaned question.
        safe_question = packet.clean_question(question)
        primary, fallback_reason = self._primary()
        raw: RawAnswer | None = None
        ai_not_used_reason: str | None = None
        usage: TokenUsage | None = None
        if primary is None:
            ai_not_used_reason = REASON_TURNED_OFF if self.mode == "local" else REASON_NOT_SET_UP
        else:
            try:
                raw = primary.answer(packet, safe_question)
                usage = raw.usage
                if gives_decision_advice(f"{raw.answer} {raw.uncertainty}"):
                    # Checked on the way out as well as on the way in: the decision belongs to
                    # the adjuster, whatever the question was. The advice itself is not repeated.
                    raw = None
                    fallback_reason = (
                        "The model answer gave approve or deny advice. Local rules answered "
                        "instead."
                    )
                    ai_not_used_reason = REASON_DECISION_ADVICE
                elif unsupported_figures(f"{raw.answer} {raw.uncertainty}", packet):
                    # Never show an amount the record does not hold; the figure itself is not
                    # repeated in the reason, which reaches the page footer.
                    raw = None
                    fallback_reason = (
                        "The model answer gave an amount that is not in this claim's record. "
                        "Local rules answered instead."
                    )
                    ai_not_used_reason = REASON_UNSUPPORTED_FIGURE
            except AnswererUnavailable as exc:
                fallback_reason = f"{exc} Local rules answered instead."
                ai_not_used_reason = exc.plain_reason
                usage = exc.usage
            self._record_usage(raw, usage, feature, actor_id, answered=raw is not None)
        if raw is None:
            model_log.log_outcome(
                feature,
                "local rules answered: "
                + (fallback_reason or f"assistant mode is {self.mode!r}, so no model call"),
            )
            raw = self.local.answer(packet, safe_question)
        else:
            calls = usage.calls if usage else 1
            model_log.log_outcome(
                feature,
                f"model answered: {raw.provider}/{raw.model} status={raw.status} "
                f"citations={len(raw.citations)} calls={calls}",
            )
        return self._finalise(
            packet,
            question,
            raw,
            fallback_reason,
            question_redacted=safe_question != question,
            ai_not_used_reason=ai_not_used_reason,
            usage=usage,
        )

    def _record_usage(
        self,
        raw: RawAnswer | None,
        usage: TokenUsage | None,
        feature: str,
        actor_id: str,
        *,
        answered: bool,
    ) -> None:
        """Record token counts for a model call. Never the question, answer or claim data."""

        if usage is None:
            return
        self.ledger.record(
            UsageRecord(
                feature=feature,
                actor_id=actor_id,
                run_id=uuid.uuid4().hex[:12],
                provider=raw.provider if raw else getattr(self.answerer, "provider", "bedrock"),
                model=raw.model if raw else getattr(self.answerer, "model", self.model),
                prompt_version=PROMPT_VERSION,
                outcome="answered" if answered else "fell_back",
                usage=usage,
            )
        )

    def _finalise(
        self,
        packet: ClaimPacket,
        question: str,
        raw: RawAnswer,
        fallback_reason: str | None,
        *,
        question_redacted: bool = False,
        ai_not_used_reason: str | None = None,
        usage: TokenUsage | None = None,
    ) -> ClaimAnswer:
        citations: list[Citation] = []
        dropped: list[str] = []
        for source_id in dict.fromkeys(raw.citations):
            source = packet.source(source_id)
            if source is None:
                dropped.append(source_id)
                continue
            href = f"#{source_id}" if source.kind == "evidence" else None
            citations.append(_citation(packet, source, href))
        return ClaimAnswer(
            claim_number=packet.claim_number,
            question=question,
            answer=raw.answer or "No answer was returned.",
            citations=tuple(citations),
            uncertainty=raw.uncertainty,
            caveats=packet.caveats,
            provider=raw.provider,
            model=raw.model,
            fallback_reason=fallback_reason,
            dropped_citations=tuple(dropped),
            question_redacted=question_redacted,
            ai_not_used_reason=ai_not_used_reason,
            prompt_version=None if ai_not_used_reason else PROMPT_VERSION,
            status=raw.status,
            usage=usage,
        )
