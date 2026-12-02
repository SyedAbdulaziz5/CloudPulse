"""System information used by the dashboard's mode badge and Settings screen."""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, Field

import cloudpulse_core
from cloudpulse_api.container import ContainerDep
from cloudpulse_core.models import IntegrationStatus, OperatingMode

router = APIRouter(prefix="/api/v1/system", tags=["system"])


class SystemInfo(BaseModel):
    version: str
    mode: OperatingMode
    environment: str
    data_is_simulated: bool = Field(
        description="True in DEMO mode: all infrastructure data shown is synthetic."
    )
    storage_backend: str
    integrations: list[IntegrationStatus]


@router.get("/info", response_model=SystemInfo, summary="Operating mode and integration status")
def system_info(container: ContainerDep) -> SystemInfo:
    settings = container.settings
    return SystemInfo(
        version=cloudpulse_core.__version__,
        mode=settings.mode,
        environment=settings.env,
        data_is_simulated=settings.mode is OperatingMode.DEMO,
        storage_backend=container.repositories.backend,
        integrations=[container.check_storage(), container.check_providers()],
    )
