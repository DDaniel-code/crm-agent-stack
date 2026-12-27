from __future__ import annotations

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse

from app.api.dependencies import current_user, require_editor
from app.api.routes import (
    analysis,
    approvals,
    auth,
    chat,
    customers,
    feedback,
    health,
    notifications,
    operations,
    records,
)
from app.core.config import get_settings
from app.core.exceptions import (
    ApplicationError,
    AuthenticationError,
    ConflictError,
    CustomerNotFoundError,
    PermissionDeniedError,
    RecordNotFoundError,
)
from app.core.logging import configure_logging

configure_logging()
settings = get_settings()
app = FastAPI(
    title=settings.app_name,
    version="0.4.0",
    description="Customer records, retention risk and reviewed action plans",
)
signed_in = [Depends(current_user)]
app.include_router(health.router)
app.include_router(auth.router)
app.include_router(auth.users_router)
app.include_router(customers.router, dependencies=signed_in)
app.include_router(records.router, dependencies=signed_in)
app.include_router(analysis.router, dependencies=signed_in)
app.include_router(approvals.router, dependencies=signed_in)
app.include_router(notifications.router, dependencies=signed_in)
app.include_router(chat.router, dependencies=signed_in)
app.include_router(feedback.router, dependencies=[Depends(require_editor)])
app.include_router(operations.router, dependencies=signed_in)


def _error(status_code: int, exc: Exception, headers: dict[str, str] | None = None) -> JSONResponse:
    return JSONResponse(status_code=status_code, content={"detail": str(exc)}, headers=headers)


@app.exception_handler(AuthenticationError)
async def authentication_error_handler(request: Request, exc: AuthenticationError) -> JSONResponse:
    return _error(401, exc, {"WWW-Authenticate": "Bearer"})


@app.exception_handler(PermissionDeniedError)
async def permission_denied_handler(request: Request, exc: PermissionDeniedError) -> JSONResponse:
    return _error(403, exc)


@app.exception_handler(CustomerNotFoundError)
async def customer_not_found_handler(request: Request, exc: CustomerNotFoundError) -> JSONResponse:
    return _error(404, exc)


@app.exception_handler(RecordNotFoundError)
async def record_not_found_handler(request: Request, exc: RecordNotFoundError) -> JSONResponse:
    return _error(404, exc)


@app.exception_handler(ConflictError)
async def conflict_handler(request: Request, exc: ConflictError) -> JSONResponse:
    return _error(409, exc)


@app.exception_handler(ApplicationError)
async def application_error_handler(request: Request, exc: ApplicationError) -> JSONResponse:
    return _error(422, exc)
