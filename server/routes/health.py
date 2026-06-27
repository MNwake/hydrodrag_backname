from fastapi import APIRouter, Request

from server.base_models.health import HealthResponse

router = APIRouter(prefix="/health", tags=["Health"])


@router.get("", response_model=HealthResponse)
def health(request: Request) -> HealthResponse:
    app = request.app.state.app
    db_status = app.db.health_check()
    release = app.settings.app_release_config

    return HealthResponse(
        status="ok" if db_status["status"] == "ok" else "degraded",
        database=db_status,
        server_version=release.server_version,
        mobile=release.mobile,
    )
