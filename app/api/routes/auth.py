from fastapi import APIRouter, Depends, Query

from app.api.dependencies import (
    bearer_token,
    container_dependency,
    current_user,
    require_admin,
)
from app.core.container import ApplicationContainer
from app.models.crm import LoginRequest, LoginResponse, User, UserCreate, UserUpdate

router = APIRouter(prefix="/v1/auth", tags=["auth"])
users_router = APIRouter(prefix="/v1/users", tags=["users"], dependencies=[Depends(require_admin)])


@router.get("/config")
def auth_config(container: ApplicationContainer = Depends(container_dependency)) -> dict:
    """What the sign-in page needs to know before anyone is signed in."""
    return {"demo_account": container.auth_service.demo_account}


@router.post("/login", response_model=LoginResponse)
def login(
    request: LoginRequest, container: ApplicationContainer = Depends(container_dependency)
) -> LoginResponse:
    return container.auth_service.login(request.username, request.password)


@router.post("/demo", response_model=LoginResponse)
def demo_login(
    persona: str = Query(default="member", max_length=16),
    container: ApplicationContainer = Depends(container_dependency),
) -> LoginResponse:
    """Enter as one of the two demo people: `member` asks for approvals, `lead` decides them."""
    return container.auth_service.demo_login(persona)


@router.get("/me", response_model=User)
def me(user: User = Depends(current_user)) -> User:
    return user


@router.post("/logout")
def logout(
    token: str = Depends(bearer_token),
    container: ApplicationContainer = Depends(container_dependency),
) -> dict[str, str]:
    container.auth_service.logout(token)
    return {"status": "signed_out"}


@users_router.get("", response_model=list[User])
def list_users(container: ApplicationContainer = Depends(container_dependency)) -> list[User]:
    return container.auth_service.list_users()


@users_router.post("", response_model=User, status_code=201)
def create_user(
    request: UserCreate, container: ApplicationContainer = Depends(container_dependency)
) -> User:
    return container.auth_service.create_user(request)


@users_router.patch("/{username}", response_model=User)
def update_user(
    username: str,
    request: UserUpdate,
    container: ApplicationContainer = Depends(container_dependency),
) -> User:
    return container.auth_service.update_user(username.strip().lower(), request)
