"""One object holding a repository per entity type, for dependency injection."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from cloudpulse_core.models import (
    Approval,
    CostAnomaly,
    Incident,
    IncidentEvent,
    InfrastructureEvent,
    InfrastructureResource,
    Investigation,
    Recommendation,
)
from cloudpulse_storage import specs
from cloudpulse_storage.dynamodb import DynamoDBRepository
from cloudpulse_storage.memory import InMemoryRepository
from cloudpulse_storage.repository import Repository

if TYPE_CHECKING:
    from mypy_boto3_dynamodb import DynamoDBClient


@dataclass(frozen=True, slots=True)
class Repositories:
    backend: str
    incidents: Repository[Incident]
    incident_events: Repository[IncidentEvent]
    infra_events: Repository[InfrastructureEvent]
    resources: Repository[InfrastructureResource]
    investigations: Repository[Investigation]
    recommendations: Repository[Recommendation]
    approvals: Repository[Approval]
    cost_anomalies: Repository[CostAnomaly]

    def ping(self) -> None:
        # All repositories share one backend; checking one is sufficient.
        self.incidents.ping()


def memory_repositories() -> Repositories:
    return Repositories(
        backend="memory",
        incidents=InMemoryRepository(specs.INCIDENTS),
        incident_events=InMemoryRepository(specs.INCIDENT_EVENTS),
        infra_events=InMemoryRepository(specs.INFRA_EVENTS),
        resources=InMemoryRepository(specs.RESOURCES),
        investigations=InMemoryRepository(specs.INVESTIGATIONS),
        recommendations=InMemoryRepository(specs.RECOMMENDATIONS),
        approvals=InMemoryRepository(specs.APPROVALS),
        cost_anomalies=InMemoryRepository(specs.COST_ANOMALIES),
    )


def dynamodb_repositories(client: DynamoDBClient, table_name: str) -> Repositories:
    return Repositories(
        backend="dynamodb",
        incidents=DynamoDBRepository(specs.INCIDENTS, client, table_name),
        incident_events=DynamoDBRepository(specs.INCIDENT_EVENTS, client, table_name),
        infra_events=DynamoDBRepository(specs.INFRA_EVENTS, client, table_name),
        resources=DynamoDBRepository(specs.RESOURCES, client, table_name),
        investigations=DynamoDBRepository(specs.INVESTIGATIONS, client, table_name),
        recommendations=DynamoDBRepository(specs.RECOMMENDATIONS, client, table_name),
        approvals=DynamoDBRepository(specs.APPROVALS, client, table_name),
        cost_anomalies=DynamoDBRepository(specs.COST_ANOMALIES, client, table_name),
    )
