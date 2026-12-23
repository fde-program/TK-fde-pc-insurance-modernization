"""The next-step assistant: one LangChain agent that looks one claim up itself (W3-02, W3-08).

LangChain runs the loop and nothing else. The AI picks from five read-only lookups, offered by an
MCP server that lives inside this process for one run and opens no port. Our own code decides
whether a note is needed, checks every lookup before it runs, keeps the limits, and records what
really ran. Nothing here writes to the database, approves or sends: the route saves the run.

``run`` never raises. Whatever goes wrong becomes a result with a plain reason. A failed lookup
means no draft. A missing, slow or confused AI means the fixed lookups are read instead, for the
standard draft. Logs hold lookup names, counts, timings and error types only.
"""

from __future__ import annotations

import asyncio
import threading
import time
import warnings
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from app.config import (
    DEFAULT_MODEL_TIMEOUT_SECONDS,
    GATEWAY_KEY_VAR,
    GATEWAY_URL_VAR,
    gateway_configured,
)
from app.modernization import model_log
from app.modernization.claim_assistant import (
    CHARS_PER_TOKEN_ESTIMATE,
    GATEWAY_FEATURE_HEADER,
    GATEWAY_MAX_TOKENS,
    GATEWAY_MODEL,
    GATEWAY_PROVIDER,
    MAX_TRANSPORT_RETRIES,
    MODEL_TOKEN_BUDGET,
    REASON_BUSY,
    REASON_DAILY_CAP,
    REASON_NO_RESPONSE,
    REASON_NOT_SET_UP,
    REASON_REFUSED,
    REASON_TOO_LARGE,
    REASON_TURNED_OFF,
    REASON_UNUSABLE,
    _gateway_error_type,
    _gateway_header,
    retry_delay,
)
from app.modernization.claim_tools import (
    FIXED_ORDER,
    GET_MISSING_ITEMS,
    LOOKUPS,
    SEARCH_POLICY,
    UNKNOWN_LOOKUP,
    ClaimLookups,
    LookupReply,
    LookupStatus,
)
from app.modernization.policy_search import PolicySearch
from app.modernization.prompts import (
    NEXT_STEP_PROMPT_VERSION,
    NEXT_STEP_START,
    NEXT_STEP_SYSTEM_PROMPT,
)
from app.modernization.usage import TokenUsage, UsageLedger, UsageRecord
from app.repositories import Repositories

FEATURE = "next-step"
FEATURE_TAG = "loss-desk-next-step"
STANDARD = "standard"
"""The engine saved when no AI wrote the note."""


class Ended(StrEnum):
    """How a run ended. Saved with the run."""

    RUNNING = "running"
    NOTE_WRITTEN = "note_written"
    STANDARD_DRAFT = "standard_draft"
    NOTHING_TO_PREPARE = "nothing_to_prepare"
    LOOKUP_FAILED = "lookup_failed"
    ERROR = "error"


# Why the AI was not used, or not used to the end. The code is saved; the page shows the text.
REASONS: dict[str, str] = {
    "turned_off": REASON_TURNED_OFF,
    "not_set_up": REASON_NOT_SET_UP,
    "daily_cap": REASON_DAILY_CAP,
    "busy": REASON_BUSY,
    "refused_by_service": REASON_REFUSED,
    "no_response": REASON_NO_RESPONSE,
    "too_large": REASON_TOO_LARGE,
    "unusable": REASON_UNUSABLE,
    "step_limit": "it used all its steps before finishing",
    "time_limit": "it took too long",
    "repeated_lookup": "it asked for the same lookup again",
    "off_track": "it kept asking for something it isn't allowed to look at",
    "skipped_missing_items": "it didn't check what's missing first",
    # The AI finished, but its draft broke a rule (request_draft.problem_with).
    "draft_shape": "it was empty or too long",
    "draft_unread_record": "it relied on a record the assistant didn't read",
    "draft_decision_hint": "it mentioned cover, payment or a decision",
    "draft_system_name": "it named one of our systems or an old case reference",
    "draft_contact_details": "it gave a link, contact details or a way to send things",
    "draft_blank": "it left a blank to fill in",
    "draft_amount": "it gave an amount that isn't in the records it relied on",
    "draft_date": "it gave a date or deadline that isn't in the records it relied on",
    "draft_policy_term": "it described a policy condition without the policy wording behind it",
    "draft_you_told_us": "it said the customer reported this, and we don't know who did",
    "draft_wrong_reader": "it was written to the wrong reader",
    "draft_other_item": "it wasn't only about the next missing item",
    "draft_no_count": "it didn't say how many items we need",
    "draft_already_held": "it asked for something already on the claim",
    "draft_rejected_evidence": "it said we hold something, when evidence here was rejected",
    "draft_not_a_reminder": "it didn't say when we first asked for this",
    "draft_false_reminder": "it said we asked before, and we have no record of that",
}


