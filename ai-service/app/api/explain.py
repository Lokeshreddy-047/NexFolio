import asyncio
from fastapi import APIRouter, Depends

from app.dependencies.auth import get_current_user
from app.schemas.user import UserPrincipal
from app.schemas.portfolio_request import PortfolioRequest
from app.schemas.explanation_response import ExplainabilityResponse
from app.services.explainability_service import explain_portfolio_risk


router = APIRouter()


@router.post("/explain-risk", response_model=ExplainabilityResponse, tags=["Explainability"])
async def explain_risk(
    payload: PortfolioRequest,
    current_user: UserPrincipal = Depends(get_current_user),
):
    return await asyncio.to_thread(explain_portfolio_risk, payload.model_dump())
