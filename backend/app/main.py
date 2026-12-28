import logging
import time
import uuid
import re

import redis
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from starlette.exceptions import HTTPException

from .api import (activity, admin, analytics, auth, broker_comms, documents,
                  intelligence, passports, reconciliation, workflow)
from .core.config import get_settings
from .core.context import client_ip, correlation_id, setup_logging
from .core.db import engine
from .core.errors import AppError

log = logging.getLogger("tradesure")


def error(status: int, code: str, message: str, details=None) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {
        "code": code, "message": message, "details": details,
        "correlation_id": correlation_id.get()}})


def create_app() -> FastAPI:
    settings = get_settings()
    from .extraction import ocr

    ocr.configure(settings.tesseract_cmd, settings.tessdata_prefix, settings.tessdata_best_dir)
    setup_logging()
    production = settings.environment == "production"
    app = FastAPI(title="TradeSure AI API", version="1.0.0",
                  description="Trade confirmation reconciliation",
                  openapi_url=None if production else "/api/openapi.json",
                  docs_url=None if production else "/api/docs", redoc_url=None)

    @app.middleware("http")
    async def context(request: Request, call_next):
        supplied = request.headers.get("x-correlation-id", "")
        trace = supplied if re.fullmatch(r"[\w-]{8,64}", supplied) else str(uuid.uuid4())
        correlation_id.set(trace)
        client_ip.set(request.client.host if request.client else None)
        limit = (settings.max_upload_mb + 2) * 1024 * 1024
        started = time.perf_counter()
        try:
            try:
                length = int(request.headers.get("content-length") or 0)
            except ValueError:
                length = -1
            if length < 0:
                response = error(400, "INVALID_CONTENT_LENGTH", "Invalid Content-Length header")
            elif length > limit:
                response = error(413, "FILE_TOO_LARGE", "The request is too large")
            else:
                response = await call_next(request)
        except OperationalError as exc:
            log.error("database unavailable", extra={"fields": {"exception_type": type(exc).__name__}})
            response = error(503, "DATABASE_UNAVAILABLE", "The database is unavailable. Try again.")
        except Exception as exc:
            log.error("unhandled error", extra={"fields": {"exception_type": type(exc).__name__}})
            response = error(500, "INTERNAL_ERROR", "Something went wrong. Quote the reference id.")
        response.headers.update({
            "X-Correlation-ID": trace, "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
            "Cache-Control": "no-store",
            "Cross-Origin-Resource-Policy": "same-origin",
            "Permissions-Policy": "camera=(), microphone=(), geolocation=()"})
        if production:
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        if not request.url.path.startswith("/api/docs"):
            response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
        log.info("request", extra={"fields": {
            "method": request.method, "path": request.url.path, "status": response.status_code,
            "ms": round((time.perf_counter() - started) * 1000, 1)}})
        return response

    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins.split(","),
                       allow_credentials=True, allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                       allow_headers=["Authorization", "Content-Type", "X-Requested-With",
                                      "Idempotency-Key", "X-Correlation-ID"],
                       expose_headers=["Content-Disposition", "X-Correlation-ID"])

    @app.exception_handler(AppError)
    async def app_error(request, exc: AppError):
        return error(exc.status, exc.code, exc.message, exc.details)

    @app.exception_handler(RequestValidationError)
    async def validation(request, exc: RequestValidationError):
        details = [{"field": ".".join(map(str, e["loc"][1:])), "message": e["msg"]}
                   for e in exc.errors()]
        return error(422, "VALIDATION_ERROR", "Check the highlighted values", details)

    @app.exception_handler(HTTPException)
    async def http_error(request, exc: HTTPException):
        return error(exc.status_code, "HTTP_ERROR", str(exc.detail))

    for module in (auth, documents, reconciliation, workflow, admin, activity, passports,
                   intelligence, broker_comms, analytics):
        app.include_router(module.router, prefix="/api/v1")

    @app.get("/health/live", tags=["Health"])
    def live():
        return {"status": "ok"}

    @app.get("/health/ready", tags=["Health"])
    def ready():
        checks = {}
        try:
            with engine.connect() as connection:
                connection.execute(text("SELECT 1"))
            checks["database"] = "ok"
        except Exception:
            checks["database"] = "unavailable"
        try:
            redis.Redis.from_url(settings.redis_url, socket_connect_timeout=1).ping()
            checks["queue"] = "ok"
        except redis.RedisError:
            checks["queue"] = "unavailable"
        try:
            if settings.storage_backend == "local":
                from pathlib import Path
                Path(settings.storage_path).mkdir(parents=True, exist_ok=True)
            checks["storage"] = "ok"
        except Exception:
            checks["storage"] = "unavailable"
        healthy = all(v == "ok" for v in checks.values())
        return JSONResponse(status_code=200 if healthy else 503, content=checks)

    return app


app = create_app()
