"""Shared FastAPI app factory with /health, /ready, /metrics, and JSON logging."""

from __future__ import annotations

import json
import logging
import time
from collections import defaultdict
from collections.abc import Callable
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse
from starlette.middleware.base import RequestResponseEndpoint


class MetricsRegistry:
    """Thread-safe lightweight in-process Prometheus + JSON metrics store."""

    def __init__(self, service_name: str) -> None:
        self.service_name = service_name
        self.counters: dict[str, float] = defaultdict(float)
        self.histograms: dict[str, list[float]] = defaultdict(list)

    def inc(self, name: str, value: float = 1.0) -> None:
        self.counters[name] += value

    def observe(self, name: str, value: float) -> None:
        bucket = self.histograms[name]
        bucket.append(value)
        if len(bucket) > 1000:
            del bucket[:500]

    def to_prometheus(self) -> str:
        lines: list[str] = []
        for k, v in sorted(self.counters.items()):
            metric = f"{self.service_name}_{k}".replace("-", "_")
            lines.append(f"# TYPE {metric} counter")
            lines.append(f"{metric} {v}")
        for k, vals in sorted(self.histograms.items()):
            metric = f"{self.service_name}_{k}_ms".replace("-", "_")
            avg = sum(vals) / len(vals) if vals else 0.0
            lines.append(f"# TYPE {metric}_avg gauge")
            lines.append(f"{metric}_avg {avg:.2f}")
            lines.append(f"{metric}_count {len(vals)}")
        return "\n".join(lines) + "\n"

    def to_dict(self) -> dict[str, Any]:
        return {
            "service": self.service_name,
            "counters": dict(self.counters),
            "latency_avg_ms": {
                k: round(sum(v) / len(v), 2) if v else 0.0 for k, v in self.histograms.items()
            },
        }


def configure_json_logging(service_name: str) -> logging.Logger:
    logger = logging.getLogger(service_name)
    if not logger.handlers:
        handler = logging.StreamHandler()
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    return logger


def create_service_app(
    service_name: str,
    title: str,
    readiness_check: Callable[[], bool] | None = None,
    lifespan: Any = None,
) -> tuple[FastAPI, MetricsRegistry, logging.Logger]:
    """Create a FastAPI app with standard /health, /ready, /metrics, and timing middleware."""
    metrics = MetricsRegistry(service_name)
    logger = configure_json_logging(service_name)

    @asynccontextmanager
    async def default_lifespan(_app: FastAPI):
        yield

    app = FastAPI(title=title, version="1.0.0", lifespan=lifespan or default_lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def record_request_metrics(
        request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        start = time.perf_counter()
        metrics.inc("http_requests_total")
        try:
            response: Response = await call_next(request)
            elapsed_ms = (time.perf_counter() - start) * 1000.0
            metrics.observe("http_request_duration", elapsed_ms)
            if response.status_code >= 500:
                metrics.inc("http_errors_total")
            return response
        except Exception as exc:
            metrics.inc("http_errors_total")
            logger.error(json.dumps({"service": service_name, "error": str(exc)}))
            raise

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "alive", "service": service_name}

    @app.get("/ready")
    def ready(response: Response) -> dict[str, Any]:
        ok = True if readiness_check is None else readiness_check()
        if not ok:
            response.status_code = 503
        return {"ready": ok, "service": service_name}

    @app.get("/metrics")
    def get_metrics(format: str = "prometheus") -> Response:
        if format == "json":
            return Response(
                content=json.dumps(metrics.to_dict()),
                media_type="application/json",
            )
        return PlainTextResponse(metrics.to_prometheus(), media_type="text/plain")

    return app, metrics, logger
