"""Configurable OTLP metrics with bounded labels and no applicant content."""

from typing import Literal

from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource

from ai_act.settings import Settings

Service = Literal["api", "worker", "archiver"]


class Telemetry:
    def __init__(self, endpoint: str, service: Service, environment: str) -> None:
        exporter = OTLPMetricExporter(endpoint=endpoint.rstrip("/") + "/v1/metrics", timeout=3)
        self.provider = MeterProvider(
            resource=Resource(
                {
                    "service.name": "ai-act-as-code-" + service,
                    "deployment.environment.name": environment,
                }
            ),
            metric_readers=[
                PeriodicExportingMetricReader(
                    exporter,
                    export_interval_millis=10000,
                    export_timeout_millis=3500,
                )
            ],
        )
        meter = self.provider.get_meter("ai_act")
        self.http_duration = meter.create_histogram("aac.http.duration", unit="s")
        self.job_attempts = meter.create_counter("aac.job.attempts")
        self.archive_batches = meter.create_counter("aac.archive.batches")
        self.archive_lag = meter.create_histogram("aac.archive.lag", unit="s")
        self.inference_tokens = meter.create_counter("aac.inference.tokens")

    def close(self) -> None:
        self.provider.shutdown(timeout_millis=4000)


def telemetry_for(settings: Settings, service: Service) -> Telemetry | None:
    endpoint = settings.otel_base_url
    if not endpoint:
        return None
    return Telemetry(endpoint, service, settings.environment)
