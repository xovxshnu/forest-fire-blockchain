"""Emergency response resource API (Step 14.5).

Read-only awareness of response resources derived from verified records.
Empty results are honest: with nothing seeded there are simply no resources —
the API never fabricates a station/police/forest-office to fill the UI.

Endpoints:
    GET /resources            (filtered; test records isolated)
    GET /resources/types      (controlled vocabulary)
    GET /resources/{id}       (404 when missing)
"""
from typing import List, Optional

from fastapi import APIRouter, HTTPException, Query

from app.models.response_resource import VALID_RESOURCE_TYPES, ResponseResource
from app.services.response_resource_service import (
    ResourceValidationError,
    ResponseResourceService,
)

router = APIRouter(prefix="/resources", tags=["Resources"])


@router.get("/types")
async def get_resource_types():
    """The closed set of supported resource types (honest vocabulary)."""
    return {"resourceTypes": list(VALID_RESOURCE_TYPES)}


@router.get("", response_model=List[ResponseResource])
async def get_resources(
    resource_type: Optional[str] = None,
    district: Optional[str] = None,
    state: Optional[str] = None,
    include_test: bool = False,
    limit: int = Query(100, ge=1, le=500),
):
    """List stored response records. Test/mock records are excluded unless
    include_test is explicit — they are always flagged isTest."""
    try:
        return await ResponseResourceService.list_resources(
            resource_type=resource_type,
            district=district,
            state=state,
            include_test=include_test,
            limit=limit,
        )
    except ResourceValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/{resource_id}", response_model=ResponseResource)
async def get_resource(resource_id: str):
    resource = await ResponseResourceService.get_resource(resource_id)
    if resource is None:
        raise HTTPException(status_code=404, detail=f"Resource {resource_id} not found")
    return resource