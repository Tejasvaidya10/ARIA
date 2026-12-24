from prometheus_client import Counter, Gauge, Histogram

from services.llm.services.guardrails import BreakerState

syntheses = Counter(
    "aria_synthesis_total",
    "Synthesis requests by outcome: full, rejected (narrative replaced), degraded or failed",
    ["outcome"],
)
degraded_reasons = Counter(
    "aria_degraded_reason_total",
    "Why a response was served degraded",
    ["reason"],
)
llm_calls = Counter(
    "aria_llm_calls_total",
    "LLM calls by result",
    ["provider", "model", "status"],
)
llm_latency = Histogram(
    "aria_llm_latency_seconds",
    "Time spent waiting on the LLM",
    ["provider", "model"],
    buckets=(0.5, 1, 2.5, 5, 7.5, 10, 12.5, 15, 20, 25, 30, 35, 45, 60, 120),
)
llm_tokens = Counter(
    "aria_llm_tokens_total",
    "Tokens reported by the LLM",
    ["provider", "model", "direction"],
)
llm_cost = Counter(
    "aria_llm_estimated_cost_usd_total",
    "Estimated cost from token counts and the list prices of priced_as",
    ["priced_as"],
)
tool_calls = Counter(
    "aria_tool_calls_total",
    "Tool calls by result: ok, timeout, error or invalid",
    ["tool", "status"],
)
breaker_state = Gauge(
    "aria_llm_breaker_state",
    "LLM circuit breaker: 0 closed, 1 half open, 2 open",
)


def track_breaker(state: BreakerState) -> None:
    breaker_state.set(state.value)
