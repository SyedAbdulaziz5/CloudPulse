"""FastAPI application factory.

Run with: ``uvicorn cloudpulse_api.main:create_app --factory``
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

import cloudpulse_core
from cloudpulse_api.container import Container, build_providers, build_repositories
from cloudpulse_api.errors import ErrorResponse, install_error_handlers
from cloudpulse_api.logging_config import configure_logging
from cloudpulse_api.middleware import REQUEST_ID_HEADER, RequestContextMiddleware
from cloudpulse_api.routers import health, infrastructure, system
from cloudpulse_api.settings import Settings
from cloudpulse_core.providers import Providers
from cloudpulse_storage import Repositories

logger = logging.getLogger("cloudpulse.api")


def create_app(
    settings: Settings | None = None,
    repositories: Repositories | None = None,
    providers: Providers | None = None,
) -> FastAPI:
    """Build the API. Tests inject settings and repositories; production reads env."""
    settings = settings or Settings()
    configure_logging(settings.log_level, settings.log_json)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        repos = repositories or build_repositories(settings)
        app.state.container = Container(
            settings=settings,
            repositories=repos,
            providers=providers or build_providers(settings),
        )
        logger.info(
            "cloudpulse api started",
            extra={"mode": settings.mode.value, "env": settings.env, "storage": repos.backend},
        )
        yield

    app = FastAPI(
        title="CloudPulse API",
        version=cloudpulse_core.__version__,
        description=(
            "AI-powered cloud operations, incident investigation and FinOps platform. "
            "All errors use the `ErrorResponse` shape and every response carries an "
            "`X-Request-ID` header."
        ),
        lifespan=lifespan,
        responses={500: {"model": ErrorResponse, "description": "Unexpected error"}},
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
        allow_headers=["content-type", REQUEST_ID_HEADER],
        expose_headers=[REQUEST_ID_HEADER],
    )
    # Added last so it is outermost: request IDs exist even for CORS and error responses.
    app.add_middleware(RequestContextMiddleware)
    install_error_handlers(app)

    app.include_router(health.router)
    app.include_router(system.router)
    app.include_router(infrastructure.router)
    return app
