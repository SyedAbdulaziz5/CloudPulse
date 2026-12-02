"""Liveness and readiness probes."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Response, status
from pydantic import BaseModel

import cloudpulse_core
from cloudpulse_api.container import ContainerDep
from cloudpulse_core.models import IntegrationState, IntegrationStatus

router = APIRouter(tags=["health"])


class LivenessResponse(BaseModel):
    status: Literal["ok"]
    version: str


class ReadinessResponse(BaseModel):
    status: Literal["ready", "not_ready"]
    checks: list[IntegrationStatus]


@router.get("/health", response_model=LivenessResponse, summary="Liveness probe")
def health() -> LivenessResponse:
    """The process is up and serving requests. Does not touch dependencies."""
    return LivenessResponse(status="ok", version=cloudpulse_core.__version__)


@router.get(
    "/health/ready",
    response_model=ReadinessResponse,
    summary="Readiness probe",
    responses={503: {"model": ReadinessResponse, "description": "A dependency is unavailable"}},
)
def ready(container: ContainerDep, response: Response) -> ReadinessResponse:
    """503 if storage is down. Infrastructure provider state is reported but not required,
    because stored incidents stay readable without it."""
    storage = container.check_storage()
    checks = [storage, container.check_providers()]
    is_ready = storage.state is IntegrationState.CONNECTED
    if not is_ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return ReadinessResponse(status="ready" if is_ready else "not_ready", checks=checks)
