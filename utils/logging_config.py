from __future__ import annotations

import logging
import time
import uuid
from typing import TYPE_CHECKING

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

if TYPE_CHECKING:
    from core.config.settings import Settings


class SuppressUvicornWsNoiseFilter(logging.Filter):
    """Hide uvicorn's per-connection WebSocket INFO lines (accepted / open / closed)."""

    def filter(self, record: logging.LogRecord) -> bool:
        if record.levelno > logging.INFO:
            return True
        msg = record.getMessage()
        if "WebSocket" in msg and "[accepted]" in msg:
            return False
        stripped = msg.strip()
        if stripped in ("connection open", "connection closed"):
            return False
        return True


_uvicorn_ws_noise_filters_attached = False


def attach_uvicorn_ws_noise_filters() -> None:
    """Call from app lifespan so it runs after uvicorn configures logging."""
    global _uvicorn_ws_noise_filters_attached
    if _uvicorn_ws_noise_filters_attached:
        return
    flt = SuppressUvicornWsNoiseFilter()
    for name in ("uvicorn.error", "uvicorn.access"):
        logging.getLogger(name).addFilter(flt)
    _uvicorn_ws_noise_filters_attached = True


def configure_logging(settings: Settings) -> None:
    level_name = settings.effective_log_level()
    level = getattr(logging, level_name, logging.INFO)

    handler = logging.StreamHandler()
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s")
    )

    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)

    logging.getLogger("uvicorn.access").setLevel(logging.WARNING if level > logging.DEBUG else logging.DEBUG)
    logging.getLogger("uvicorn.error").setLevel(level)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("pymongo").setLevel(logging.WARNING)


def _should_skip_request_log(method: str, path: str) -> bool:
    if method == "OPTIONS":
        return True
    if path == "/health" or path.startswith("/health/"):
        return True
    if path.startswith("/assets/"):
        return True
    return False


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, logger: logging.Logger | None = None) -> None:
        super().__init__(app)
        self._log = logger or logging.getLogger("hydrodrags.request")

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        request_id = str(uuid.uuid4())
        path = request.url.path
        if _should_skip_request_log(request.method, path):
            response = await call_next(request)
            response.headers["X-Request-ID"] = request_id
            return response

        start = time.perf_counter()
        response = await call_next(request)
        duration_ms = int((time.perf_counter() - start) * 1000)
        response.headers["X-Request-ID"] = request_id
        line = "%s %s -> %s %dms" % (
            request.method,
            path,
            response.status_code,
            duration_ms,
        )
        # 404 at DEBUG: internet scanners hammer random PHP/WP paths; WARNING would flood logs.
        if response.status_code == 404:
            self._log.debug(line)
        elif response.status_code >= 400:
            self._log.warning(line)
        else:
            self._log.info(line)
        return response
