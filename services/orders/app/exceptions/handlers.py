"""Common error format: {"detail": "...", "code": "..."}."""
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.exceptions.errors import DomainError


async def domain_error_handler(_request: Request, exc: DomainError) -> JSONResponse:
    return JSONResponse({"detail": exc.detail, "code": exc.code}, status_code=exc.status_code)


def register(app: FastAPI) -> None:
    app.add_exception_handler(DomainError, domain_error_handler)
