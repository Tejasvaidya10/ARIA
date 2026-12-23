from functools import lru_cache

import httpx
from fastapi import FastAPI
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.sdk.resources import SERVICE_NAME, SERVICE_NAMESPACE, Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from pydantic_settings import BaseSettings, SettingsConfigDict


class TelemetrySettings(BaseSettings):
    """Uses the standard OTEL_ variable names so any collector setup works unchanged."""

    model_config = SettingsConfigDict(env_prefix="OTEL_", env_file=".env", extra="ignore")

    exporter_otlp_endpoint: str = ""


@lru_cache
def _install_exporter(service_name: str, endpoint: str) -> None:
    provider = TracerProvider(
        resource=Resource.create({SERVICE_NAME: service_name, SERVICE_NAMESPACE: "aria"})
    )
    exporter = OTLPSpanExporter(endpoint=f"{endpoint.rstrip('/')}/v1/traces")
    provider.add_span_processor(BatchSpanProcessor(exporter))
    trace.set_tracer_provider(provider)


def setup_tracing(app: FastAPI, service_name: str) -> None:
    """Trace incoming requests. Spans are dropped unless an OTLP endpoint is set."""
    endpoint = TelemetrySettings().exporter_otlp_endpoint
    if endpoint:
        _install_exporter(service_name, endpoint)
    FastAPIInstrumentor.instrument_app(
        app, excluded_urls="health,ready,metrics", exclude_spans=["receive", "send"]
    )


def trace_client(client: httpx.AsyncClient) -> httpx.AsyncClient:
    """Trace outgoing calls and forward the trace context in their headers."""
    HTTPXClientInstrumentor.instrument_client(client)
    return client


def current_trace_id() -> str:
    context = trace.get_current_span().get_span_context()
    return trace.format_trace_id(context.trace_id) if context.is_valid else ""
