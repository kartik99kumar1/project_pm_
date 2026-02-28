"""
Custom exception classes and FastAPI global exception handlers.
"""
from __future__ import annotations

from typing import Any, Optional

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.core.logging import get_correlation_id, get_logger

logger = get_logger(__name__)


# ── Custom Exceptions ──────────────────────────────────────────────
class AppError(Exception):
    """Base application error."""

    def __init__(self, code: str, message: str, status_code: int = 500, details: Any = None):
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details
        super().__init__(message)


class NotFoundError(AppError):
    def __init__(self, entity: str, entity_id: Any):
        super().__init__("NOT_FOUND", f"{entity} '{entity_id}' not found", 404)


class ConflictError(AppError):
    def __init__(self, message: str):
        super().__init__("CONFLICT", message, 409)


class ForbiddenError(AppError):
    def __init__(self, message: str = "Forbidden"):
        super().__init__("FORBIDDEN", message, 403)


class DockerExecutionError(AppError):
    def __init__(self, message: str, details: Any = None):
        super().__init__("DOCKER_EXEC_ERROR", message, 500, details)


class GitOperationError(AppError):
    def __init__(self, message: str, details: Any = None):
        super().__init__("GIT_ERROR", message, 500, details)


class ValidationPipelineError(AppError):
    def __init__(self, message: str, details: Any = None):
        super().__init__("VALIDATION_ERROR", message, 422, details)


# ── Envelope builder ───────────────────────────────────────────────
def _envelope(
    success: bool,
    data: Any = None,
    error: Optional[dict] = None,
    status_code: int = 200,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "success": success,
            "data": data,
            "error": error,
            "request_id": get_correlation_id(),
        },
    )


# ── Handler registration ──────────────────────────────────────────
def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(request: Request, exc: AppError) -> JSONResponse:
        logger.warning("AppError: %s – %s", exc.code, exc.message)
        return _envelope(
            False,
            error={"code": exc.code, "message": exc.message, "details": exc.details},
            status_code=exc.status_code,
        )

    @app.exception_handler(HTTPException)
    async def _http_error(request: Request, exc: HTTPException) -> JSONResponse:
        return _envelope(
            False,
            error={"code": "HTTP_ERROR", "message": str(exc.detail), "details": None},
            status_code=exc.status_code,
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = []
        for err in exc.errors():
            errors.append({
                "loc": [str(loc) for loc in err.get("loc", [])],
                "msg": str(err.get("msg", "")),
                "type": str(err.get("type", "")),
            })
        return _envelope(
            False,
            error={"code": "VALIDATION_ERROR", "message": "Request validation failed", "details": errors},
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        )

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled exception")
        return _envelope(
            False,
            error={"code": "INTERNAL_ERROR", "message": "An unexpected error occurred", "details": None},
            status_code=500,
        )
