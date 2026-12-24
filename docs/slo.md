# Service level objectives

These cover `POST /synthesize`, the request an underwriter waits for.

## Targets

| Objective | Target | Measured by |
|---|---|---|
| Availability | 99% of requests get an answer without a 5xx | `http_requests_total{job="llm", handler="/synthesize"}` |
| Latency | p95 under 35 seconds | `http_request_duration_seconds_bucket`, same labels |
| Completeness | under 5% of answers degraded by an outage | `aria_synthesis_total{outcome="degraded"}` |
| Narrative quality | under 30% of narratives rejected for a wrong tier or dollar amount | `aria_synthesis_total{outcome="rejected"}` |
| Estimated cost | under $0.04 per request | `aria_llm_estimated_cost_usd_total` over `aria_synthesis_total` |

Availability and completeness are separate on purpose. With the fallback in place, an LLM outage
leaves availability at 100%, so availability on its own would hide it. Rejected narratives are counted
apart from outages, because a small model has some all the time.

## Where the numbers come from

**Latency.** Measured with one user on `llama3.2:3b`, on a fanless Apple M4 with 16 GB:

| Run | Requests | p50 | Slowest |
|---|---|---|---|
| Original code, Mac cool | 9 | 16.7 s | 20.5 s |
| Original code, Mac warm | 7 | 24.4 s | 32.4 s (failed) |
| New code, Mac warm | 7 | 19.8 s | 30.2 s (cut off, answered degraded) |

The Mac slows down by about half under sustained load, and the original 30 second LLM timeout
was already cutting off normal requests then. So the budget is now 45 seconds and the target sits at
35, above the slowest normal answer and below the budget, where a run of timeouts would land. The
old and new code are equally fast within the noise. These samples are small, and a hosted model
would justify a much lower target.

**Cost.** A normal request uses roughly 900 input and 640 output tokens. At Claude Sonnet 4.6
list prices ($3 and $15 per million tokens,
[checked 2026-12-23](https://platform.claude.com/docs/en/about-claude/pricing)) that is about
$0.012. The alert is set at three times that. It is an estimate of what Claude would
cost: Ollama costs nothing to call, and different models count tokens differently.

**Availability.** 99% is a choice, not a measurement. One laptop and a few test runs can't
support a tighter claim.

## Error budget

99% allows 1 failed request in 100. The Grafana panel shows how much of that is left over 7 days,
which is also how long Prometheus keeps data. When it is spent, reliability fixes come before
new features.

## Alerts

The first four use a 2 minute window, `NarrativesRejected` uses 30 minutes, and all must hold for 30
seconds. They are defined in
`monitoring/prometheus/rules.yml`.

| Alert | Fires when | What to do |
|---|---|---|
| `SynthesisLatencyHigh` | p95 above 35 s | [runbook](runbook.md#synthesislatencyhigh) |
| `SynthesisErrorRateHigh` | more than 2% of requests fail | [runbook](runbook.md#synthesiserrorratehigh) |
| `SynthesisCostSpike` | estimated cost above $0.04 per request | [runbook](runbook.md#synthesiscostspike) |
| `SynthesisDegraded` | more than 5% of answers degraded | [runbook](runbook.md#synthesisdegraded) |
| `NarrativesRejected` | more than 30% of at least 20 narratives rejected | [runbook](runbook.md#narrativesrejected) |

The windows are short because this runs at low, bursty traffic on one machine. With steady
production traffic, longer windows and burn-rate alerts would be less noisy.
