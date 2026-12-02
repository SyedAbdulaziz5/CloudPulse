from datetime import UTC, date, datetime, timedelta

import pytest
from pydantic import ValidationError

from cloudpulse_core.health import evaluate_health, total
from cloudpulse_core.metric_catalog import CATALOG
from cloudpulse_core.models import (
    DataOrigin,
    Environment,
    HealthStatus,
    InfrastructureResource,
    MetricName,
    MetricStatistic,
    ResourceType,
)
from cloudpulse_core.providers import (
    MetricAvailability,
    Providers,
    ResourceNotFoundError,
    TimeWindow,
    choose_period,
)
from cloudpulse_providers import simulation_providers

NOW = datetime(2026, 12, 2, 15, 0, 30, tzinfo=UTC)  # a Wednesday
HOUR = TimeWindow(start=NOW - timedelta(hours=1), end=NOW)
WEEKS = TimeWindow(start=NOW - timedelta(days=21), end=NOW)


def build(seed: int = 42, now: datetime = NOW) -> Providers:
    return simulation_providers(seed=seed, clock=lambda: now)


def find(providers: Providers, name: str) -> InfrastructureResource:
    return next(r for r in providers.resources.list_resources() if r.name == name)


def snapshot(providers: Providers) -> object:
    resources = providers.resources.list_resources()
    return (
        resources,
        providers.metrics.get_series(resources, HOUR),
        providers.deployments.list_deployments(resources, WEEKS),
        providers.logs.search(find(providers, "orders-service-prod"), HOUR),
        providers.costs.daily_costs(date(2026, 11, 1), date(2026, 12, 1))
        if providers.costs
        else None,
    )


def test_same_seed_gives_identical_data_and_other_seed_differs() -> None:
    assert snapshot(build()) == snapshot(build())
    assert snapshot(build(seed=1)) != snapshot(build(seed=2))


def test_history_does_not_change_as_time_passes() -> None:
    api = find(build(), "orders-api-prod")
    window = TimeWindow(start=HOUR.start, end=HOUR.end + timedelta(hours=1))
    before = build().metrics.get_series([api], window)[api.id]
    after = build(now=NOW + timedelta(minutes=10)).metrics.get_series([api], window)[api.id]
    for old, new in zip(before, after, strict=True):
        assert new.points[: len(old.points)] == old.points
        assert len(new.points) == len(old.points) + 10


def test_no_points_outside_window_or_in_the_future() -> None:
    providers = build()
    window = TimeWindow(start=NOW - timedelta(minutes=30), end=NOW + timedelta(hours=1))
    resources = providers.resources.list_resources()
    for series in providers.metrics.get_series(resources, window).values():
        for item in series:
            assert item.points
            for point in item.points:
                assert point.timestamp >= window.start
                assert point.timestamp + timedelta(seconds=item.period_seconds) <= NOW


def test_inventory_covers_environments_types_and_valid_dependencies() -> None:
    resources = build().resources.list_resources()
    ids = {r.id for r in resources}
    assert len(ids) == len(resources) == 30
    assert {r.type for r in resources} == set(ResourceType)
    assert {r.environment for r in resources} == {
        Environment.DEV,
        Environment.STAGING,
        Environment.PROD,
    }
    assert all(set(r.depends_on) <= ids for r in resources)
    assert all(r.origin is DataOrigin.SIMULATED for r in resources)


def test_values_are_plausible() -> None:
    providers = build()
    resources = providers.resources.list_resources()
    everything = providers.metrics.get_series(resources, HOUR)
    for series in everything.values():
        by_key = {(s.metric, s.statistic): s.points for s in series}
        for metric in (MetricName.LATENCY, MetricName.DURATION):
            if (metric, MetricStatistic.P50) in by_key:
                pairs = zip(
                    by_key[metric, MetricStatistic.P50],
                    by_key[metric, MetricStatistic.P95],
                    strict=True,
                )
                assert all(p50.value < p95.value for p50, p95 in pairs)
        errors = total(series, MetricName.ERRORS_5XX)
        if errors is not None:
            assert errors <= (total(series, MetricName.REQUEST_COUNT) or 0)
        assert all(p.value >= 0 for s in series for p in s.points)


def test_unsupported_metric_is_reported_not_invented() -> None:
    providers = build()
    database = find(providers, "orders-db-prod")
    [series] = providers.metrics.get_series([database], HOUR, [MetricName.MEMORY_UTILIZATION])[
        database.id
    ]
    assert series.availability is MetricAvailability.UNSUPPORTED
    assert series.points == []
    assert series.reason


def test_health_is_mostly_green_with_one_known_warning() -> None:
    providers = build()
    resources = providers.resources.list_resources()
    window = TimeWindow(start=NOW - timedelta(minutes=15), end=NOW)
    series = providers.metrics.get_series(resources, window)
    health = {r.name: evaluate_health(series[r.id]) for r in resources}
    assert health["orders-api-prod"] is HealthStatus.HEALTHY
    assert health["notifications-worker-staging"] is HealthStatus.WARNING
    assert health["notifications-queue-prod"] is HealthStatus.UNKNOWN  # nothing to judge
    assert HealthStatus.CRITICAL not in health.values()


def test_log_search_filters_limits_and_orders() -> None:
    providers = build()
    service = find(providers, "orders-service-prod")
    result = providers.logs.search(service, HOUR, limit=10)
    assert len(result.entries) == 10
    assert result.truncated
    stamps = [e.timestamp for e in result.entries]
    assert stamps == sorted(stamps, reverse=True)
    assert providers.logs.search(service, HOUR, text="no such text").entries == []
    assert not providers.logs.search(find(providers, "storefront-assets-prod"), HOUR).available


def test_deployments_are_weekday_and_in_window() -> None:
    providers = build()
    found = providers.deployments.list_deployments(providers.resources.list_resources(), WEEKS)
    assert found
    assert all(d.deployed_at.weekday() < 5 for d in found)
    assert all(WEEKS.start <= d.deployed_at < WEEKS.end for d in found)


def test_costs_exclude_incomplete_today() -> None:
    costs = build().costs
    assert costs
    records = costs.daily_costs(date(2026, 11, 30), date(2026, 12, 5))
    assert {r.day for r in records} == {date(2026, 11, 30), date(2026, 12, 1)}


def test_unknown_resource() -> None:
    with pytest.raises(ResourceNotFoundError):
        build().resources.get_resource("res_nope")


def test_time_window_limits() -> None:
    with pytest.raises(ValidationError, match="after start"):
        TimeWindow(start=NOW, end=NOW)
    with pytest.raises(ValidationError, match="31 days"):
        TimeWindow(start=NOW - timedelta(days=32), end=NOW)


def test_period_respects_length_and_cloudwatch_retention() -> None:
    assert choose_period(HOUR, NOW) == 60
    assert choose_period(HOUR, NOW + timedelta(days=20)) == 300
    assert choose_period(HOUR, NOW + timedelta(days=80)) == 3600
    assert choose_period(WEEKS, NOW) == 3600


def test_catalog_lists_every_resource_type() -> None:
    assert set(CATALOG) == set(ResourceType)
