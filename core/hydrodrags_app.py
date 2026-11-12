import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exception_handlers import (
    http_exception_handler,
    request_validation_exception_handler,
)
from fastapi.exceptions import HTTPException, RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from starlette.responses import JSONResponse, Response

from core.config.settings import Settings
from core.database import Database
from utils.logging_config import (
    RequestLoggingMiddleware,
    attach_uvicorn_ws_noise_filters,
    configure_logging,
)

logger = logging.getLogger("hydrodrags.app")


def _cors_headers_for_request(request: Request, settings: Settings) -> dict[str, str]:
    origin = request.headers.get("origin")
    if origin and origin in settings.cors_origins:
        return {
            "Access-Control-Allow-Origin": origin,
            "Access-Control-Allow-Credentials": "true",
        }
    return {}


async def _unhandled_exception_handler(request: Request, exc: Exception) -> Response:
    if isinstance(exc, HTTPException):
        return await http_exception_handler(request, exc)
    if isinstance(exc, RequestValidationError):
        return await request_validation_exception_handler(request, exc)

    logging.getLogger("hydrodrags.errors").exception(
        "Unhandled exception | path=%s",
        request.url.path,
    )
    settings: Settings = request.app.state.app.settings
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error"},
        headers=_cors_headers_for_request(request, settings),
    )


class HydrodragsApp:
    """
        Top-level lifecycle owner for the HydroDrags backend application.

        Responsibilities:
        - Create and configure the FastAPI instance
        - Register routes, middleware, and startup/shutdown hooks
        - Act as the single entry point for the server
        """
    def __init__(self) -> None:
        self._server: FastAPI | None = None
        self._settings = Settings()
        self._db = Database(self._settings)

    @asynccontextmanager
    async def _lifespan(self, app: FastAPI):
        attach_uvicorn_ws_noise_filters()
        logger.info("Starting up HydroDrags API")
        self._db.connect()
        try:
            from core.tasks.waiver_session_cleanup import cleanup_waiver_sessions

            cleanup_waiver_sessions()
        except Exception:
            logger.exception("Waiver session cleanup on startup failed")
        try:
            from core.models.signed_waiver import repair_signed_waiver_indexes

            repair_signed_waiver_indexes()
        except Exception:
            logger.exception("Signed waiver index repair on startup failed")
        try:
            from core.services.paypal_checkout_reconciliation_service import (
                reconcile_paypal_checkouts,
            )

            await reconcile_paypal_checkouts()
        except Exception:
            logger.exception("PayPal checkout reconciliation on startup failed")
        yield
        logger.info("Shutting down HydroDrags API")
        self._db.disconnect()

    def create_app(self) -> FastAPI:
        if self._server:
            return self._server

        configure_logging(self._settings)

        self._server = FastAPI(
            title="HydroDrags API",
            version="1.0.0",
            lifespan=self._lifespan,
        )

        self._server.add_exception_handler(Exception, _unhandled_exception_handler)

        self._server.add_middleware(
            CORSMiddleware,
            allow_origins=self._settings.cors_origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )
        self._server.add_middleware(RequestLoggingMiddleware)

        self._server.state.app = self
        self._register_routes()
        return self._server

    def _register_routes(self) -> None:
        from server.routes.health import router as health_router
        from server.routes.auth import router as auth_router
        from server.routes.racer import router as rider_router
        from server.routes.user.me import router as me_router
        from server.routes.event import router as event_router
        from server.routes.registration import router as registration_router
        from server.routes.admin import router as admin_router
        from server.routes.user.paypal import router as webhooks_router
        from server.routes.user.paypal_redirects import router as paypal_redirects_router
        from server.routes.mobile.payments import router as mobile_payments_router
        from server.routes.mobile.waivers import router as mobile_waivers_router
        from server.routes.hydrodrags import router as hydrodrags_router
        from server.routes.speed import router as speed_router
        from server.routes.ws import router as ws_router
        from fastapi.staticfiles import StaticFiles
        from starlette.middleware.base import BaseHTTPMiddleware


        class BlockPrivateAssetsMiddleware(BaseHTTPMiddleware):
            async def dispatch(self, request, call_next):
                if request.url.path.startswith("/assets/private/"):
                    return JSONResponse(status_code=404, content={"detail": "Not found"})
                return await call_next(request)

        self._server.add_middleware(BlockPrivateAssetsMiddleware)

        self._server.mount(
            "/assets",
            StaticFiles(directory="assets"),
            name="assets",
        )

        self._server.include_router(health_router)
        self._server.include_router(auth_router)
        self._server.include_router(rider_router)
        self._server.include_router(me_router)
        self._server.include_router(event_router)
        self._server.include_router(registration_router)
        self._server.include_router(admin_router)
        self._server.include_router(webhooks_router)
        self._server.include_router(paypal_redirects_router)
        self._server.include_router(mobile_payments_router)
        self._server.include_router(mobile_waivers_router)
        self._server.include_router(hydrodrags_router)
        self._server.include_router(speed_router)
        self._server.include_router(ws_router)

    @property
    def db(self) -> Database:
        return self._db

    @property
    def settings(self) -> Settings:
        return self._settings