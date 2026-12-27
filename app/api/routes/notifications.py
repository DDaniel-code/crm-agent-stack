from fastapi import APIRouter, Depends, Query

from app.api.dependencies import container_dependency, current_user, require_admin
from app.core.container import ApplicationContainer
from app.core.exceptions import RecordNotFoundError
from app.models.approvals import Delivery, Notification
from app.models.crm import User

router = APIRouter(prefix="/v1/notifications", tags=["notifications"])


@router.get("", response_model=list[Notification])
def my_notifications(
    unread_only: bool = Query(default=False),
    user: User = Depends(current_user),
    container: ApplicationContainer = Depends(container_dependency),
) -> list[Notification]:
    return container.notification_service.inbox(user.username, unread_only=unread_only)


@router.get("/unread-count")
def unread_count(
    user: User = Depends(current_user),
    container: ApplicationContainer = Depends(container_dependency),
) -> dict[str, int]:
    return {"unread": container.notification_service.unread_count(user.username)}


@router.post("/read-all")
def mark_all_read(
    user: User = Depends(current_user),
    container: ApplicationContainer = Depends(container_dependency),
) -> dict[str, int]:
    return {"marked": container.notification_service.mark_read(user.username)}


@router.post("/{notification_id}/read")
def mark_read(
    notification_id: int,
    user: User = Depends(current_user),
    container: ApplicationContainer = Depends(container_dependency),
) -> dict[str, int]:
    # Someone else's notification looks the same as one that does not exist.
    if container.notification_service.mark_read(user.username, notification_id) == 0:
        raise RecordNotFoundError(f"Notification {notification_id} was not found")
    return {"marked": 1}


@router.get("/webhook", dependencies=[Depends(require_admin)])
def webhook_status(container: ApplicationContainer = Depends(container_dependency)) -> dict:
    """Whether the chat webhook is on, and what happened to the latest messages."""
    service = container.notification_service
    deliveries: list[Delivery] = service.deliveries()
    return {
        "enabled": service.webhook_enabled,
        "format": service.webhook_format,
        "problem": service.webhook_problem,
        "deliveries": [item.model_dump() for item in deliveries],
    }
