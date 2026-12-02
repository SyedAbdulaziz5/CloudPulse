"""Which metrics each resource type really exposes.

Both the AWS and the simulation provider use this catalog, so DEMO mode never shows
a metric that AWS would not provide. Anything not listed is reported as unsupported.
"""

from __future__ import annotations

from dataclasses import dataclass

from cloudpulse_core.models import MetricName, MetricStatistic, MetricUnit, ResourceType


@dataclass(frozen=True, slots=True)
class MetricDefinition:
    metric: MetricName
    unit: MetricUnit
    statistics: tuple[MetricStatistic, ...]


_AVG = (MetricStatistic.AVERAGE,)
_SUM = (MetricStatistic.SUM,)
_PERCENTILES = (MetricStatistic.P50, MetricStatistic.P95)


def _count(metric: MetricName) -> MetricDefinition:
    return MetricDefinition(metric, MetricUnit.COUNT, _SUM)


_HTTP_COUNTS = (
    _count(MetricName.REQUEST_COUNT),
    _count(MetricName.ERRORS_4XX),
    _count(MetricName.ERRORS_5XX),
)

CATALOG: dict[ResourceType, tuple[MetricDefinition, ...]] = {
    ResourceType.API_GATEWAY: (
        *_HTTP_COUNTS,
        MetricDefinition(MetricName.LATENCY, MetricUnit.MILLISECONDS, _PERCENTILES),
    ),
    ResourceType.LAMBDA_FUNCTION: (
        _count(MetricName.INVOCATIONS),
        _count(MetricName.LAMBDA_ERRORS),
        _count(MetricName.THROTTLES),
        MetricDefinition(MetricName.DURATION, MetricUnit.MILLISECONDS, _PERCENTILES),
    ),
    # RDS publishes freeable bytes, not a memory percentage, so memory is not listed.
    ResourceType.DATABASE: (
        MetricDefinition(MetricName.CPU_UTILIZATION, MetricUnit.PERCENT, _AVG),
        MetricDefinition(MetricName.DB_CONNECTIONS, MetricUnit.COUNT, _AVG),
        MetricDefinition(MetricName.DB_LATENCY, MetricUnit.MILLISECONDS, _AVG),
    ),
    # ECS service metrics. Request metrics belong to the load balancer, not the service.
    ResourceType.APP_SERVICE: (
        MetricDefinition(MetricName.CPU_UTILIZATION, MetricUnit.PERCENT, _AVG),
        MetricDefinition(MetricName.MEMORY_UTILIZATION, MetricUnit.PERCENT, _AVG),
    ),
    # S3 request metrics are opt-in per bucket; without them AWS returns no data.
    ResourceType.S3_BUCKET: _HTTP_COUNTS,
    ResourceType.SQS_QUEUE: (),
    ResourceType.DYNAMODB_TABLE: (),
}


def definition_for(resource_type: ResourceType, metric: MetricName) -> MetricDefinition | None:
    return next((d for d in CATALOG[resource_type] if d.metric is metric), None)
