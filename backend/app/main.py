"""Application factory. Run with: uvicorn app.main:create_app --factory"""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy.ext.asyncio import async_sessionmaker
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.core.config import Settings, get_settings
from app.core.database import create_engine
from app.core.http import (
    BodyLimitMiddleware,
    RequestIdFilter,
    SecurityHeadersMiddleware,
    allowed_hosts,
    register_exception_handlers,
)
from app.core.redis import create_redis
from app.core.sentry import init_sentry
from app.health.router import router as health_router
from app.modules.administration.router import router as administration_router
from app.modules.agents.router import router as agents_router
from app.modules.agents.verification_router import router as verification_router
from app.modules.authentication.router import router as authentication_router
from app.modules.listings.router import public_router as public_listings_router
from app.modules.listings.router import router as listings_router
from app.modules.matching.worker import Worker as MatchingWorker
from app.modules.media.storage import ObjectStorage
from app.modules.moderation.router import report_router
from app.modules.moderation.router import router as moderation_router
from app.modules.properties.router import router as properties_router
from app.modules.saved_searches.router import router as saved_searches_router
from app.modules.search.router import router as search_router
from app.modules.whatsapp.client import WhatsAppClient
from app.modules.whatsapp.router import router as whatsapp_router
from app.modules.whatsapp.worker import Worker


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    if not logging.getLogger().handlers:
        logging.basicConfig(
            level=settings.log_level,
            format="%(asctime)s %(levelname)s %(name)s [%(request_id)s] %(message)s",
        )
    for handler in logging.getLogger().handlers:
        if not any(isinstance(item, RequestIdFilter) for item in handler.filters):
            handler.addFilter(RequestIdFilter())
    init_sentry(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # Neither client connects here, so the API can start before its dependencies.
        engine = create_engine(settings)
        redis = create_redis(settings)
        app.state.engine = engine
        app.state.session_factory = async_sessionmaker(engine, expire_on_commit=False)
        app.state.redis = redis
        app.state.storage = ObjectStorage.from_settings(settings)
        app.state.document_storage = ObjectStorage.from_settings(settings, documents=True)
        task, client = None, None
        if settings.whatsapp_access_token and settings.whatsapp_phone_number_id:
            client = WhatsAppClient(settings)
            worker = Worker(app.state.session_factory, redis, app.state.storage, settings, client)
            app.state.whatsapp_worker = worker
            if settings.whatsapp_worker_enabled:
                task = asyncio.create_task(worker.run())
        matching = None
        if settings.matching_worker_enabled:
            matching = asyncio.create_task(MatchingWorker(app.state.session_factory).run())
        try:
            yield
        finally:
            running = [t for t in (task, matching) if t]
            for each in running:
                each.cancel()
            await asyncio.gather(*running, return_exceptions=True)
            if client:
                await client.close()
            await redis.aclose()
            await engine.dispose()

    production = settings.app_env == "production"
    app = FastAPI(
        title="Property Marketplace API",
        version="0.1.0",
        lifespan=lifespan,
        docs_url=None if production else "/docs",
        redoc_url=None,
        openapi_url=None if production else "/openapi.json",
    )
    app.state.settings = settings
    app.add_middleware(BodyLimitMiddleware, max_upload_bytes=settings.max_upload_bytes)
    if settings.trusted_hosts.strip() != "*":
        app.add_middleware(
            TrustedHostMiddleware, allowed_hosts=allowed_hosts(settings.trusted_hosts)
        )
    app.add_middleware(SecurityHeadersMiddleware, production=production)
    register_exception_handlers(app)
    app.include_router(health_router)
    app.include_router(authentication_router)
    app.include_router(agents_router)
    app.include_router(administration_router)
    app.include_router(properties_router)
    app.include_router(listings_router)
    app.include_router(public_listings_router)
    app.include_router(search_router)
    app.include_router(verification_router)
    app.include_router(moderation_router)
    app.include_router(report_router)
    app.include_router(whatsapp_router)
    app.include_router(saved_searches_router)
    return app
