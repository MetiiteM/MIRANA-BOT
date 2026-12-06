from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.api.admin import (
    auth,
    catalog,
    content,
    data,
    events,
    identities,
    marketing,
    operations,
    storefronts,
)
from app.api.admin.deps import PREFIX, Active

router = APIRouter(prefix=PREFIX)
router.include_router(auth.public)
router.include_router(auth.private)
router.include_router(catalog.router)
router.include_router(content.router)
router.include_router(data.router)
router.include_router(events.router)
router.include_router(identities.router)
router.include_router(operations.router)
router.include_router(marketing.router)
router.include_router(storefronts.router)


@router.get("/openapi.json", include_in_schema=False)
async def schema(request: Request, _: Active) -> JSONResponse:
    return JSONResponse(request.app.openapi())
