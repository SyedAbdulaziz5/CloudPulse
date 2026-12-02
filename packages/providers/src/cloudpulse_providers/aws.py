"""AWS provider: read-only boto3 calls.

Resources opt in with tags; nothing untagged is ever read:

* ``cloudpulse:monitored = true``   required
* ``Environment``                   required: dev, staging, prod or sandbox
* ``Service``                       optional, defaults to the resource name
* ``cloudpulse:log-group``          optional; Lambda log groups are derived

Error messages raised here never contain raw AWS messages, which can include
account IDs and ARNs. Those are logged instead.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from cloudpulse_core.clock import utc_now
from cloudpulse_core.ids import IdPrefix, stable_id
from cloudpulse_core.metric_catalog import definition_for
from cloudpulse_core.models import (
    DataOrigin,
    Environment,
    InfrastructureResource,
    MetricName,
    MetricStatistic,
    ResourceType,
)
from cloudpulse_core.providers import (
    MAX_LOG_ENTRIES,
    Deployment,
    DeploymentProvider,
    LogEntry,
    LogLevel,
    LogSearchResult,
    LogsProvider,
    MetricAvailability,
    MetricPoint,
    MetricSeries,
    MetricsProvider,
    Providers,
    ProviderUnavailableError,
    ResourceProvider,
    TimeWindow,
    choose_period,
    requested_metrics,
    unsupported_series,
)

if TYPE_CHECKING:
    from mypy_boto3_apigateway import APIGatewayClient
    from mypy_boto3_cloudtrail import CloudTrailClient
    from mypy_boto3_cloudwatch import CloudWatchClient
    from mypy_boto3_logs import CloudWatchLogsClient
    from mypy_boto3_resourcegroupstaggingapi import ResourceGroupsTaggingAPIClient

logger = logging.getLogger("cloudpulse.providers.aws")

MONITORED_TAG = "cloudpulse:monitored"
LOG_GROUP_TAG = "cloudpulse:log-group"
_QUERIES_PER_CALL = 500  # GetMetricData limit
_MAX_CLOUDTRAIL_PAGES = 5


def _unavailable(service: str, exc: Exception) -> ProviderUnavailableError:
    code = type(exc).__name__
    if isinstance(exc, ClientError):
        code = str(exc.response.get("Error", {}).get("Code", code))
    logger.warning("aws call failed", extra={"service": service, "error": str(exc)})
    return ProviderUnavailableError(f"{service} request failed ({code})")


# --- resources ---------------------------------------------------------------

_TYPE_FILTERS = [
    "lambda:function",
    "apigateway:restapis",
    "rds:db",
    "s3",
    "ecs:service",
    "sqs",
    "dynamodb:table",
]


def parse_arn(arn: str) -> tuple[ResourceType, str] | None:
    """Resource type and name from an ARN, or None for types CloudPulse does not monitor."""
    parts = arn.split(":", 5)
    if len(parts) != 6:
        return None
    service, rest = parts[2], parts[5]
    match service:
        case "lambda" if rest.startswith("function:"):
            return ResourceType.LAMBDA_FUNCTION, rest.split(":")[1]
        case "rds" if rest.startswith("db:"):
            return ResourceType.DATABASE, rest.removeprefix("db:")
        case "apigateway" if rest.startswith("/restapis/") and rest.count("/") == 2:
            return ResourceType.API_GATEWAY, rest.removeprefix("/restapis/")
        case "s3" if "/" not in rest:
            return ResourceType.S3_BUCKET, rest
        case "ecs" if rest.startswith("service/"):
            return ResourceType.APP_SERVICE, rest.rsplit("/", 1)[-1]
        case "sqs":
            return ResourceType.SQS_QUEUE, rest
        case "dynamodb" if rest.startswith("table/") and rest.count("/") == 1:
            return ResourceType.DYNAMODB_TABLE, rest.removeprefix("table/")
    return None


class AwsResources(ResourceProvider):
    def __init__(
        self,
        tagging: ResourceGroupsTaggingAPIClient,
        apigateway: APIGatewayClient,
        region: str,
        cache_seconds: float = 60.0,
    ) -> None:
        self._tagging = tagging
        self._apigateway = apigateway
        self._region = region
        self._cache_seconds = cache_seconds
        self._cached: tuple[float, list[InfrastructureResource]] | None = None
        self._lock = threading.Lock()

    def ping(self) -> None:
        try:
            self._tagging.get_resources(
                TagFilters=[{"Key": MONITORED_TAG, "Values": ["true"]}], ResourcesPerPage=1
            )
        except (ClientError, BotoCoreError) as exc:
            raise _unavailable("Resource Groups Tagging API", exc) from exc

    def list_resources(self) -> list[InfrastructureResource]:
        with self._lock:
            if self._cached is None or time.monotonic() - self._cached[0] > self._cache_seconds:
                self._cached = (time.monotonic(), self._discover())
            return [r.model_copy(deep=True) for r in self._cached[1]]

    def _discover(self) -> list[InfrastructureResource]:
        found = []
        try:
            pages = self._tagging.get_paginator("get_resources").paginate(
                TagFilters=[{"Key": MONITORED_TAG, "Values": ["true"]}],
                ResourceTypeFilters=_TYPE_FILTERS,
            )
            for page in pages:
                for mapping in page["ResourceTagMappingList"]:
                    tags = {t["Key"]: t["Value"] for t in mapping.get("Tags", [])}
                    resource = self._build(mapping["ResourceARN"], tags)
                    if resource:
                        found.append(resource)
        except (ClientError, BotoCoreError) as exc:
            raise _unavailable("Resource discovery", exc) from exc
        return found

    def _build(self, arn: str, tags: dict[str, str]) -> InfrastructureResource | None:
        parsed = parse_arn(arn)
        if parsed is None:
            return None
        resource_type, name = parsed
        try:
            environment = Environment(tags.get("Environment", "").lower())
        except ValueError:
            # Never guess the environment: remediation rules will depend on it.
            logger.warning("skipping resource without a valid Environment tag", extra={"arn": arn})
            return None
        if resource_type is ResourceType.API_GATEWAY:
            # CloudWatch identifies REST APIs by name, but the ARN only has the ID.
            name = self._apigateway.get_rest_api(restApiId=name)["name"]
        return InfrastructureResource(
            id=stable_id(IdPrefix.RESOURCE, arn),
            name=name,
            type=resource_type,
            environment=environment,
            service=tags.get("Service") or name,
            region=arn.split(":")[3] or self._region,
            arn=arn,
            tags=tags,
            origin=DataOrigin.AWS,
        )


# --- metrics -----------------------------------------------------------------

_M, _R = MetricName, ResourceType
# (resource type, metric) -> (namespace, CloudWatch metric name, multiplier to our unit)
CLOUDWATCH_METRICS: dict[tuple[ResourceType, MetricName], tuple[str, str, float]] = {
    (_R.API_GATEWAY, _M.REQUEST_COUNT): ("AWS/ApiGateway", "Count", 1),
    (_R.API_GATEWAY, _M.ERRORS_4XX): ("AWS/ApiGateway", "4XXError", 1),
    (_R.API_GATEWAY, _M.ERRORS_5XX): ("AWS/ApiGateway", "5XXError", 1),
    (_R.API_GATEWAY, _M.LATENCY): ("AWS/ApiGateway", "Latency", 1),
    (_R.LAMBDA_FUNCTION, _M.INVOCATIONS): ("AWS/Lambda", "Invocations", 1),
    (_R.LAMBDA_FUNCTION, _M.LAMBDA_ERRORS): ("AWS/Lambda", "Errors", 1),
    (_R.LAMBDA_FUNCTION, _M.THROTTLES): ("AWS/Lambda", "Throttles", 1),
    (_R.LAMBDA_FUNCTION, _M.DURATION): ("AWS/Lambda", "Duration", 1),
    (_R.DATABASE, _M.CPU_UTILIZATION): ("AWS/RDS", "CPUUtilization", 1),
    (_R.DATABASE, _M.DB_CONNECTIONS): ("AWS/RDS", "DatabaseConnections", 1),
    (_R.DATABASE, _M.DB_LATENCY): ("AWS/RDS", "ReadLatency", 1000),  # seconds -> ms
    (_R.APP_SERVICE, _M.CPU_UTILIZATION): ("AWS/ECS", "CPUUtilization", 1),
    (_R.APP_SERVICE, _M.MEMORY_UTILIZATION): ("AWS/ECS", "MemoryUtilization", 1),
    (_R.S3_BUCKET, _M.REQUEST_COUNT): ("AWS/S3", "AllRequests", 1),
    (_R.S3_BUCKET, _M.ERRORS_4XX): ("AWS/S3", "4xxErrors", 1),
    (_R.S3_BUCKET, _M.ERRORS_5XX): ("AWS/S3", "5xxErrors", 1),
}
_STATISTICS = {
    MetricStatistic.AVERAGE: "Average",
    MetricStatistic.SUM: "Sum",
    MetricStatistic.MAXIMUM: "Maximum",
    MetricStatistic.P50: "p50",
    MetricStatistic.P95: "p95",
}


def dimensions_for(resource: InfrastructureResource) -> list[dict[str, str]]:
    match resource.type:
        case ResourceType.LAMBDA_FUNCTION:
            pairs = {"FunctionName": resource.name}
        case ResourceType.API_GATEWAY:
            pairs = {"ApiName": resource.name}
        case ResourceType.DATABASE:
            pairs = {"DBInstanceIdentifier": resource.name}
        case ResourceType.APP_SERVICE:
            # arn:aws:ecs:region:account:service/<cluster>/<service>
            path = (resource.arn or "").split(":")[-1].split("/")
            pairs = {"ServiceName": path[-1]}
            if len(path) == 3:
                pairs["ClusterName"] = path[1]
        case ResourceType.S3_BUCKET:
            pairs = {"BucketName": resource.name, "FilterId": "EntireBucket"}
        case _:
            pairs = {}
    return [{"Name": k, "Value": v} for k, v in pairs.items()]


@dataclass(slots=True)
class _Query:
    series: MetricSeries
    multiplier: float
    request: dict[str, Any]


class AwsMetrics(MetricsProvider):
    def __init__(self, cloudwatch: CloudWatchClient, clock: Callable[[], datetime]) -> None:
        self._cloudwatch = cloudwatch
        self._clock = clock

    def get_series(
        self,
        resources: Sequence[InfrastructureResource],
        window: TimeWindow,
        metrics: Sequence[MetricName] | None = None,
    ) -> dict[str, list[MetricSeries]]:
        period = choose_period(window, self._clock())
        result: dict[str, list[MetricSeries]] = {r.id: [] for r in resources}
        queries: dict[str, _Query] = {}
        for resource in resources:
            for metric in requested_metrics(resource, metrics):
                missing = unsupported_series(resource, metric, period)
                if missing:
                    result[resource.id].append(missing)
                    continue
                for query in self._queries(resource, metric, period):
                    query_id = f"q{len(queries)}"
                    query.request["Id"] = query_id
                    queries[query_id] = query
                    result[resource.id].append(query.series)

        ids = list(queries)
        for i in range(0, len(ids), _QUERIES_PER_CALL):
            self._fetch({k: queries[k] for k in ids[i : i + _QUERIES_PER_CALL]}, window)
        return result

    def _queries(
        self, resource: InfrastructureResource, metric: MetricName, period: int
    ) -> Iterator[_Query]:
        definition = definition_for(resource.type, metric)
        if definition is None:
            return
        namespace, name, multiplier = CLOUDWATCH_METRICS[resource.type, metric]
        for statistic in definition.statistics:
            yield _Query(
                series=MetricSeries(
                    resource_id=resource.id,
                    metric=metric,
                    statistic=statistic,
                    unit=definition.unit,
                    period_seconds=period,
                    availability=MetricAvailability.NO_DATA,
                    reason="CloudWatch returned no data for this window",
                    origin=DataOrigin.AWS,
                ),
                multiplier=multiplier,
                request={
                    "MetricStat": {
                        "Metric": {
                            "Namespace": namespace,
                            "MetricName": name,
                            "Dimensions": dimensions_for(resource),
                        },
                        "Period": period,
                        "Stat": _STATISTICS[statistic],
                    }
                },
            )

    def _fetch(self, queries: dict[str, _Query], window: TimeWindow) -> None:
        points: dict[str, list[MetricPoint]] = {k: [] for k in queries}
        failed: set[str] = set()
        params: dict[str, Any] = {
            "MetricDataQueries": [q.request for q in queries.values()],
            "StartTime": window.start,
            "EndTime": window.end,
            "ScanBy": "TimestampAscending",
        }
        try:
            for page in self._cloudwatch.get_paginator("get_metric_data").paginate(**params):
                for item in page["MetricDataResults"]:
                    query_id = item["Id"]
                    if item.get("StatusCode") in {"InternalError", "Forbidden"}:
                        failed.add(query_id)
                    multiplier = queries[query_id].multiplier
                    points[query_id] += [
                        MetricPoint(timestamp=t.astimezone(UTC), value=v * multiplier)
                        for t, v in zip(item["Timestamps"], item["Values"], strict=True)
                    ]
        except (ClientError, BotoCoreError) as exc:
            raise _unavailable("CloudWatch metrics", exc) from exc
        for query_id, query in queries.items():
            if query_id in failed:
                # Partial data would understate the metric, so show none of it.
                query.series.availability = MetricAvailability.ERROR
                query.series.reason = "CloudWatch could not return this metric"
            elif points[query_id]:
                query.series.points = points[query_id]
                query.series.availability = MetricAvailability.AVAILABLE
                query.series.reason = None


# --- logs --------------------------------------------------------------------


def log_group_for(resource: InfrastructureResource) -> str | None:
    if resource.tags.get(LOG_GROUP_TAG):
        return resource.tags[LOG_GROUP_TAG]
    if resource.type is ResourceType.LAMBDA_FUNCTION:
        return f"/aws/lambda/{resource.name}"
    return None


def insights_query(text: str | None, limit: int) -> str:
    """Build a Logs Insights query; ``text`` is always a quoted literal, never syntax."""
    lines = ["fields @timestamp, @message"]
    if text:
        if not text.isprintable():
            raise ValueError("search text contains control characters")
        literal = text.replace("\\", "\\\\").replace('"', '\\"')
        lines.append(f'filter @message like "{literal}"')
    lines += ["sort @timestamp desc", f"limit {limit}"]
    return " | ".join(lines)


def log_level(message: str) -> LogLevel:
    """Best-effort level from common keywords; AWS logs have no level field."""
    upper = message.upper()
    if any(word in upper for word in ("ERROR", "EXCEPTION", "FATAL", "TASK TIMED OUT")):
        return LogLevel.ERROR
    return LogLevel.WARNING if "WARN" in upper else LogLevel.INFO


class AwsLogs(LogsProvider):
    def __init__(
        self, logs: CloudWatchLogsClient, timeout_seconds: float = 15.0, poll_seconds: float = 0.5
    ) -> None:
        self._logs = logs
        self._timeout = timeout_seconds
        self._poll = poll_seconds

    def search(
        self,
        resource: InfrastructureResource,
        window: TimeWindow,
        text: str | None = None,
        limit: int = 100,
    ) -> LogSearchResult:
        limit = max(1, min(limit, MAX_LOG_ENTRIES))
        group = log_group_for(resource)
        if group is None:
            return LogSearchResult(
                available=False, reason=f"no log group known; set the {LOG_GROUP_TAG} tag"
            )
        query = insights_query(text, limit + 1)  # one extra reveals truncation
        try:
            query_id = self._logs.start_query(
                logGroupName=group,
                startTime=int(window.start.timestamp()),
                endTime=int(window.end.timestamp()),
                queryString=query,
            )["queryId"]
            rows = self._wait(query_id)
        except self._logs.exceptions.ResourceNotFoundException:
            return LogSearchResult(available=False, reason="the log group does not exist")
        except (ClientError, BotoCoreError) as exc:
            raise _unavailable("CloudWatch Logs", exc) from exc
        entries = [self._entry(resource, row) for row in rows]
        return LogSearchResult(entries=entries[:limit], truncated=len(entries) > limit)

    def _wait(self, query_id: str) -> list[dict[str, str]]:
        deadline = time.monotonic() + self._timeout
        while True:
            response = self._logs.get_query_results(queryId=query_id)
            status = response["status"]
            if status == "Complete":
                return [{f["field"]: f["value"] for f in row} for row in response["results"]]
            if status not in {"Scheduled", "Running"}:
                raise ProviderUnavailableError(f"CloudWatch Logs query ended as {status}")
            if time.monotonic() >= deadline:
                with suppress(ClientError, BotoCoreError):
                    self._logs.stop_query(queryId=query_id)  # stop paying for the scan
                raise ProviderUnavailableError("CloudWatch Logs query timed out")
            time.sleep(self._poll)

    @staticmethod
    def _entry(resource: InfrastructureResource, row: dict[str, str]) -> LogEntry:
        message = row.get("@message", "").strip()
        return LogEntry(
            timestamp=datetime.fromisoformat(row["@timestamp"]).replace(tzinfo=UTC),
            resource_id=resource.id,
            level=log_level(message),
            message=message,
            origin=DataOrigin.AWS,
        )


# --- deployments -------------------------------------------------------------

# CloudTrail event name -> (resource type, request parameter holding the resource name)
_DEPLOY_EVENTS = {
    "UpdateFunctionCode20150331v2": ResourceType.LAMBDA_FUNCTION,
    "UpdateService": ResourceType.APP_SERVICE,
}


class AwsDeployments(DeploymentProvider):
    """Code updates recorded by CloudTrail (last 90 days, a few minutes delayed)."""

    def __init__(self, cloudtrail: CloudTrailClient) -> None:
        self._cloudtrail = cloudtrail

    def list_deployments(
        self, resources: Sequence[InfrastructureResource], window: TimeWindow
    ) -> list[Deployment]:
        found = []
        for event_name, resource_type in _DEPLOY_EVENTS.items():
            by_name = {r.name: r for r in resources if r.type is resource_type}
            by_name |= {r.arn: r for r in by_name.values() if r.arn}
            if not by_name:
                continue
            for event in self._events(event_name, window):
                names = [r.get("ResourceName", "") for r in event.get("Resources", [])]
                resource = next((by_name[n] for n in names if n in by_name), None)
                if resource:
                    found.append(
                        Deployment(
                            id=event["EventId"],
                            resource_id=resource.id,
                            deployed_at=event["EventTime"],
                            actor=event.get("Username"),
                            description=f"{event_name} on {resource.name}",
                            origin=DataOrigin.AWS,
                        )
                    )
        return sorted(found, key=lambda d: (d.deployed_at, d.id), reverse=True)

    def _events(self, event_name: str, window: TimeWindow) -> Iterator[Any]:
        try:
            pages = self._cloudtrail.get_paginator("lookup_events").paginate(
                LookupAttributes=[{"AttributeKey": "EventName", "AttributeValue": event_name}],
                StartTime=window.start,
                EndTime=window.end,
            )
            for number, page in enumerate(pages, start=1):
                yield from page["Events"]
                if number >= _MAX_CLOUDTRAIL_PAGES:
                    logger.warning("cloudtrail page limit hit", extra={"event_name": event_name})
                    return
        except (ClientError, BotoCoreError) as exc:
            raise _unavailable("CloudTrail", exc) from exc


def aws_providers(
    region: str, timeout_seconds: float = 5.0, clock: Callable[[], datetime] = utc_now
) -> Providers:
    """Build providers from the standard AWS credential chain. Makes no AWS calls."""
    session = boto3.Session(region_name=region)
    config = Config(
        connect_timeout=timeout_seconds,
        read_timeout=timeout_seconds,
        retries={"max_attempts": 3, "mode": "standard"},
    )
    return Providers(
        origin=DataOrigin.AWS,
        resources=AwsResources(
            session.client("resourcegroupstaggingapi", config=config),
            session.client("apigateway", config=config),
            region,
        ),
        metrics=AwsMetrics(session.client("cloudwatch", config=config), clock),
        logs=AwsLogs(session.client("logs", config=config)),
        deployments=AwsDeployments(session.client("cloudtrail", config=config)),
        costs=None,  # Cost Explorer integration is Phase 9
    )
