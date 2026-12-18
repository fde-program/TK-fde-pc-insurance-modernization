"""Meaning-based search support: Titan text embeddings with a local cache (W2-02, ADR 0008).

Only two kinds of text are ever embedded:

- policy *wording* passages (never the declarations page), each distinct text once, cached in
  ``.local/policy-embeddings.json`` under ``model:dimensions:sha256(text)``. A second run sends
  no requests for them;
- the search text, already redacted by the caller, per request. It is never cached, stored or
  logged.

Titan is reached through the Bedrock runtime, which in the program's setup is the FDE gateway's
Bedrock route (``{FDE_GATEWAY_BASE_URL}/bedrock`` with the gateway key in
``AWS_BEARER_TOKEN_BEDROCK``). Keys come only from the environment. Any failure raises
``EmbeddingUnavailable`` with a plain reason, and search falls back to keywords.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from app.config import (
    GATEWAY_BEDROCK_REGION,
    PROJECT_ROOT,
    bedrock_setup_problem,
    bedrock_via_gateway,
    gateway_bedrock_endpoint,
)

TITAN_MODEL = "amazon.titan-embed-text-v2:0"
TITAN_DIMENSIONS = 1024
DEFAULT_CACHE_PATH = PROJECT_ROOT / ".local" / "policy-embeddings.json"
DEFAULT_TIMEOUT_SECONDS = 10.0

REASON_NOT_SET_UP = "search by meaning is not set up on this server"
REASON_NO_RESPONSE = "search by meaning did not respond"
REASON_REFUSED = "search by meaning refused the request"
REASON_BUSY = "search by meaning is busy right now"
REASON_UNUSABLE = "search by meaning returned something unusable"


class EmbeddingUnavailable(RuntimeError):
    """An embedding could not be made. ``plain_reason`` is safe to show on the page."""

    def __init__(self, message: str, plain_reason: str = REASON_UNUSABLE) -> None:
        super().__init__(message)
        self.plain_reason = plain_reason


class Embedder(Protocol):
    model: str
    dimensions: int

    def embed(self, text: str) -> tuple[float, ...]: ...


def _normalised(vector: list[float], dimensions: int) -> tuple[float, ...]:
    if len(vector) != dimensions or not all(isinstance(v, (int, float)) for v in vector):
        raise EmbeddingUnavailable("The embedding had an unexpected shape.")
    norm = math.sqrt(sum(v * v for v in vector))
    if norm == 0:
        raise EmbeddingUnavailable("The embedding was all zeros.")
    return tuple(v / norm for v in vector)


def similarity(left: tuple[float, ...], right: tuple[float, ...]) -> float:
    """Cosine similarity of two normalised vectors."""

    return sum(a * b for a, b in zip(left, right, strict=True))


@dataclass
class TitanEmbedder:
    """Titan Text Embeddings V2 over the Bedrock runtime. Counts calls and tokens only."""

    model: str = TITAN_MODEL
    dimensions: int = TITAN_DIMENSIONS
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    client: object | None = None
    calls: int = 0
    input_tokens: int = 0

    def _get_client(self):
        if self.client is None:
            if problem := bedrock_setup_problem():
                raise EmbeddingUnavailable(f"Titan is not set up: {problem}.", REASON_NOT_SET_UP)
            import boto3
            from botocore.config import Config

            region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION") or None
            endpoint = None
            if bedrock_via_gateway():
                endpoint = gateway_bedrock_endpoint()
                region = region or GATEWAY_BEDROCK_REGION
            try:
                self.client = boto3.client(
                    "bedrock-runtime",
                    region_name=region,
                    endpoint_url=endpoint,
                    config=Config(
                        connect_timeout=5,
                        read_timeout=self.timeout_seconds,
                        retries={"total_max_attempts": 1, "mode": "standard"},
                    ),
                )
            except Exception as exc:  # noqa: BLE001 - botocore raises on a missing region
                raise EmbeddingUnavailable(
                    f"The Bedrock client could not be configured ({type(exc).__name__}).",
                    REASON_NOT_SET_UP,
                ) from exc
        return self.client

    def embed(self, text: str) -> tuple[float, ...]:
        client = self._get_client()
        body = json.dumps({"inputText": text, "dimensions": self.dimensions, "normalize": True})
        self.calls += 1
        try:
            response = client.invoke_model(
                modelId=self.model,
                contentType="application/json",
                accept="application/json",
                body=body,
            )
            payload = json.loads(response["body"].read())
        except EmbeddingUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001 - every failure means "keyword only"
            # Only the status and error code are kept: messages can echo the request.
            meta = getattr(exc, "response", None) or {}
            status = meta.get("ResponseMetadata", {}).get("HTTPStatusCode")
            code = meta.get("Error", {}).get("Code", "")
            reason = REASON_NO_RESPONSE
            if status in (429, 503):
                reason = REASON_BUSY
            elif isinstance(status, int) and 400 <= status < 500:
                reason = REASON_REFUSED
            raise EmbeddingUnavailable(
                f"Titan call failed ({type(exc).__name__} {code} {status or ''}).".replace(
                    "  ", " "
                ),
                reason,
            ) from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("embedding"), list):
            raise EmbeddingUnavailable("The Titan reply had no embedding.")
        tokens = payload.get("inputTextTokenCount")
        self.input_tokens += tokens if isinstance(tokens, int) else 0
        return _normalised(payload["embedding"], self.dimensions)


def cache_key(model: str, dimensions: int, text: str) -> str:
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return f"{model}:{dimensions}:{digest}"


@dataclass
class EmbeddingCache:
    """Passage embeddings on disk, keyed by model, dimensions and the text's sha256.

    Only policy wording is ever put here; search text never is. The file lives in ``.local/``,
    which is git-ignored.
    """

    path: Path = DEFAULT_CACHE_PATH
    _vectors: dict[str, tuple[float, ...]] | None = field(default=None, repr=False)

    def _load(self) -> dict[str, tuple[float, ...]]:
        if self._vectors is None:
            self._vectors = {}
            if self.path.is_file():
                try:
                    raw = json.loads(self.path.read_text(encoding="utf-8"))
                    self._vectors = {key: tuple(value) for key, value in raw.items()}
                except (ValueError, TypeError, AttributeError):
                    self._vectors = {}  # a damaged cache is rebuilt, never trusted
        return self._vectors

    def get(self, key: str) -> tuple[float, ...] | None:
        return self._load().get(key)

    def put_many(self, items: dict[str, tuple[float, ...]]) -> None:
        if not items:
            return
        vectors = self._load()
        vectors.update(items)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps({key: [round(v, 7) for v in value] for key, value in vectors.items()}),
            encoding="utf-8",
        )
        temporary.replace(self.path)


@dataclass
class MeaningIndex:
    """Embeds passages once (via the cache) and search text per request."""

    embedder: Embedder
    cache: EmbeddingCache = field(default_factory=EmbeddingCache)
    passage_requests: int = 0
    query_requests: int = 0
    last_query_seconds: float = 0.0

    def passage_vectors(self, texts: list[str]) -> dict[str, tuple[float, ...]]:
        """Vectors for passage texts; only texts missing from the cache are sent."""

        found: dict[str, tuple[float, ...]] = {}
        new: dict[str, tuple[float, ...]] = {}
        for text in dict.fromkeys(texts):
            key = cache_key(self.embedder.model, self.embedder.dimensions, text)
            vector = self.cache.get(key)
            if vector is None:
                self.passage_requests += 1
                vector = self.embedder.embed(text)
                new[key] = vector
            found[text] = vector
        self.cache.put_many(new)
        return found

    def query_vector(self, redacted_query: str) -> tuple[float, ...]:
        """The search text's vector. The caller must pass text that is already redacted."""

        started = time.monotonic()
        self.query_requests += 1
        vector = self.embedder.embed(redacted_query)
        self.last_query_seconds = time.monotonic() - started
        return vector


def meaning_index_from_settings(mode: str, cache_path: Path = DEFAULT_CACHE_PATH):
    """A ``MeaningIndex`` when meaning search is on ("auto") and Titan can be reached, else None.

    Returns ``(index, reason)``; the reason says, in plain words, why there is no index.
    """

    if mode == "off":
        return None, "search by meaning is turned off on this server"
    if bedrock_setup_problem():
        return None, REASON_NOT_SET_UP
    return MeaningIndex(TitanEmbedder(), EmbeddingCache(cache_path)), ""
