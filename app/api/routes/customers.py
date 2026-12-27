from fastapi import APIRouter, Depends, Query
from fastapi.responses import PlainTextResponse

from app.api.dependencies import container_dependency, require_editor
from app.core.container import ApplicationContainer
from app.models.crm import (
    SEGMENTS,
    Contact,
    ContactInput,
    CustomerChange,
    CustomerCreate,
    CustomerInput,
    FollowUp,
    FollowUpInput,
    ImportBatch,
    ImportRequest,
    ImportResult,
    User,
)
from app.models.domain import CustomerProfile
from app.services.customer_service import import_template

router = APIRouter(prefix="/v1/customers", tags=["customers"])


@router.get("/high-risk")
def high_risk_customers(
    limit: int = Query(default=10, ge=1, le=100),
    container: ApplicationContainer = Depends(container_dependency),
) -> list[dict]:
    profiles = [
        container.customer_repository.get(customer_id)
        for customer_id in container.customer_repository.list_ids(limit=10_000)
    ]
    profile_by_id = {profile.customer_id: profile for profile in profiles}
    results = []
    for customer_id, probability, risk_band in container.ml_service.score_many(profiles):
        profile = profile_by_id[customer_id]
        results.append(
            {
                "customer_id": customer_id,
                "segment": profile.segment,
                "monthly_revenue": profile.monthly_revenue,
                "churn_probability": probability,
                "risk_band": risk_band,
            }
        )
    return sorted(results, key=lambda item: item["churn_probability"], reverse=True)[:limit]


@router.get("")
def list_customers(
    q: str = Query(default="", max_length=100),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    container: ApplicationContainer = Depends(container_dependency),
) -> dict:
    customers, total = container.customer_repository.search(q, limit=limit, offset=offset)
    return {"total": total, "customers": customers}


@router.post("", status_code=201)
def create_customer(
    request: CustomerCreate,
    user: User = Depends(require_editor),
    container: ApplicationContainer = Depends(container_dependency),
) -> dict[str, str]:
    return {"customer_id": container.customer_service.create(request, user)}


@router.get("/options")
def customer_options(container: ApplicationContainer = Depends(container_dependency)) -> dict:
    """Choices for the entry form."""
    return {"segments": list(SEGMENTS), "regions": container.customer_repository.regions()}


@router.get("/import-template", response_class=PlainTextResponse)
def customer_import_template() -> str:
    return import_template()


@router.get("/imports", response_model=list[ImportBatch])
def list_imports(
    container: ApplicationContainer = Depends(container_dependency),
) -> list[ImportBatch]:
    return container.customer_service.import_batches()


@router.post("/import", response_model=ImportResult)
def import_customers(
    request: ImportRequest,
    user: User = Depends(require_editor),
    container: ApplicationContainer = Depends(container_dependency),
) -> ImportResult:
    """Check a CSV file (dry_run) or load it. Any bad row rejects the whole file."""
    return container.customer_service.import_csv(request, user)


@router.get("/{customer_id}", response_model=CustomerProfile)
def get_customer(
    customer_id: str,
    container: ApplicationContainer = Depends(container_dependency),
) -> CustomerProfile:
    return container.customer_repository.get(customer_id)


@router.put("/{customer_id}")
def update_customer(
    customer_id: str,
    request: CustomerInput,
    user: User = Depends(require_editor),
    container: ApplicationContainer = Depends(container_dependency),
) -> dict:
    changes = container.customer_service.update(customer_id, request, user)
    return {"customer_id": customer_id, "changed": sorted(changes)}


@router.get("/{customer_id}/history", response_model=list[CustomerChange])
def customer_history(
    customer_id: str,
    container: ApplicationContainer = Depends(container_dependency),
) -> list[CustomerChange]:
    return container.customer_service.history(customer_id)


@router.get("/{customer_id}/contacts", response_model=list[Contact])
def list_contacts(
    customer_id: str,
    container: ApplicationContainer = Depends(container_dependency),
) -> list[Contact]:
    return container.engagement_service.list_contacts(customer_id)


@router.post("/{customer_id}/contacts", response_model=Contact, status_code=201)
def add_contact(
    customer_id: str,
    request: ContactInput,
    user: User = Depends(require_editor),
    container: ApplicationContainer = Depends(container_dependency),
) -> Contact:
    return container.engagement_service.add_contact(customer_id, request, user)


@router.get("/{customer_id}/follow-ups", response_model=list[FollowUp])
def list_follow_ups(
    customer_id: str,
    container: ApplicationContainer = Depends(container_dependency),
) -> list[FollowUp]:
    return container.engagement_service.list_follow_ups(customer_id)


@router.post("/{customer_id}/follow-ups", response_model=FollowUp, status_code=201)
def add_follow_up(
    customer_id: str,
    request: FollowUpInput,
    user: User = Depends(require_editor),
    container: ApplicationContainer = Depends(container_dependency),
) -> FollowUp:
    return container.engagement_service.add_follow_up(customer_id, request, user)
