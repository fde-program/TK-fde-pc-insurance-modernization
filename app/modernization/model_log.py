"""Opt-in developer log for model calls: did the call happen, and what came back?

Turn it on with LOSS_DESK_MODEL_LOG in .env (or the shell):

- ``off`` (default): nothing is written.
- ``on``: one line per Bedrock or FDE gateway HTTP call (model, HTTP status, error code or
  type, stop reason, latency, token counts, request id) and one line per question (model
  answered, or why the local rules answered instead).
- ``verbose``: as ``on``, plus the network error detail when no HTTP reply came back (the
  endpoint URL and the kind of failure). AWS error message text is never logged, at any level:
  it can echo parts of the request, which may carry claim text.

Lines go to stderr, so they show in the terminal running ``run.py`` or a script. Never logged:
the question, the claim packet, the answer, names, addresses, legacy refs or credentials.
"""

from __future__ import annotations

import logging
import sys

MODEL_LOG_LEVELS = ("off", "on", "verbose")

logger = logging.getLogger("loss_desk.model")
logger.propagate = False

_state = {"verbose": False}


def configure_model_log(level: str) -> None:
    """Enable or disable the model log for this process. Safe to call more than once."""

    level = (level or "off").strip().lower()
    if level not in MODEL_LOG_LEVELS:
        raise ValueError(
            f"LOSS_DESK_MODEL_LOG={level!r} is not valid; use one of {MODEL_LOG_LEVELS}."
        )
    _state["verbose"] = level == "verbose"
    if level == "off":
        logger.setLevel(logging.CRITICAL + 1)
        return
    logger.setLevel(logging.INFO)
    if not any(getattr(handler, "_loss_desk", False) for handler in logger.handlers):
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(logging.Formatter("[model] %(asctime)s %(message)s", "%H:%M:%S"))
        handler._loss_desk = True  # type: ignore[attr-defined]
        logger.addHandler(handler)


def verbose() -> bool:
    return _state["verbose"]


def log_call_ok(model: str, response: dict, latency_ms: int) -> None:
    meta = response.get("ResponseMetadata")
    usage = response.get("usage")
    meta = meta if isinstance(meta, dict) else {}
    usage = usage if isinstance(usage, dict) else {}
    logger.info(
        "bedrock call OK http=%s model=%s stop=%s latency=%dms tokens in=%s out=%s "
        "cache_read=%s cache_write=%s request_id=%s",
        meta.get("HTTPStatusCode", 200),
        model,
        response.get("stopReason", "?"),
        latency_ms,
        usage.get("inputTokens", 0),
        usage.get("outputTokens", 0),
        usage.get("cacheReadInputTokens", 0),
        usage.get("cacheWriteInputTokens", 0),
        meta.get("RequestId", "-"),
    )


def log_call_error(model: str, error_response: dict, latency_ms: int) -> None:
    """An AWS error reply: HTTP status and error code (e.g. 403 AccessDeniedException)."""

    error = error_response.get("Error") or {}
    meta = error_response.get("ResponseMetadata") or {}
    line = (
        f"bedrock call FAILED http={meta.get('HTTPStatusCode', '?')} "
        f"code={error.get('Code', '?')} model={model} latency={latency_ms}ms "
        f"request_id={meta.get('RequestId', '-')}"
    )
    # Never error["Message"]: AWS can echo request content (claim text) back in it.
    logger.warning(line)


def log_call_unreachable(model: str, error: Exception, latency_ms: int) -> None:
    """No HTTP reply at all: network, endpoint or timeout errors."""

    line = (
        f"bedrock call FAILED no-response error={type(error).__name__} "
        f"model={model} latency={latency_ms}ms"
    )
    if verbose():
        line += f" detail={str(error)[:300]!r}"
    logger.warning(line)


def log_gateway_ok(
    model: str, stop_reason: str, usage, latency_ms: int, request_id: str | None
) -> None:
    """One FDE gateway call that returned a reply. ``usage`` is a ``TokenUsage``."""

    logger.info(
        "gateway call OK http=200 model=%s stop=%s latency=%dms tokens in=%s out=%s "
        "cache_read=%s cache_write=%s request_id=%s",
        model,
        stop_reason or "?",
        latency_ms,
        usage.input_tokens,
        usage.output_tokens,
        usage.cache_read_tokens,
        usage.cache_write_tokens,
        request_id or "-",
    )


def log_gateway_error(
    model: str, status: int, error_type: str, latency_ms: int, request_id: str | None
) -> None:
    """A gateway error reply: HTTP status and error type only (e.g. 429 rate_limit_error).

    Never the error message: like AWS messages, it can echo request content.
    """

    logger.warning(
        "gateway call FAILED http=%s type=%s model=%s latency=%dms request_id=%s",
        status,
        error_type or "?",
        model,
        latency_ms,
        request_id or "-",
    )


def log_gateway_unreachable(model: str, error: Exception, latency_ms: int) -> None:
    """No HTTP reply from the gateway: network, address or timeout errors."""

    line = (
        f"gateway call FAILED no-response error={type(error).__name__} "
        f"model={model} latency={latency_ms}ms"
    )
    if verbose():
        line += f" detail={str(error)[:300]!r}"
    logger.warning(line)


def log_outcome(feature: str, outcome: str) -> None:
    """One line per question: who answered, and the technical reason if it was not the model."""

    logger.info("question feature=%s -> %s", feature, outcome)
