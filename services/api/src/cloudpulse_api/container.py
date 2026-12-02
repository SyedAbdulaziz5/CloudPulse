"""Application wiring: builds backends from settings and exposes them to routes."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request

from cloudpulse_api.settings import Settings, StorageBackend
from cloudpulse_core.models import (
    DataOrigin,
    IntegrationState,
    IntegrationStatus,
    OperatingMode,
)
from cloudpulse_core.providers import Providers, ProviderUnavailableError
from cloudpulse_providers import aws_providers, simulation_providers
from cloudpulse_storage import (
    Repositories,
    StorageError,
    dynamodb_repositories,
    memory_repositories,
)
from cloudpulse_storage.dynamodb import create_client, ensure_table

logger = logging.getLogger("cloudpulse.container")


@dataclass(slots=True)
class Container:
    settings: Settings
    repositories: Repositories
    providers: Providers

    def check_storage(self) -> IntegrationStatus:
        started = time.perf_counter()
        name = f"storage:{self.repositories.backend}"
        try:
            self.repositories.ping()
        except StorageError as exc:
            # Backend errors can contain hostnames or ARNs: log them, do not return them.
            logger.warning("storage check failed", extra={"error": str(exc)})
            return IntegrationStatus(
                name=name,
                state=IntegrationState.UNAVAILABLE,
                mode=self.settings.mode,
                message="Storage backend is unavailable; see the API logs",
            )
        return IntegrationStatus(
            name=name,
            state=IntegrationState.CONNECTED,
            mode=self.settings.mode,
            message=_storage_description(self.settings),
            latency_ms=int((time.perf_counter() - started) * 1000),
        )

    def check_providers(self) -> IntegrationStatus:
        started = time.perf_counter()
        name = f"infrastructure:{self.providers.origin.value}"
        try:
            self.providers.resources.ping()
        except ProviderUnavailableError as exc:
            return IntegrationStatus(
                name=name,
                state=IntegrationState.UNAVAILABLE,
                mode=self.settings.mode,
                message=str(exc),
            )
        simulated = self.providers.origin is DataOrigin.SIMULATED
        return IntegrationStatus(
            name=name,
            state=IntegrationState.CONNECTED,
            mode=self.settings.mode,
            message="Deterministic simulated infrastructure"
            if simulated
            else f"AWS {self.settings.aws_region}",
            latency_ms=int((time.perf_counter() - started) * 1000),
        )


def build_providers(settings: Settings) -> Providers:
    if settings.mode is OperatingMode.DEMO:
        return simulation_providers(seed=settings.simulation_seed)
    return aws_providers(settings.aws_region, settings.aws_timeout_seconds)


def _storage_description(settings: Settings) -> str:
    if settings.storage_backend is StorageBackend.MEMORY:
        return "In-memory storage (data is lost on restart)"
    where = "DynamoDB Local" if settings.dynamodb_endpoint else f"AWS {settings.aws_region}"
    return f"{where}, table {settings.dynamodb_table}"


def build_repositories(settings: Settings) -> Repositories:
    if settings.storage_backend is StorageBackend.MEMORY:
        return memory_repositories()
    client = create_client(
        region=settings.aws_region,
        endpoint_url=settings.dynamodb_endpoint,
        timeout_seconds=settings.aws_timeout_seconds,
    )
    if settings.auto_create_table:
        try:
            if ensure_table(client, settings.dynamodb_table):
                logger.info("created table", extra={"table": settings.dynamodb_table})
        except Exception as exc:
            # Do not crash on startup: readiness will report storage as unavailable
            # and the table is created on the next start once the database is up.
            logger.warning(
                "could not ensure table",
                extra={"table": settings.dynamodb_table, "error": str(exc)},
            )
    return dynamodb_repositories(client, settings.dynamodb_table)


def get_container(request: Request) -> Container:
    container: Container = request.app.state.container
    return container


ContainerDep = Annotated[Container, Depends(get_container)]