@dataclass(frozen=True, slots=True)
class RunLimits:
    """Starting values and their reasons are in ADR 0009. Nothing in a run can change them."""

    ai_calls: int = 6
    seconds: float = 60.0
    tokens_per_call: int = MODEL_TOKEN_BUDGET
    refusals: int = 1


@dataclass(frozen=True, slots=True)
class Step:
    """One lookup, as the app saw it run."""

    lookup: str
    result: LookupStatus
    records: tuple[str, ...] = ()
    duration_ms: int = 0


class NextStepNote(BaseModel):
    """Hand in the finished note. Call this once, when you have what you need."""

    note: str = Field(description="The note itself: three to six plain sentences.", min_length=1)
    sources: list[str] = Field(description="Ids of the records the note relies on.")


@dataclass(frozen=True, slots=True)
class RunResult:
    ended: Ended
    engine: str = STANDARD
    reason: str = ""
    """A key of REASONS, or empty."""
    steps: tuple[Step, ...] = ()
    note: NextStepNote | None = field(default=None, repr=False)
    """The AI's words, not checked yet. Only request_draft.with_draft reads this, and clears it."""
    draft: Any = field(default=None, repr=False)
    """The checked draft (request_draft.Draft). Shown once, never saved."""
    read: dict[str, str] = field(default_factory=dict, repr=False)
    """The text of each record the lookups returned, for the draft checks. Never saved."""
    ai_calls: int = 0
    usage: TokenUsage = field(default_factory=lambda: TokenUsage(calls=0))
    duration_ms: int = 0

    @property
    def plain_reason(self) -> str:
        return REASONS.get(self.reason, "")

    @property
    def draft_refused(self) -> bool:
        """The AI wrote a draft, but it broke a rule."""

        return self.reason.startswith("draft_")

    @property
    def failed_lookup(self) -> str:
        """What couldn't be read, in the page's words."""

        failed = [step for step in self.steps if step.result is LookupStatus.FAILED]
        return LOOKUPS[failed[-1].lookup].unreadable if failed else "this claim"


class _Stop(Exception):
    """Ends the loop. ``reason`` empty means a lookup failed."""

    def __init__(self, reason: str = "") -> None:
        super().__init__(reason or "lookup_failed")
        self.reason = reason


class _Run:
    """The app's own record of one run, and the checks before each lookup and AI call."""

    def __init__(self, lookups: ClaimLookups, limits: RunLimits, sleep) -> None:
        self.lookups = lookups
        self.limits = limits
        self.steps: list[Step] = []
        self.read: dict[str, str] = {}
        self.asked: set[str] = set()
        self.refusals = 0
        self.ai_calls = 0
        self.usage = TokenUsage(calls=0)
        self.stop: _Stop | None = None
        self.sleep = sleep
        # Lookups asked for in one turn run one at a time, so the saved order is the real order.
        self.one_at_a_time = asyncio.Lock()

    def halt(self, reason: str = "") -> _Stop:
        self.stop = self.stop or _Stop(reason)
        return self.stop

    def add(self, name: str, reply: LookupReply, started: float) -> None:
        self.steps.append(Step(name, reply.status, reply.records, _ms(started)))
        self.read.update(reply.texts())
        model_log.logger.info(
            "lookup name=%s result=%s records=%d time=%dms",
            name,
            reply.status.value,
            len(reply.records),
            _ms(started),
        )

    def refusal(self, name: str, args: Any) -> str | None:
        """Why this request may not run, or None. A repeat or a second refusal ends the run."""

        wanted = {"query"} if name == SEARCH_POLICY else set()
        allowed = (
            name in LOOKUPS
            and isinstance(args, dict)
            and set(args) == wanted
            and all(isinstance(value, str) and value.strip() for value in args.values())
        )
        if allowed and name not in self.asked:
            self.asked.add(name)
            return None
        known = name if name in LOOKUPS else UNKNOWN_LOOKUP
        self.steps.append(Step(known, LookupStatus.REFUSED))
        if allowed:
            raise self.halt("repeated_lookup")
        self.refusals += 1
        if self.refusals > self.limits.refusals:
            raise self.halt("off_track")
        return (
            "Refused. You can only use the lookups you were given, for this claim, with the "
            "inputs they list. Carry on without it. Asking again ends the run."
        )


