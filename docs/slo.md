# Service level objectives

These cover `POST /synthesize`, the request an underwriter waits for.

## Targets

| Objective | Target | Measured by |
|---|---|---|
| Availability | 99% of requests get an answer without a 5xx | `http_requests_total{job="llm", handler="/synthesize"}` |
| Latency | p95 under 25 seconds | `http_request_duration_seconds_bucket`, same labels |
| Completeness | under 5% of answers degraded | `aria_synthesis_total{outcome="degraded"}` |
| Estimated cost | under $0.04 per request | `aria_llm_estimated_cost_usd_total` over `aria_synthesis_total` |

Availability and completeness are separate on purpose. With the fallback in place, an LLM outage
leaves availability at 100%, so availability on its own would hide it.

## Where the numbers come from

**Latency.** The baseline before this work was p50 16.7 s and p95 20.3 s: one user for 150
seconds, 9 requests, `llama3.2:3b` on an Apple M4 with 16 GB. 25 seconds leaves some room above
that and stays under the 30 second request budget, so a run of timeouts shows up as a breach.
Nine requests is a small sample, and a hosted model would justify a much lower target.

**Cost.** A normal request uses roughly 1,100 input and 650 output tokens. At Claude Sonnet 4.6
list prices ($3 and $15 per million tokens,
[checked 2026-12-23](https://platform.claude.com/docs/en/about-claude/pricing)) that is about
$0.013. The alert is set at three times that. It is an estimate of what Claude would
cost: Ollama costs nothing to call, and different models count tokens differently.

**Availability.** 99% is a choice, not a measurement. One laptop and a few test runs can't
support a tighter claim.

## Error budget

99% allows 1 failed request in 100. The Grafana panel shows how much of that is left over 7 days,
which is also how long Prometheus keeps data. When it is spent, reliability fixes come before
new features.

## Alerts

All four use a 2 minute window and must hold for 30 seconds. They are defined in
`monitoring/prometheus/rules.yml`.

| Alert | Fires when | What to do |
|---|---|---|
| `SynthesisLatencyHigh` | p95 above 25 s | [runbook](runbook.md#synthesislatencyhigh) |
| `SynthesisErrorRateHigh` | more than 2% of requests fail | [runbook](runbook.md#synthesiserrorratehigh) |
| `SynthesisCostSpike` | estimated cost above $0.04 per request | [runbook](runbook.md#synthesiscostspike) |
| `SynthesisDegraded` | more than 5% of answers degraded | [runbook](runbook.md#synthesisdegraded) |

The windows are short because this runs at low, bursty traffic on one machine. With steady
production traffic, longer windows and burn-rate alerts would be less noisy.
