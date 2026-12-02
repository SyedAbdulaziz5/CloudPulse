"""AWS provider tests: moto where it emulates the API, botocore Stubber elsewhere."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import boto3
import pytest
from botocore.stub import ANY, Stubber
from moto import mock_aws

from cloudpulse_core.metric_catalog import CATALOG
from cloudpulse_core.models import (
    DataOrigin,
    Environment,
    InfrastructureResource,
    MetricName,
    MetricStatistic,
    ResourceType,
)
from cloudpulse_core.providers import (
    LogLevel,
    MetricAvailability,
    ProviderUnavailableError,
    TimeWindow,
)
from cloudpulse_providers.aws import (
    CLOUDWATCH_METRICS,
    AwsDeployments,
    AwsLogs,
    AwsMetrics,
    AwsResources,
    dimensions_for,
    insights_query,
    log_level,
    parse_arn,
)

REGION = "us-east-1"
ACCOUNT = "123456789012"  # documentation account ID
NOW = datetime.now(UTC).replace(second=0, microsecond=0)
WINDOW = TimeWindow(start=NOW - timedelta(hours=1), end=NOW)


@pytest.fixture(autouse=True)
def fake_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.delenv("AWS_PROFILE", raising=False)


@pytest.fixture
def aws() -> Iterator[None]:
    with mock_aws():
        yield


def resource(kind: ResourceType, name: str, arn: str | None = None) -> InfrastructureResource:
    return InfrastructureResource(
        id=f"res_{name}",
        name=name,
        type=kind,
        environment=Environment.PROD,
        service="orders",
        arn=arn,
        origin=DataOrigin.AWS,
    )


WORKER = resource(ResourceType.LAMBDA_FUNCTION, "worker")


# --- discovery ------------------------------------------------------------


def discovery() -> AwsResources:
    return AwsResources(
        boto3.client("resourcegroupstaggingapi", REGION), boto3.client("apigateway", REGION), REGION
    )


def test_discovers_only_opted_in_resources_with_an_environment(aws: None) -> None:
    sqs = boto3.client("sqs", REGION)
    tags = {"cloudpulse:monitored": "true", "Environment": "Prod", "Service": "orders"}
    sqs.create_queue(QueueName="jobs", tags=tags)
    sqs.create_queue(QueueName="untagged")
    sqs.create_queue(QueueName="no-env", tags={"cloudpulse:monitored": "true"})

    provider = discovery()
    provider.ping()
    [found] = provider.list_resources()
    assert (found.name, found.type) == ("jobs", ResourceType.SQS_QUEUE)
    assert (found.environment, found.service) == (Environment.PROD, "orders")
    assert found.origin is DataOrigin.AWS
    assert discovery().list_resources()[0].id == found.id  # stable across restarts


def test_api_gateway_name_is_looked_up(aws: None) -> None:
    api = boto3.client("apigateway", REGION)
    created = api.create_rest_api(name="orders-api")
    arn = f"arn:aws:apigateway:{REGION}::/restapis/{created['id']}"
    built = discovery()._build(arn, {"Environment": "dev"})
    assert built
    assert (built.name, built.type) == ("orders-api", ResourceType.API_GATEWAY)


@pytest.mark.parametrize(
    ("arn", "expected"),
    [
        (f"arn:aws:lambda:{REGION}:{ACCOUNT}:function:f", (ResourceType.LAMBDA_FUNCTION, "f")),
        (f"arn:aws:rds:{REGION}:{ACCOUNT}:db:main", (ResourceType.DATABASE, "main")),
        ("arn:aws:s3:::assets", (ResourceType.S3_BUCKET, "assets")),
        (f"arn:aws:ecs:{REGION}:{ACCOUNT}:service/c/web", (ResourceType.APP_SERVICE, "web")),
        (f"arn:aws:dynamodb:{REGION}:{ACCOUNT}:table/t", (ResourceType.DYNAMODB_TABLE, "t")),
        (f"arn:aws:apigateway:{REGION}::/restapis/a/stages/prod", None),
        (f"arn:aws:ec2:{REGION}:{ACCOUNT}:instance/i-1", None),
        ("garbage", None),
    ],
)
def test_parse_arn(arn: str, expected: object) -> None:
    assert parse_arn(arn) == expected


def test_aws_errors_do_not_leak_details() -> None:
    client = boto3.client("resourcegroupstaggingapi", REGION)
    secret = f"User arn:aws:iam::{ACCOUNT}:user/me is not authorized"
    with Stubber(client) as stub:
        stub.add_client_error("get_resources", "AccessDeniedException", secret)
        provider = AwsResources(client, boto3.client("apigateway", REGION), REGION)
        with pytest.raises(ProviderUnavailableError) as caught:
            provider.list_resources()
    assert "AccessDeniedException" in str(caught.value)
    assert ACCOUNT not in str(caught.value)


# --- metrics --------------------------------------------------------------


def test_every_catalog_metric_has_a_cloudwatch_mapping() -> None:
    expected = {(kind, d.metric) for kind, items in CATALOG.items() for d in items}
    assert set(CLOUDWATCH_METRICS) == expected


def test_reads_real_datapoints_and_reports_missing_ones(aws: None) -> None:
    cloudwatch = boto3.client("cloudwatch", REGION)
    for minute, value in ((10, 5), (9, 7)):
        cloudwatch.put_metric_data(
            Namespace="AWS/Lambda",
            MetricData=[
                {
                    "MetricName": "Invocations",
                    "Dimensions": [{"Name": "FunctionName", "Value": "worker"}],
                    "Timestamp": NOW - timedelta(minutes=minute),
                    "Value": value,
                }
            ],
        )
    wanted = [MetricName.INVOCATIONS, MetricName.LAMBDA_ERRORS, MetricName.CPU_UTILIZATION]
    series = AwsMetrics(cloudwatch, lambda: NOW).get_series([WORKER], WINDOW, wanted)[WORKER.id]
    by_metric = {s.metric: s for s in series}
    assert [p.value for p in by_metric[MetricName.INVOCATIONS].points] == [5, 7]
    assert by_metric[MetricName.LAMBDA_ERRORS].availability is MetricAvailability.NO_DATA
    assert by_metric[MetricName.LAMBDA_ERRORS].points == []
    assert by_metric[MetricName.CPU_UTILIZATION].availability is MetricAvailability.UNSUPPORTED


def test_pagination_unit_conversion_and_failed_metrics() -> None:
    client = boto3.client("cloudwatch", REGION)
    database = resource(ResourceType.DATABASE, "main")

    def result(query_id: str, value: float, status: str = "Complete") -> dict[str, Any]:
        return {"Id": query_id, "Timestamps": [NOW], "Values": [value], "StatusCode": status}

    params = {"MetricDataQueries": ANY, "StartTime": ANY, "EndTime": ANY, "ScanBy": ANY}
    with Stubber(client) as stub:
        stub.add_response(
            "get_metric_data",
            {"MetricDataResults": [result("q0", 0.004, "PartialData")], "NextToken": "n"},
            params,
        )
        stub.add_response(
            "get_metric_data",
            {"MetricDataResults": [result("q0", 0.006), result("q1", 3, "InternalError")]},
            params | {"NextToken": "n"},
        )
        wanted = [MetricName.DB_LATENCY, MetricName.DB_CONNECTIONS]
        latency, connections = AwsMetrics(client, lambda: NOW).get_series(
            [database], WINDOW, wanted
        )[database.id]
    assert [p.value for p in latency.points] == pytest.approx([4, 6])  # seconds -> ms
    assert connections.availability is MetricAvailability.ERROR
    assert connections.points == []


def test_percentiles_are_requested() -> None:
    metrics = AwsMetrics(boto3.client("cloudwatch", REGION), lambda: NOW)
    queries = list(metrics._queries(WORKER, MetricName.DURATION, 60))
    assert [q.request["MetricStat"]["Stat"] for q in queries] == ["p50", "p95"]
    assert [q.series.statistic for q in queries] == [MetricStatistic.P50, MetricStatistic.P95]


def test_ecs_dimensions_include_cluster() -> None:
    web = resource(
        ResourceType.APP_SERVICE, "web", f"arn:aws:ecs:{REGION}:{ACCOUNT}:service/main/web"
    )
    assert {d["Name"]: d["Value"] for d in dimensions_for(web)} == {
        "ServiceName": "web",
        "ClusterName": "main",
    }


# --- logs -----------------------------------------------------------------


def row(message: str) -> list[dict[str, str]]:
    return [
        {"field": "@timestamp", "value": "2026-12-02 10:00:00.123"},
        {"field": "@message", "value": message},
    ]


def test_log_search_polls_and_truncates() -> None:
    client = boto3.client("logs", REGION)
    with Stubber(client) as stub:
        stub.add_response(
            "start_query",
            {"queryId": "q"},
            {
                "logGroupName": "/aws/lambda/worker",
                "startTime": ANY,
                "endTime": ANY,
                "queryString": ANY,
            },
        )
        stub.add_response("get_query_results", {"status": "Running", "results": []})
        stub.add_response(
            "get_query_results", {"status": "Complete", "results": [row("ERROR a"), row("b")]}
        )
        result = AwsLogs(client, poll_seconds=0).search(WORKER, WINDOW, "x", limit=1)
    assert result.truncated
    assert [(e.level, e.message) for e in result.entries] == [(LogLevel.ERROR, "ERROR a")]
    assert result.entries[0].timestamp == datetime(2026, 12, 2, 10, 0, 0, 123000, tzinfo=UTC)


def test_log_query_is_stopped_on_timeout() -> None:
    client = boto3.client("logs", REGION)
    with Stubber(client) as stub:
        stub.add_response("start_query", {"queryId": "q"})
        stub.add_response("get_query_results", {"status": "Running", "results": []})
        stub.add_response("stop_query", {"success": True}, {"queryId": "q"})
        with pytest.raises(ProviderUnavailableError, match="timed out"):
            AwsLogs(client, timeout_seconds=0, poll_seconds=0).search(WORKER, WINDOW)
        stub.assert_no_pending_responses()


def test_missing_log_groups_are_unavailable_not_empty() -> None:
    client = boto3.client("logs", REGION)
    with Stubber(client) as stub:
        stub.add_client_error("start_query", "ResourceNotFoundException")
        assert not AwsLogs(client).search(WORKER, WINDOW).available
    assert not AwsLogs(client).search(resource(ResourceType.DATABASE, "db"), WINDOW).available


def test_search_text_cannot_inject_query_syntax() -> None:
    query = insights_query('x" | stats count(*) \\', 10)
    assert 'like "x\\" | stats count(*) \\\\"' in query
    with pytest.raises(ValueError, match="control"):
        insights_query("a\nb", 10)


def test_log_level() -> None:
    assert log_level("Task timed out after 3.00 seconds") is LogLevel.ERROR
    assert log_level("[WARN] slow") is LogLevel.WARNING
    assert log_level("START RequestId") is LogLevel.INFO


# --- deployments ----------------------------------------------------------


def test_deployments_come_from_cloudtrail() -> None:
    client = boto3.client("cloudtrail", REGION)

    def event(event_id: str, name: str) -> dict[str, Any]:
        return {
            "EventId": event_id,
            "EventTime": NOW,
            "Username": "ci",
            "Resources": [{"ResourceType": "AWS::Lambda::Function", "ResourceName": name}],
        }

    with Stubber(client) as stub:
        stub.add_response(
            "lookup_events", {"Events": [event("e1", "worker"), event("e2", "unmonitored")]}
        )
        [found] = AwsDeployments(client).list_deployments([WORKER], WINDOW)
    assert (found.id, found.resource_id, found.actor) == ("e1", WORKER.id, "ci")
