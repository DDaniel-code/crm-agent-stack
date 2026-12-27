from fastapi import APIRouter, BackgroundTasks, Depends, Query

from app.api.dependencies import container_dependency, current_user
from app.core.container import ApplicationContainer
from app.models.approvals import Approval, ApprovalNote, ApprovalPolicy
from app.models.crm import User

router = APIRouter(prefix="/v1/approvals", tags=["approvals"])


@router.get("", response_model=list[Approval])
def list_approvals(
    view: str = Query(default="open", description="waiting, approved, open, closed or all"),
    customer_id: str | None = Query(default=None, max_length=32),
    limit: int = Query(default=200, ge=1, le=1000),
    user: User = Depends(current_user),
    container: ApplicationContainer = Depends(container_dependency),
) -> list[Approval]:
    return container.approval_service.list(user, view=view, customer_id=customer_id, limit=limit)


@router.get("/policy", response_model=ApprovalPolicy)
def approval_policy(
    container: ApplicationContainer = Depends(container_dependency),
) -> ApprovalPolicy:
    return container.approval_service.policy()


@router.get("/counts")
def approval_counts(
    container: ApplicationContainer = Depends(container_dependency),
) -> dict[str, int]:
    return container.approval_service.counts()


@router.get("/{ticket_id}", response_model=Approval)
def get_approval(
    ticket_id: int,
    user: User = Depends(current_user),
    container: ApplicationContainer = Depends(container_dependency),
) -> Approval:
    return container.approval_service.get(ticket_id, user)


def _act(action: str):
    def endpoint(
        ticket_id: int,
        background: BackgroundTasks,
        request: ApprovalNote | None = None,
        user: User = Depends(current_user),
        container: ApplicationContainer = Depends(container_dependency),
    ) -> Approval:
        note = request.note if request else ""
        result = getattr(container.approval_service, action)(ticket_id, user, note)
        # The webhook is called after the answer is sent, so a slow chat tool delays nobody.
        background.add_task(container.notification_service.deliver_queued)
        return result

    endpoint.__name__ = f"{action}_approval"
    return endpoint


# Who may do each of these is decided by the service: it depends on the request, not only the role.
for _action in ("approve", "reject", "cancel", "complete"):
    router.post(f"/{{ticket_id}}/{_action}", response_model=Approval)(_act(_action))
