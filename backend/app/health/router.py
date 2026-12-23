from functools import partial

from fastapi import APIRouter, Request, Response, status

from app.health import service
from app.health.schemas import LivenessResponse, ReadinessResponse

router = APIRouter(prefix="/health", tags=["health"])


@router.get("/live", summary="Process is running")
async def live() -> LivenessResponse:
    return LivenessResponse()


@router.get(
    "/ready",
    summary="PostgreSQL and Redis are reachable",
    responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ReadinessResponse}},
)
async def ready(request: Request, response: Response) -> ReadinessResponse:
    state = request.app.state
    result = await service.check_readiness(
        database=partial(service.probe_database, state.engine),
        redis=partial(service.probe_redis, state.redis),
        timeout_seconds=state.settings.health_check_timeout_seconds,
    )
    if result.status != "ok":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    response.headers["Cache-Control"] = "no-store"
    return result