def _ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)


# LangChain keeps one HTTP connection pool per process, and a pool belongs to one event loop. So
# every run shares this loop, instead of each request opening and closing its own.
_loop_lock = threading.Lock()
_shared_loop: asyncio.AbstractEventLoop | None = None


def _event_loop() -> asyncio.AbstractEventLoop:
    global _shared_loop
    with _loop_lock:
        if _shared_loop is None or _shared_loop.is_closed():
            _shared_loop = asyncio.new_event_loop()
            threading.Thread(
                target=_shared_loop.run_forever, name="next-step-assistant", daemon=True
            ).start()
        return _shared_loop


def gateway_chat_model(model: str, timeout_seconds: float):
    """Claude Haiku through the program gateway. Address and key come only from the environment."""

    import os

    from langchain_anthropic import ChatAnthropic

    return ChatAnthropic(
        model=model,
        base_url=os.environ[GATEWAY_URL_VAR].strip(),
        api_key=os.environ[GATEWAY_KEY_VAR].strip(),
        max_tokens=GATEWAY_MAX_TOKENS,
        max_retries=0,  # _guarded_model_call decides, as in the Week 1 client
        timeout=timeout_seconds,
        thinking={"type": "disabled"},
        default_headers={GATEWAY_FEATURE_HEADER: FEATURE_TAG},
    )


def lookup_server(lookups: ClaimLookups):
    """An in-process MCP server with the five lookups, already tied to one claim and person."""

    from fastmcp import FastMCP

    server = FastMCP("loss-desk-claim-lookups")

    def add(name: str) -> None:
        if name == SEARCH_POLICY:

            def lookup(query: str) -> str:
                return lookups.run(name, query).to_json()
        else:

            def lookup() -> str:
                return lookups.run(name).to_json()

        server.tool(lookup, name=name, description=LOOKUPS[name].description)

    for name in LOOKUPS:
        add(name)
    return server


