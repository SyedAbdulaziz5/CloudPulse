"""Application wiring: builds backends from settings and exposes them to routes."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request

from cloudpulse_api.settings import Settings, StorageBackend
from cloudpulse_core.models import IntegrationState, IntegrationStatus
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

    def check_storage(self) -> IntegrationStatus:
        started = time.perf_counter()
        name = f"storage:{self.repositories.backend}"
        try:
            self.repositories.ping()
        except StorageError as exc:
            return IntegrationStatus(
                name=name,
                state=IntegrationState.UNAVAILABLE,
                mode=self.settings.mode,
                message=str(exc)[:500],
            )
        return IntegrationStatus(
            name=name,
            state=IntegrationState.CONNECTED,
            mode=self.settings.mode,
            message=_storage_description(self.settings),
            latency_ms=int((time.perf_counter() - started) * 1000),
        )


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
