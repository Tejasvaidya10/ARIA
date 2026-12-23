import asyncio
import random
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import structlog
from opentelemetry import trace
from opentelemetry.trace import SpanKind, StatusCode

from services.llm.config import LLMSettings
from services.llm.services import metrics
from services.llm.services.guardrails import CircuitBreaker, Deadline
from services.shared.exceptions import SynthesisError

logger = structlog.get_logger()
tracer = trace.get_tracer(__name__)

# Below this there is no point starting a call.
MIN_CALL_SECONDS = 0.5


@dataclass
class LLMReply:
    text: str
    input_tokens: int
    output_tokens: int
    raw: Any = None


class LLMCallError(SynthesisError):
    """An LLM call that produced nothing usable.

    `reason` is a short fixed string, safe to use as a metric label.
    """

    def __init__(self, reason: str, transient: bool = False) -> None:
        super().__init__(f"LLM call failed: {reason}")
        self.reason = reason
        self.transient = transient


class LLMGateway:
    """Every LLM call goes through here, whichever provider makes it.

    Applies the time budget, retries and circuit breaker, and records the span
    and metrics. Spans carry the model, sizes and status, never prompt text.
    """

    def __init__(self, provider: str, model: str, settings: LLMSettings) -> None:
        self.provider = provider
        self.model = model
        self.settings = settings
        self.breaker = CircuitBreaker(
            failure_threshold=settings.breaker_failure_threshold,
            recovery_time=settings.breaker_recovery_seconds,
            on_change=metrics.track_breaker,
        )

    async def call(
        self, send: Callable[[float], Awaitable[LLMReply]], deadline: Deadline
    ) -> LLMReply:
        """Run `send`, which gets the seconds it may take and returns the reply."""
        attempt = 1
        while True:
            try:
                return await self._attempt(send, deadline, attempt)
            except LLMCallError as exc:
                if not exc.transient or attempt >= self.settings.llm_max_attempts:
                    raise
                pause = random.uniform(0.2, 0.5 * 2**attempt)
                if deadline.remaining() < pause + MIN_CALL_SECONDS:
                    raise
                await logger.awarning("llm_retry", reason=exc.reason, attempt=attempt)
                await asyncio.sleep(pause)
                attempt += 1

    async def _attempt(
        self, send: Callable[[float], Awaitable[LLMReply]], deadline: Deadline, attempt: int
    ) -> LLMReply:
        # hold back a little so there is still time to build the fallback
        allowed = deadline.share(self.settings.request_timeout, reserve=0.5)
        if allowed < MIN_CALL_SECONDS:
            raise self._failed("budget_exhausted")
        if not self.breaker.acquire():
            raise self._failed("circuit_open")

        with tracer.start_as_current_span(
            f"chat {self.model}",
            kind=SpanKind.CLIENT,
            record_exception=False,
            set_status_on_exception=False,
            attributes={
                "gen_ai.operation.name": "chat",
                "gen_ai.provider.name": self.provider,
                "gen_ai.request.model": self.model,
                "aria.llm.attempt": attempt,
            },
        ) as span:
            start = time.perf_counter()
            settled = False
            try:
                async with asyncio.timeout(allowed):
                    reply = await send(allowed)
                self.breaker.record_success()
                settled = True
            except (LLMCallError, TimeoutError) as exc:
                self.breaker.record_failure()
                settled = True
                failure = exc if isinstance(exc, LLMCallError) else LLMCallError("timeout")
                self._failed(failure.reason)
                span.set_attribute("error.type", failure.reason)
                span.set_status(StatusCode.ERROR, failure.reason)
                raise failure from exc
            finally:
                if not settled:
                    self.breaker.release()
                metrics.llm_latency.labels(self.provider, self.model).observe(
                    time.perf_counter() - start
                )

            span.set_attribute("gen_ai.usage.input_tokens", reply.input_tokens)
            span.set_attribute("gen_ai.usage.output_tokens", reply.output_tokens)
            self._record_usage(reply)
            return reply

    def _failed(self, reason: str) -> LLMCallError:
        metrics.llm_calls.labels(self.provider, self.model, reason).inc()
        return LLMCallError(reason)

    def _record_usage(self, reply: LLMReply) -> None:
        metrics.llm_calls.labels(self.provider, self.model, "ok").inc()
        tokens = metrics.llm_tokens
        tokens.labels(self.provider, self.model, "input").inc(reply.input_tokens)
        tokens.labels(self.provider, self.model, "output").inc(reply.output_tokens)
        cost = (
            reply.input_tokens * self.settings.price_input_per_mtok
            + reply.output_tokens * self.settings.price_output_per_mtok
        ) / 1_000_000
        metrics.llm_cost.labels(self.settings.priced_as).inc(cost)
