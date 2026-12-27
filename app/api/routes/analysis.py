from fastapi import APIRouter, Depends

from app.api.dependencies import container_dependency, current_user
from app.core.container import ApplicationContainer
from app.core.exceptions import PermissionDeniedError
from app.models.api import AnalysisApiResponse, AnalysisRequest
from app.models.crm import User

router = APIRouter(prefix="/v1/analysis", tags=["analysis"])


@router.post("", response_model=AnalysisApiResponse)
async def analyze_customer(
    request: AnalysisRequest,
    user: User = Depends(current_user),
    container: ApplicationContainer = Depends(container_dependency),
) -> AnalysisApiResponse:
    if request.create_ticket and not user.can("editor"):
        raise PermissionDeniedError("Creating an approval ticket needs the editor role")
    result = await container.workflow.analyze(
        request.customer_id,
        session_id=request.session_id,
        create_ticket=request.create_ticket,
    )
    return AnalysisApiResponse(data=result)
