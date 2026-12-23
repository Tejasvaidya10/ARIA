from fastapi import FastAPI
from prometheus_fastapi_instrumentator import Instrumentator

# The library default stops at one second, which hides every LLM request.
LATENCY_BUCKETS = (0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 7.5, 10, 12.5, 15, 20, 25, 30, 35, 45, 60, 120)


def setup_metrics(app: FastAPI) -> None:
    """Instrument a FastAPI app with Prometheus metrics.

    Exposes /metrics endpoint that Prometheus can scrape.
    Automatically tracks request count, latency, and response size
    for all endpoints except health checks and the metrics endpoint itself.
    """
    Instrumentator(
        should_group_status_codes=True,
        excluded_handlers=["/health", "/ready", "/metrics"],
    ).instrument(app, latency_lowr_buckets=LATENCY_BUCKETS).expose(app, endpoint="/metrics")
