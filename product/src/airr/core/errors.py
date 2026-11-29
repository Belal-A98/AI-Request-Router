"""Public API error contract and exception mapping."""

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException

from .problem import APIProblem


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        code = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}.get(exc.status_code, "HTTP_ERROR")
        return JSONResponse(
            status_code=exc.status_code,
            headers=exc.headers,
            content={
                "error": {"code": code, "message": "The requested operation is unavailable"},
                "trace_id": getattr(request.state, "trace_id", None),
            },
        )

    @app.exception_handler(SQLAlchemyError)
    async def storage_error(request: Request, exc: SQLAlchemyError):
        return JSONResponse(
            status_code=503,
            content={
                "error": {"code": "DEPENDENCY_UNAVAILABLE", "message": "Storage is unavailable"},
                "trace_id": getattr(request.state, "trace_id", None),
            },
        )

    @app.exception_handler(APIProblem)
    async def api_problem(request: Request, exc: APIProblem):
        error_payload: dict = {"code": exc.code, "message": exc.message}
        if exc.details:
            error_payload["details"] = exc.details
        return JSONResponse(
            status_code=exc.status,
            headers=exc.headers,
            content={
                "error": error_payload,
                "trace_id": request.state.trace_id,
            },
        )

    @app.exception_handler(RequestValidationError)
    async def invalid_input(request: Request, exc: RequestValidationError):
        return JSONResponse(
            status_code=422,
            content={
                "error": {"code": "INVALID_INPUT", "message": "Invalid request fields"},
                "trace_id": request.state.trace_id,
            },
        )
