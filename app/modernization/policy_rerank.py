"""Optional re-ranking of policy passages by Claude Haiku (W2-02, ADR 0008).

Off by default (``LOSS_DESK_POLICY_RERANK``). When on, the top candidates of one search go to
Claude Haiku 5.5 through the FDE gateway, which may only put them in order:

- it sees only the redacted search text and the candidates' policy wording and labels;
- candidates are sent as short ids (P1, P2, ...); any id it returns that was not sent is
  dropped, repeats are ignored, and a candidate it leaves out keeps its place after the ones it
  ranked. It cannot add a passage or change a label or any text;
- any failure, timeout, the daily cap or a reply of the wrong shape raises
  ``RerankUnavailable``, and the page shows the combined order and says so.

Requests and replies are never logged; only call counts and token counts are kept.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Protocol

from app.config import GATEWAY_KEY_VAR, GATEWAY_URL_VAR
from app.modernization.prompts import RERANK_SYSTEM_PROMPT

RERANK_MODEL = "claude-haiku-5-5"
RERANK_TOP = 8
RERANK_MAX_TOKENS = 200
RERANK_TIMEOUT_SECONDS = 15.0
FEATURE_HEADER = "x-fde-feature"
FEATURE_TAG = "loss-desk-policy-rerank"
ORDER_TOOL = "record_order"
ORDER_SCHEMA = {
    "type": "object",
    "properties": {
        "passage_ids": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Ids of the candidates that answer the search, best first; "
            "empty if none does.",
        }
    },
    "required": ["passage_ids"],
    "additionalProperties": False,
}

REASON_TURNED_OFF = "re-ranking is turned off on this server"
REASON_NOT_SET_UP = "re-ranking is not set up on this server"
REASON_NO_RESPONSE = "the re-ranking service did not respond"
REASON_BUSY = "the re-ranking service is busy right now"
REASON_REFUSED = "the re-ranking service refused the request"
REASON_UNUSABLE = "the re-ranking service did not return a usable order"
REASON_DAILY_CAP = "today's AI allowance has been used up; it resets tomorrow"


class RerankUnavailable(RuntimeError):
    def __init__(self, message: str, plain_reason: str = REASON_UNUSABLE) -> None:
        super().__init__(message)
        self.plain_reason = plain_reason


@dataclass(frozen=True, slots=True)
class Candidate:
    short_id: str
    label: str
    text: str


class Reranker(Protocol):
    def order(self, query: str, candidates: list[Candidate]) -> list[str]:
        """Short ids, best first. May contain ids that were not sent; the caller drops them."""
        ...


def request_body(model: str, query: str, candidates: list[Candidate]) -> dict:
    passages = "\n".join(
        f'<passage id="{c.short_id}">\n{c.label}\n{c.text}\n</passage>' for c in candidates
    )
    return {
        "model": model,
        "max_tokens": RERANK_MAX_TOKENS,
        "system": RERANK_SYSTEM_PROMPT,
        "tools": [
            {
                "name": ORDER_TOOL,
                "description": "Record the candidate ids in order, best answer first.",
                "input_schema": ORDER_SCHEMA,
            }
        ],
        "tool_choice": {"type": "tool", "name": ORDER_TOOL},
        "messages": [
            {
                "role": "user",
                "content": f"<search>{query}</search>\n<passages>\n{passages}\n</passages>",
            }
        ],
    }


def _header(exc: Exception, name: str) -> str:
    headers = getattr(getattr(exc, "response", None), "headers", None)
    try:
        value = headers.get(name) if headers is not None else None
    except Exception:  # noqa: BLE001 - an odd headers object is just "no header"
        value = None
    return value.strip().lower() if isinstance(value, str) else ""


@dataclass
class HaikuReranker:
    """Claude Haiku through the FDE gateway. Keeps call and token counts, never content."""

    model: str = RERANK_MODEL
    timeout_seconds: float = RERANK_TIMEOUT_SECONDS
    client: object | None = None
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0

    def _get_client(self):
        if self.client is None:
            import anthropic

            base_url = os.getenv(GATEWAY_URL_VAR, "").strip()
            key = os.getenv(GATEWAY_KEY_VAR, "").strip()
            if not base_url or not key:
                raise RerankUnavailable("The FDE gateway is not set up.", REASON_NOT_SET_UP)
            self.client = anthropic.Anthropic(
                base_url=base_url,
                api_key=key,
                timeout=anthropic.Timeout(self.timeout_seconds, connect=5.0),
                max_retries=0,
            )
        return self.client

    def order(self, query: str, candidates: list[Candidate]) -> list[str]:
        import anthropic

        client = self._get_client()
        self.calls += 1
        try:
            response = client.messages.create(
                **request_body(self.model, query, candidates),
                extra_headers={FEATURE_HEADER: FEATURE_TAG},
            )
        except anthropic.APIStatusError as exc:
            status = exc.status_code
            if status == 429 and _header(exc, "x-should-retry") == "false":
                raise RerankUnavailable("Daily cap reached (HTTP 429).", REASON_DAILY_CAP) from exc
            reason = REASON_BUSY if status in (429, 529) else REASON_REFUSED
            reason = REASON_NO_RESPONSE if status >= 500 and status != 529 else reason
            raise RerankUnavailable(f"The gateway returned HTTP {status}.", reason) from exc
        except anthropic.APIConnectionError as exc:  # includes timeouts; never retried
            raise RerankUnavailable(
                f"The gateway could not be reached ({type(exc).__name__}).", REASON_NO_RESPONSE
            ) from exc
        usage = getattr(response, "usage", None)
        self.input_tokens += getattr(usage, "input_tokens", 0) or 0
        self.output_tokens += getattr(usage, "output_tokens", 0) or 0
        return parse_order(response)


def parse_order(response) -> list[str]:
    """The ids from a ``record_order`` tool call, or ``RerankUnavailable``."""

    if getattr(response, "stop_reason", None) in ("refusal", "max_tokens"):
        raise RerankUnavailable("The reply was refused or cut off.")
    content = getattr(response, "content", None)
    for block in content if isinstance(content, list) else ():
        if getattr(block, "type", None) == "tool_use" and getattr(block, "name", "") == ORDER_TOOL:
            data = getattr(block, "input", None)
            ids = data.get("passage_ids") if isinstance(data, dict) else None
            if isinstance(ids, list) and all(isinstance(item, str) for item in ids):
                return ids
            break
    raise RerankUnavailable("The reply did not hold a list of passage ids.")


def reranker_from_settings(mode: str) -> tuple[Reranker | None, str]:
    """A ``HaikuReranker`` when re-ranking is on and the gateway is set up, else None + reason."""

    if mode != "on":
        return None, REASON_TURNED_OFF
    if not (os.getenv(GATEWAY_URL_VAR, "").strip() and os.getenv(GATEWAY_KEY_VAR, "").strip()):
        return None, REASON_NOT_SET_UP
    return HaikuReranker(), ""
