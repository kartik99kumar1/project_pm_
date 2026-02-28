"""
ASGI middleware: correlation-ID injection, request logging.
"""
from __future__ import annotations

import time
import uuid

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

from app.core.logging import get_logger, set_correlation_id

logger = get_logger(__name__)


class CorrelationIDMiddleware(BaseHTTPMiddleware):
    """Propagates or generates X-Request-ID for every request."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        cid = request.headers.get("X-Request-ID", str(uuid.uuid4()))
        set_correlation_id(cid)
        start = time.perf_counter()

        response = await call_next(request)

        elapsed = round((time.perf_counter() - start) * 1000, 2)
        response.headers["X-Request-ID"] = cid
        logger.info(
            "method=%s path=%s status=%d duration_ms=%s",
            request.method,
            request.url.path,
            response.status_code,
            elapsed,
        )
        return response