class RequestAgent:
    def __init__(
        self,
        repositories: Repositories,
        policy_search: PolicySearch,
        *,
        mode: str = "local",
        model: str = "",
        timeout_seconds: float = DEFAULT_MODEL_TIMEOUT_SECONDS,
        limits: RunLimits | None = None,
        ledger: UsageLedger | None = None,
        chat_model: Callable[[], Any] | None = None,
        sleep=asyncio.sleep,
    ) -> None:
        self._repositories = repositories
        self._policy_search = policy_search
        self.mode = mode
        self.model = model or GATEWAY_MODEL
        self.limits = limits or RunLimits()
        self.ledger = ledger or UsageLedger()
        self._timeout = timeout_seconds
        self._chat_model = chat_model  # tests pass a scripted model here
        self._sleep = sleep

    def _why_no_ai(self) -> str:
        if self._chat_model is not None:
            return ""
        if self.mode in ("local", "off"):
            return "turned_off"
        # This assistant always uses the gateway, like re-ranking does, so "bedrock" (which picks
        # the model for claim questions) doesn't turn it off.
        return "" if gateway_configured() else "not_set_up"

    def run(self, claim_number: str, *, actor_id: str, needs_note: bool, run_id: str) -> RunResult:
        """One run on one claim. ``needs_note`` is the fixed rules' answer, not the AI's."""

        started = time.monotonic()
        lookups = ClaimLookups.for_person(
            self._repositories,
            claim_number=claim_number,
            actor_id=actor_id,
            policy_search=self._policy_search,
        )
        run = _Run(lookups, self.limits, self._sleep)
        note, engine, reason = None, STANDARD, ""
        try:
            if not needs_note:
                self._read_directly(run, (GET_MISSING_ITEMS,))
                ended = Ended.NOTHING_TO_PREPARE
            else:
                reason = self._why_no_ai()
                if not reason:
                    note, reason = self._ask_ai(run)
                if note is not None:
                    ended, engine = Ended.NOTE_WRITTEN, self.model
                else:
                    done = {s.lookup for s in run.steps if s.result is not LookupStatus.REFUSED}
                    self._read_directly(run, [name for name in FIXED_ORDER if name not in done])
                    ended = Ended.STANDARD_DRAFT
        except _Stop:
            note, reason, ended = None, "", Ended.LOOKUP_FAILED
            engine = self.model if run.ai_calls else STANDARD
        except Exception as exc:
            model_log.logger.error("next-step run FAILED error=%s", type(exc).__name__)
            note, reason, ended = None, "", Ended.ERROR
        if run.ai_calls:
            self.ledger.record(
                UsageRecord(
                    feature=FEATURE,
                    actor_id=actor_id,
                    run_id=run_id,
                    provider=GATEWAY_PROVIDER,
                    model=self.model,
                    prompt_version=NEXT_STEP_PROMPT_VERSION,
                    outcome=reason or ended.value,
                    usage=run.usage,
                )
            )
        model_log.log_outcome(FEATURE, f"{ended.value} {reason}".strip())
        return RunResult(
            ended=ended,
            engine=engine,
            reason=reason,
            steps=tuple(run.steps),
            note=note,
            read=run.read,
            ai_calls=run.ai_calls,
            usage=run.usage,
            duration_ms=_ms(started),
        )

    def _read_directly(self, run: _Run, names) -> None:
        for name in names:
            started = time.monotonic()
            reply = run.lookups.run(name)
            run.add(name, reply, started)
            if reply.status is LookupStatus.FAILED:
                raise run.halt()

    def _ask_ai(self, run: _Run) -> tuple[NextStepNote | None, str]:
        """The note, or the reason there is none. Raises ``_Stop`` when a lookup failed."""

        future = asyncio.run_coroutine_threadsafe(self._loop(run), _event_loop())
        problem = "unusable"
        note = None
        try:
            note = future.result()
        except _Stop:
            pass  # run.stop says why
        except TimeoutError:
            problem = "time_limit"
        except Exception as exc:
            model_log.logger.warning("next-step loop FAILED error=%s", type(exc).__name__)
        if run.stop is not None:
            if not run.stop.reason:
                raise run.stop
            return None, run.stop.reason
        if note is None:
            return None, problem
        read = {step.lookup for step in run.steps if step.result is LookupStatus.FOUND}
        return (note, "") if GET_MISSING_ITEMS in read else (None, "skipped_missing_items")

    async def _loop(self, run: _Run) -> NextStepNote | None:
        from langchain.agents import create_agent
        from langchain.agents.structured_output import ToolStrategy

        with warnings.catch_warnings():
            # LangChain says once that langchain.mcp is in beta. ADR 0009 records that we know.
            warnings.simplefilter("ignore")
            from langchain.mcp import MCPAdapter
        from langsmith import tracing_context

        model = self._chat_model() if self._chat_model else self._gateway_model()
        async with asyncio.timeout(self.limits.seconds):
            async with MCPAdapter(lookup_server(run.lookups)) as adapter:
                agent = create_agent(
                    model,
                    await adapter.list_tools(),
                    system_prompt=NEXT_STEP_SYSTEM_PROMPT,
                    response_format=ToolStrategy(NextStepNote),
                    middleware=[_guard(run, self.model)],
                )
                # Tracing would send prompts to an outside service. It stays off here even if a
                # LANGSMITH_* or LANGCHAIN_* variable turns it on for the process.
                with tracing_context(enabled=False):
                    state = await agent.ainvoke(
                        {"messages": [("user", NEXT_STEP_START)]},
                        # A backstop only: _guard stops the run first.
                        {"recursion_limit": 10 * self.limits.ai_calls},
                    )
        return state.get("structured_response")

    def _gateway_model(self):
        return gateway_chat_model(self.model, self._timeout)


