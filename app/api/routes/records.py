"""Contacts and follow-ups addressed by their own id."""

from fastapi import APIRouter, Depends

from app.api.dependencies import container_dependency, require_editor
from app.core.container import ApplicationContainer
from app.models.crm import Contact, ContactInput, FollowUp, User

router = APIRouter(prefix="/v1", tags=["records"])


@router.put("/contacts/{contact_id}", response_model=Contact)
def update_contact(
    contact_id: int,
    request: ContactInput,
    user: User = Depends(require_editor),
    container: ApplicationContainer = Depends(container_dependency),
) -> Contact:
    return container.engagement_service.update_contact(contact_id, request, user)


@router.delete("/contacts/{contact_id}")
def delete_contact(
    contact_id: int,
    user: User = Depends(require_editor),
    container: ApplicationContainer = Depends(container_dependency),
) -> dict[str, str]:
    container.engagement_service.delete_contact(contact_id)
    return {"status": "deleted"}


@router.get("/follow-ups/open", response_model=list[FollowUp])
def open_next_steps(
    container: ApplicationContainer = Depends(container_dependency),
) -> list[FollowUp]:
    """Next steps that nobody has marked done, soonest due first."""
    return container.engagement_service.open_next_steps()


@router.post("/follow-ups/{follow_up_id}/complete", response_model=FollowUp)
def complete_next_step(
    follow_up_id: int,
    user: User = Depends(require_editor),
    container: ApplicationContainer = Depends(container_dependency),
) -> FollowUp:
    return container.engagement_service.complete_next_step(follow_up_id, user)
