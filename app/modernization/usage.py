"""Token spend for model calls, sliced per feature, per user and per run.

Every model response reports its input, output and cache token counts. ``UsageLedger`` keeps
those counts, tagged with the feature, the local actor id and a run id, so spend can be read
three ways: which feature is the cost center, who drives it (and whether something is looping),
and what one question cost across all its calls (a schema retry is a second billable call).

Only counts and tags are kept: never the question, the packet, the answer or any claim data.
The ledger is in memory and bounded; it resets when the process restarts. That is enough to
measure a demo; production would ship the same records to a metrics store.
"""

from __future__ import annotations

import threading
from collections import deque
from dataclasses import asdict, dataclass


@dataclass(frozen=True, slots=True)
class TokenUsage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    calls: int = 1

    def __add__(self, other: TokenUsage) -> TokenUsage:
        return TokenUsage(
            self.input_tokens + other.input_tokens,
            self.output_tokens + other.output_tokens,
            self.cache_read_tokens + other.cache_read_tokens,
            self.cache_write_tokens + other.cache_write_tokens,
            self.calls + other.calls,
        )

    @property
    def total_tokens(self) -> int:
        return (
            self.input_tokens
            + self.output_tokens
            + self.cache_read_tokens
            + self.cache_write_tokens
        )


def _count(value: object) -> int:
    return value if isinstance(value, int) and value >= 0 else 0


def bedrock_usage(response: dict) -> TokenUsage:
    """Read the Converse ``usage`` block. Missing fields count as zero."""

    usage = response.get("usage") if isinstance(response, dict) else None
    if not isinstance(usage, dict):
        usage = {}
    return TokenUsage(
        input_tokens=_count(usage.get("inputTokens")),
        output_tokens=_count(usage.get("outputTokens")),
        cache_read_tokens=_count(usage.get("cacheReadInputTokens")),
        cache_write_tokens=_count(usage.get("cacheWriteInputTokens")),
    )


def gateway_usage(response: object) -> TokenUsage:
    """Read an Anthropic Messages ``usage`` object (the FDE gateway). Missing fields count as zero.

    As on Bedrock, ``input_tokens`` excludes the cached tokens, which are counted separately.
    """

    usage = getattr(response, "usage", None)
    return TokenUsage(
        input_tokens=_count(getattr(usage, "input_tokens", 0)),
        output_tokens=_count(getattr(usage, "output_tokens", 0)),
        cache_read_tokens=_count(getattr(usage, "cache_read_input_tokens", 0)),
        cache_write_tokens=_count(getattr(usage, "cache_creation_input_tokens", 0)),
    )


@dataclass(frozen=True, slots=True)
class UsageRecord:
    feature: str
    actor_id: str
    run_id: str
    provider: str
    model: str
    prompt_version: str
    outcome: str
    usage: TokenUsage


class UsageLedger:
    def __init__(self, max_records: int = 1000) -> None:
        self._records: deque[UsageRecord] = deque(maxlen=max_records)
        self._lock = threading.Lock()

    def record(self, record: UsageRecord) -> None:
        with self._lock:
            self._records.append(record)

    def records(self) -> list[UsageRecord]:
        with self._lock:
            return list(self._records)

    def summary(self, recent: int = 20) -> dict:
        records = self.records()
        by_feature: dict[str, TokenUsage] = {}
        by_actor: dict[str, TokenUsage] = {}
        total: TokenUsage | None = None
        for item in records:
            by_feature[item.feature] = _add(by_feature.get(item.feature), item.usage)
            by_actor[item.actor_id] = _add(by_actor.get(item.actor_id), item.usage)
            total = _add(total, item.usage)
        return {
            "note": "Token counts only. Questions, answers and claim data are never recorded.",
            "runs": len(records),
            "total": _view(total),
            "by_feature": {key: _view(value) for key, value in sorted(by_feature.items())},
            "by_actor": {key: _view(value) for key, value in sorted(by_actor.items())},
            "recent_runs": [
                {
                    "run_id": item.run_id,
                    "feature": item.feature,
                    "actor_id": item.actor_id,
                    "provider": item.provider,
                    "model": item.model,
                    "prompt_version": item.prompt_version,
                    "outcome": item.outcome,
                    **_view(item.usage),
                }
                for item in records[-recent:][::-1]
            ],
        }


def _add(left: TokenUsage | None, right: TokenUsage) -> TokenUsage:
    return right if left is None else left + right


def _view(usage: TokenUsage | None) -> dict:
    usage = usage or TokenUsage(calls=0)
    view = asdict(usage)
    view["total_tokens"] = usage.total_tokens
    cached_input = usage.cache_read_tokens + usage.cache_write_tokens + usage.input_tokens
    view["cache_read_share"] = (
        round(usage.cache_read_tokens / cached_input, 3) if cached_input else 0.0
    )
    return view
