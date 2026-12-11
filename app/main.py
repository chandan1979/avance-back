from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from fastapi import FastAPI

from app.configurations.logging import (
    configure_logging,
    shutdown_logging,
)
from app.configurations.private_storage import PrivateDocumentStaticFiles
from app.configurations.settings import get_settings
from app.exotel.router import router as exotel_router
from app.exotel.scheduler import start_exotel_scheduler, stop_exotel_scheduler
from app.middleware.aes_encryption import AESEncryptionMiddleware
from app.middleware.error_handler import register_exception_handlers
from app.middleware.request_context import RequestContextMiddleware
from app.middleware.request_logging import RequestLoggingMiddleware
from app.middleware.response_time import ResponseTimeMiddleware
from app.middleware.security import register_security_middlewares
from app.routers.health import router as health_router
from app.routers.auth import router as auth_router
from app.routers.lookup import router as lookup_router
from app.routers.audit import router as audit_router
from app.routers.user import router as user_router
from app.routers.customer import router as customer_router
from app.routers.upload import router as upload_router
from app.routers.call import router as call_router
from app.routers.lead import router as lead_router
from app.routers.dashboard import router as dashboard_router
from app.routers.reports import router as reports_router
from app.routers.calling_batch import router as calling_batch_router
from app.routers.property_project import router as property_project_router
from app.routers.support import router as support_router
from app.services.call_events import CallEvents


API_PREFIX = "/api/v1"
settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger = logging.getLogger(__name__)
    logger.info("=========================================================================")
    logger.info(f"Application started, {settings.app_name} version: {settings.app_version}")

    storage_path = Path(settings.storage_dir)
    storage_path.mkdir(parents=True, exist_ok=True)
    (storage_path / "Customer-data").mkdir(parents=True, exist_ok=True)

    scheduler = start_exotel_scheduler()
    app.state.call_events = CallEvents()
    listener = asyncio.create_task(app.state.call_events.listen())
    try:
        yield
    finally:
        stop_exotel_scheduler(scheduler)
        listener.cancel()
        with suppress(asyncio.CancelledError):
            await listener


def create_app() -> FastAPI:
    configure_logging()

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        root_path=settings.root_path,
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url=f"/openapi.json",
        lifespan=lifespan,
    )

    app.add_middleware(AESEncryptionMiddleware)
    register_security_middlewares(app, settings)
    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(ResponseTimeMiddleware)
    app.add_middleware(RequestLoggingMiddleware)
    register_exception_handlers(app)

    app.include_router(health_router, prefix=API_PREFIX)
    app.include_router(auth_router, prefix=API_PREFIX)
    app.include_router(lookup_router, prefix=API_PREFIX)
    app.include_router(audit_router, prefix=API_PREFIX)
    app.include_router(user_router, prefix=API_PREFIX)
    app.include_router(customer_router, prefix=API_PREFIX)
    app.include_router(upload_router, prefix=API_PREFIX)
    app.include_router(call_router, prefix=API_PREFIX)
    app.include_router(lead_router, prefix=API_PREFIX)
    app.include_router(dashboard_router, prefix=API_PREFIX)
    app.include_router(reports_router, prefix=API_PREFIX)
    app.include_router(calling_batch_router, prefix=API_PREFIX)
    app.include_router(property_project_router, prefix=API_PREFIX)
    app.include_router(exotel_router, prefix=API_PREFIX)
    app.include_router(support_router, prefix=API_PREFIX)


    # Keep public storage files available while excluding private loan documents.
    storage_root = Path(settings.storage_dir).resolve()
    if not storage_root.exists():
        storage_root.mkdir(parents=True, exist_ok=True)
    app.mount(
        "/storage",
        PrivateDocumentStaticFiles(directory=str(storage_root)),
        name="storage",
    )

    return app


app = create_app()
