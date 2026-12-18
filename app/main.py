"""FastAPI application entrypoint, middleware, logging, and startup lifecycle."""

from contextlib import asynccontextmanager
import logging
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from app.config import BASE_DIR, get_settings
from app.database import SessionLocal
from app.routes import audit, auth, clients, dashboard, exports, health, invoices, review, settings as settings_routes
from app.services.auth_service import NotAuthenticatedRedirect
from app.services.seed_service import init_database_and_seed
from app.services.watcher_service import watcher_runner

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("gstflow")


@asynccontextmanager
async def lifespan(app: FastAPI):
    db = SessionLocal()
    try:
        init_database_and_seed(db)
    finally:
        db.close()

    watcher_runner.start()
    logger.info("GSTFlow started successfully.")
    yield
    watcher_runner.stop()
    logger.info("GSTFlow shutting down.")


def create_app() -> FastAPI:
    app_settings = get_settings()
    app = FastAPI(
        title=app_settings.APP_NAME,
        version=app_settings.APP_VERSION,
        description="Multi-client GST Invoice Inbox and Validation System for Chartered Accountant firms.",
        lifespan=lifespan,
    )

    app.add_middleware(
        SessionMiddleware,
        secret_key=app_settings.SECRET_KEY,
        session_cookie="gstflow_session",
        same_site="lax",
        https_only=False,
        max_age=86400 * 7,
    )

    static_dir = BASE_DIR / "app" / "static"
    static_dir.mkdir(parents=True, exist_ok=True)
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    @app.exception_handler(NotAuthenticatedRedirect)
    async def auth_redirect_handler(request: Request, exc: NotAuthenticatedRedirect):
        next_target = quote(request.url.path, safe="/")
        return RedirectResponse(url=f"/login?next={next_target}", status_code=status.HTTP_303_SEE_OTHER)

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):
        logger.exception("Unhandled error on %s %s", request.method, request.url.path)
        if request.url.path.startswith("/api/"):
            return JSONResponse(
                status_code=500,
                content={"detail": "An internal server error occurred. Please check application logs."},
            )
        return JSONResponse(
            status_code=500,
            content={"detail": "Internal error occurred while processing the request."},
        )

    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(dashboard.router)
    app.include_router(clients.router)
    app.include_router(invoices.router)
    app.include_router(review.router)
    app.include_router(exports.router)
    app.include_router(audit.router)
    app.include_router(settings_routes.router)

    return app


app = create_app()
