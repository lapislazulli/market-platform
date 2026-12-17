"""App factory shared by every microservice: logging, /health, /metrics (Prometheus)."""
import logging
import time

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

from common.tracing import setup_tracing

REQS = Counter("http_requests_total", "HTTP requests", ["service", "method", "path", "status"])
LAT = Histogram("http_request_duration_seconds", "HTTP latency (s)", ["service", "method", "path"],
                buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5))


def create_app(service: str, title: str, description: str = "", **kwargs) -> FastAPI:
    logging.basicConfig(level=logging.INFO,
                        format=f"%(asctime)s %(levelname)s [{service}] %(name)s: %(message)s")
    app = FastAPI(title=title, description=description, version="1.0.0", **kwargs)
    setup_tracing(app, service)
    app.state.checks = {}  # name -> callable raising on failure (used by /health)

    @app.middleware("http")
    async def metrics_middleware(request: Request, call_next):
        start = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            route = request.scope.get("route")
            path = route.path if route else "unmatched"
            if path not in ("/metrics", "/health"):
                REQS.labels(service, request.method, path, str(status)).inc()
                LAT.labels(service, request.method, path).observe(time.perf_counter() - start)

    @app.get("/health", tags=["ops"])
    def health():
        """OK, or 'degraded' (HTTP 503) when a dependency check fails."""
        failed = {}
        for name, check in app.state.checks.items():
            try:
                check()
            except Exception as exc:  # noqa: BLE001 - report any dependency failure
                failed[name] = str(exc)[:120]
        body = {"service": service, "status": "degraded" if failed else "ok", "failed_checks": failed}
        return JSONResponse(body, status_code=503 if failed else 200)

    @app.get("/metrics", tags=["ops"], include_in_schema=False)
    def metrics():
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    return app
