from collections.abc import Callable

from fastapi import Depends, Header

from app.core.container import ApplicationContainer, get_container
from app.core.exceptions import AuthenticationError, PermissionDeniedError
from app.models.crm import User


def container_dependency() -> ApplicationContainer:
    return get_container()


def bearer_token(authorization: str | None = Header(default=None)) -> str:
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise AuthenticationError("Sign in to continue")
    return token.strip()


def current_user(
    token: str = Depends(bearer_token),
    container: ApplicationContainer = Depends(container_dependency),
) -> User:
    return container.auth_service.user_for_token(token)


def require_role(minimum_role: str) -> Callable[..., User]:
    def check(user: User = Depends(current_user)) -> User:
        if not user.can(minimum_role):
            raise PermissionDeniedError(f"This needs the {minimum_role} role; you are a {user.role}")
        return user

    return check


require_editor = require_role("editor")
require_admin = require_role("admin")
