# Architecture

## Services

```mermaid
flowchart LR
    client[Client] -->|PDF| ingestion["ingestion :8000<br/>PySpark, spaCy"]
    client -->|entities, text| llm["llm :8003<br/>orchestrator"]
    llm -->|/predict| prediction["prediction :8001<br/>XGBoost, SHAP"]
    llm -->|/search| rag["rag :8002<br/>FAISS, MiniLM"]
    llm -->|chat| provider{{"LLM provider<br/>Ollama or Claude"}}
```

There is no separate API gateway service. The client calls `ingestion` to turn a PDF into
entities, then sends those entities to `llm`, which does the rest. `llm` is the orchestrator:
it owns the time budget, the fallback and the decision to call a response degraded.

The provider is Ollama by default. `LLM_PROVIDER=anthropic` switches to Claude, which picks
its own tool calls. Both go through the same gateway (`services/llm/services/llm_gateway.py`),
so budgets, retries, the breaker, spans and metrics behave the same for either one.

## Telemetry

```mermaid
flowchart LR
    services["4 services"] -->|OTLP spans| collector[OpenTelemetry Collector] --> jaeger["Jaeger :16686"]
    prometheus["Prometheus :9090"] -->|scrapes /metrics| services
    prometheus --> grafana["Grafana :3000"]
    jaeger --> grafana
```

Only traces go through the collector. The services already exposed Prometheus endpoints, so
Prometheus scrapes them directly instead of adding a second metrics path.

A synthesis trace contains the incoming request, one `execute_tool` span per tool, the HTTP
call under each tool with the downstream service's own span, and a `chat` span per LLM attempt.
Spans record the model, token counts, duration and status. They never record prompts,
narratives, entity values or other applicant details, and a test checks that.

To see ingestion and synthesis in one trace, send the same `traceparent` header on both calls.

## What happens when something fails

| Failure | Response | Marked as |
|---|---|---|
| LLM down, slow or returning nonsense | 200, narrative filled in from the risk score | `degraded: true`, reason `llm_*` |
| Retriever down or returning nonsense | 200, no similar cases | `degraded: true`, reason `similar_cases_unavailable` |
| Risk scorer down or returning nonsense | 503 | an error, because ARIA never makes up a score |

The order of defences on each call:

1. **Time budget.** A request has `LLM_REQUEST_BUDGET` seconds (45). Tools get up to 5 of them,
   the LLM gets what is left minus half a second to build the fallback.
2. **Retries.** Tools get 3 attempts and the LLM gets 2, with random backoff, and only for
   connection errors and 5xx (plus 429 from the LLM). An LLM timeout is not retried because the
   budget is already spent.
3. **Circuit breaker.** Three LLM failures in a row stop all LLM calls for 15 seconds. Then one
   request at a time tests it, and two successes close it.
4. **Output checks.** Tool replies and narratives must match a schema before they are used.
   A narrative must also state the scorer's tier and no other, or the template replaces it
   (`services/llm/services/score_check.py`).

## Submission intake (Terraform)

`infra/terraform` defines API Gateway, one Lambda, an S3 bucket and IAM. The Lambda validates a
submission and stores it under `submissions/YYYY/MM/DD/`. It runs on LocalStack only and isn't
connected to the services above, which stay in Docker Compose.