def _guard(run: _Run, model_name: str):
    """The checks around every AI call and every lookup, as LangChain middleware."""

    from langchain.agents.middleware import AgentMiddleware
    from langchain_core.messages import ToolMessage

    class Guard(AgentMiddleware):
        async def awrap_model_call(self, request, handler):
            if run.stop is not None:
                raise run.stop
            if run.ai_calls >= run.limits.ai_calls:
                raise run.halt("step_limit")
            if _estimated_tokens(request) > run.limits.tokens_per_call:
                raise run.halt("too_large")
            run.ai_calls += 1
            response = await _guarded_model_call(run, model_name, request, handler)
            for message in response.result:
                run.usage += _usage(message)
            return response

        async def awrap_tool_call(self, request, handler):
            async with run.one_at_a_time:
                if run.stop is not None:
                    raise run.stop
                call = request.tool_call
                name = call["name"]
                refused = run.refusal(name, call["args"])
                if refused:
                    return ToolMessage(refused, tool_call_id=call["id"], name=name, status="error")
                started = time.monotonic()
                try:
                    message = await handler(request)
                    reply = LookupReply.from_json(_text(message))
                except Exception as exc:
                    model_log.logger.warning(
                        "lookup FAILED name=%s error=%s", name, type(exc).__name__
                    )
                    reply = LookupReply(LookupStatus.FAILED)
                run.add(name, reply, started)
                if reply.status is LookupStatus.FAILED:
                    raise run.halt()
                return message

    return Guard()


async def _guarded_model_call(run: _Run, model_name: str, request, handler):
    """One AI call: retried once on a busy or failing service, never on the daily cap."""

    import anthropic

    for attempt in range(1 + MAX_TRANSPORT_RETRIES):
        started = time.monotonic()
        try:
            response = await handler(request)
        except anthropic.APIStatusError as exc:
            status = exc.status_code
            model_log.log_gateway_error(
                model_name,
                status,
                _gateway_error_type(exc),
                _ms(started),
                getattr(exc, "request_id", None),
            )
            if status == 429 and _gateway_header(exc, "x-should-retry") == "false":
                raise run.halt("daily_cap") from None
            if attempt < MAX_TRANSPORT_RETRIES and (status == 429 or status >= 500):
                await run.sleep(retry_delay(attempt))
                continue
            busy = status == 429 or status >= 500
            raise run.halt("busy" if busy else "refused_by_service") from None
        except anthropic.APIConnectionError as exc:  # includes timeouts; never retried
            model_log.log_gateway_unreachable(model_name, exc, _ms(started))
            raise run.halt("no_response") from None
        model_log.logger.info("next-step AI call %d OK time=%dms", run.ai_calls, _ms(started))
        return response
    raise AssertionError("unreachable")  # pragma: no cover


def _text(message: Any) -> str:
    content = getattr(message, "content", "")
    if isinstance(content, str):
        return content
    return "".join(
        block.get("text", "")
        for block in content
        if isinstance(block, dict) and block.get("type") == "text"
    )


def _estimated_tokens(request: Any) -> int:
    chars = len(NEXT_STEP_SYSTEM_PROMPT) + sum(
        len(name) + len(lookup.description) for name, lookup in LOOKUPS.items()
    )
    for message in request.messages:
        chars += len(_text(message)) + len(str(getattr(message, "tool_calls", "") or ""))
    return chars // CHARS_PER_TOKEN_ESTIMATE + GATEWAY_MAX_TOKENS


def _usage(message: Any) -> TokenUsage:
    counts = getattr(message, "usage_metadata", None)
    if not counts:
        # Not an AI reply (LangChain adds a closing tool message), or no counts were sent.
        is_ai = getattr(message, "type", "") == "ai"
        return TokenUsage(calls=1 if is_ai else 0)
    details = counts.get("input_token_details") or {}
    read, write = details.get("cache_read") or 0, details.get("cache_creation") or 0
    return TokenUsage(
        input_tokens=max(0, counts.get("input_tokens", 0) - read - write),
        output_tokens=counts.get("output_tokens", 0),
        cache_read_tokens=read,
        cache_write_tokens=write,
    )
