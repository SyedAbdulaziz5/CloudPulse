"""Deterministic simulation provider for DEMO mode.

Every value is a pure function of (seed, resource, metric, time bucket). The same
query always returns the same history, and new points appear as the clock moves.
All output is labelled ``origin=simulated``.
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from cloudpulse_core.clock import utc_now
from cloudpulse_core.ids import IdPrefix, stable_id
from cloudpulse_core.metric_catalog import definition_for
from cloudpulse_core.models import (
    CostRecord,
    DataOrigin,
    Environment,
    InfrastructureResource,
    MetricName,
    MetricStatistic,
    ResourceType,
)
from cloudpulse_core.providers import (
    MAX_LOG_ENTRIES,
    CostProvider,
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
    ResourceProvider,
    TimeWindow,
    choose_period,
    requested_metrics,
    unsupported_series,
)

SIMULATED = DataOrigin.SIMULATED
_CREATED_AT = datetime(2026, 1, 1, tzinfo=UTC)
Clock = Callable[[], datetime]


@dataclass(frozen=True, slots=True)
class Profile:
    """Baseline behaviour of a simulated resource in prod."""

    name: str
    type: ResourceType
    service: str
    depends_on: tuple[str, ...] = ()
    per_second: float = 0.0  # requests or invocations
    latency_ms: float = 0.0
    error_rate: float = 0.002
    cpu: float = 0.0
    memory: float = 0.0
    connections: float = 0.0


_T = ResourceType
PROFILES = (
    Profile("orders-api", _T.API_GATEWAY, "orders", ("orders-service",), 42, 85),
    Profile("orders-service", _T.APP_SERVICE, "orders", ("orders-db",), cpu=38, memory=56),
    Profile("orders-db", _T.DATABASE, "orders", latency_ms=4.5, cpu=34, connections=62),
    Profile("payments-api", _T.API_GATEWAY, "payments", ("payments-handler",), 11, 140),
    Profile("payments-handler", _T.LAMBDA_FUNCTION, "payments", ("payments-db",), 11, 118),
    Profile("payments-db", _T.DATABASE, "payments", latency_ms=3.2, cpu=22, connections=28),
    Profile("notifications-queue", _T.SQS_QUEUE, "notifications"),
    Profile(
        "notifications-worker",
        _T.LAMBDA_FUNCTION,
        "notifications",
        ("notifications-queue",),
        6,
        210,
        0.004,
    ),
    Profile("storefront-assets", _T.S3_BUCKET, "storefront", per_second=95, error_rate=0.0002),
    Profile("storefront-sessions", _T.DYNAMODB_TABLE, "storefront"),
)
_SCALE = {Environment.PROD: 1.0, Environment.STAGING: 0.12, Environment.DEV: 0.03}
# A deliberately unhealthy staging worker, so the demo is not uniformly green.
_ERROR_OVERRIDES = {("notifications-worker", Environment.STAGING): 0.045}

_DEPLOYABLE = {_T.APP_SERVICE, _T.LAMBDA_FUNCTION}
_LOGGING = {_T.APP_SERVICE, _T.LAMBDA_FUNCTION, _T.API_GATEWAY, _T.DATABASE}

# Average prod USD per day.
_DAILY_COST = {
    "Amazon Relational Database Service": 31.0,
    "Amazon Elastic Container Service": 18.5,
    "AWS Lambda": 7.4,
    "Amazon API Gateway": 12.8,
    "Amazon Simple Storage Service": 5.6,
    "AmazonCloudWatch": 4.1,
    "Amazon DynamoDB": 2.9,
    "Amazon Simple Queue Service": 0.6,
}


class Noise:
    """Seeded, stateless pseudo-randomness keyed by arbitrary parts."""

    def __init__(self, seed: int) -> None:
        self._seed = seed

    def unit(self, *parts: object) -> float:
        """Uniform value in [0, 1)."""
        raw = "|".join(str(p) for p in (self._seed, *parts)).encode()
        return int.from_bytes(hashlib.blake2b(raw, digest_size=6).digest()) / 2**48

    def around(self, spread: float, *parts: object) -> float:
        """Multiplier in [1 - spread, 1 + spread)."""
        return 1 + spread * (2 * self.unit(*parts) - 1)


def daily_load(at: datetime) -> float:
    """Traffic multiplier: peaks mid-afternoon UTC, quieter at night and on weekends."""
    hour = at.hour + at.minute / 60
    wave = 1 + 0.45 * math.sin((hour - 9) / 24 * 2 * math.pi)
    return wave * (0.72 if at.weekday() >= 5 else 1.0)


class SimulatedResources(ResourceProvider):
    def __init__(self) -> None:
        self._resources: list[InfrastructureResource] = []
        self.profiles: dict[str, Profile] = {}
        for env in _SCALE:
            for profile in PROFILES:
                resource = InfrastructureResource(
                    id=self._id(env, profile.name),
                    name=f"{profile.name}-{env.value}",
                    type=profile.type,
                    environment=env,
                    service=profile.service,
                    tags={"Environment": env.value, "Service": profile.service},
                    depends_on=[self._id(env, d) for d in profile.depends_on],
                    origin=SIMULATED,
                    created_at=_CREATED_AT,
                    updated_at=_CREATED_AT,
                )
                self._resources.append(resource)
                self.profiles[resource.id] = profile

    @staticmethod
    def _id(env: Environment, name: str) -> str:
        return stable_id(IdPrefix.RESOURCE, f"simulated/{env.value}/{name}")

    def list_resources(self) -> list[InfrastructureResource]:
        return [r.model_copy(deep=True) for r in self._resources]

    def ping(self) -> None:
        return None


def error_rate(profile: Profile, env: Environment) -> float:
    return _ERROR_OVERRIDES.get((profile.name, env), profile.error_rate)


class SimulatedMetrics(MetricsProvider):
    def __init__(self, inventory: SimulatedResources, noise: Noise, clock: Clock) -> None:
        self._inventory = inventory
        self._noise = noise
        self._clock = clock

    def get_series(
        self,
        resources: Sequence[InfrastructureResource],
        window: TimeWindow,
        metrics: Sequence[MetricName] | None = None,
    ) -> dict[str, list[MetricSeries]]:
        now = self._clock()
        period = choose_period(window, now)
        # Only complete periods, aligned to the epoch, so a returned point never changes.
        first = math.ceil(window.start.timestamp() / period) * period
        last = int(min(window.end, now).timestamp()) // period * period
        buckets = range(first, last, period)

        result: dict[str, list[MetricSeries]] = {}
        for resource in resources:
            series = result.setdefault(resource.id, [])
            for metric in requested_metrics(resource, metrics):
                definition = definition_for(resource.type, metric)
                if definition is None:
                    missing = unsupported_series(resource, metric, period)
                    if missing:
                        series.append(missing)
                    continue
                for statistic in definition.statistics:
                    points = [
                        MetricPoint(
                            timestamp=datetime.fromtimestamp(b, UTC),
                            value=self._value(resource, metric, statistic, b, period),
                        )
                        for b in buckets
                    ]
                    series.append(
                        MetricSeries(
                            resource_id=resource.id,
                            metric=metric,
                            statistic=statistic,
                            unit=definition.unit,
                            period_seconds=period,
                            availability=MetricAvailability.AVAILABLE
                            if points
                            else MetricAvailability.NO_DATA,
                            reason=None if points else "no complete periods in this window",
                            points=points,
                            origin=SIMULATED,
                        )
                    )
        return result

    def _value(
        self,
        resource: InfrastructureResource,
        metric: MetricName,
        statistic: MetricStatistic,
        bucket: int,
        period: int,
    ) -> float:
        profile = self._inventory.profiles[resource.id]
        scale = _SCALE[resource.environment]
        load = daily_load(datetime.fromtimestamp(bucket + period / 2, UTC))
        # Resources of one service share this factor, so their signals move together.
        shared = self._noise.around(0.08, resource.environment, resource.service, bucket, period)
        load *= shared

        def jitter(spread: float, *extra: object) -> float:
            return self._noise.around(spread, resource.id, metric, bucket, period, *extra)

        requests = round(profile.per_second * scale * load * period)
        match metric:
            case MetricName.REQUEST_COUNT | MetricName.INVOCATIONS:
                return float(requests)
            case MetricName.ERRORS_5XX | MetricName.LAMBDA_ERRORS:
                return self._round_count(
                    requests * error_rate(profile, resource.environment) * jitter(0.6),
                    resource.id,
                    metric,
                    bucket,
                )
            case MetricName.ERRORS_4XX:
                return self._round_count(requests * 0.013 * jitter(0.4), resource.id, bucket)
            case MetricName.THROTTLES:
                return 0.0
            case MetricName.LATENCY | MetricName.DURATION:
                p50 = profile.latency_ms * (0.85 + 0.15 * load) * jitter(0.07)
                if statistic is MetricStatistic.P95:
                    return round(p50 * 2.4 * jitter(0.12, "p95"), 2)
                return round(p50, 2)
            case MetricName.DB_LATENCY:
                return round(profile.latency_ms * (0.8 + 0.2 * load) * jitter(0.1), 2)
            case MetricName.DB_CONNECTIONS:
                return float(round(profile.connections * max(scale, 0.1) * load * jitter(0.05)))
            case MetricName.CPU_UTILIZATION:
                busy = profile.cpu * (0.35 + 0.65 * scale) * (0.4 + 0.6 * load)
                return round(min(99.0, busy * jitter(0.08)), 2)
            case MetricName.MEMORY_UTILIZATION:
                return round(min(99.0, profile.memory * (0.94 + 0.06 * load) * jitter(0.02)), 2)

    def _round_count(self, expected: float, *key: object) -> float:
        """Round probabilistically so low-traffic resources still see occasional errors."""
        whole = math.floor(expected)
        return float(whole + (self._noise.unit("round", *key) < expected - whole))


_INFO_MESSAGES = {
    _T.API_GATEWAY: "request completed status=200 route=/{service}",
    _T.APP_SERVICE: "handled {service} request",
    _T.LAMBDA_FUNCTION: "processed {service} event",
    _T.DATABASE: "checkpoint complete",
}
_WARNING_MESSAGE = "slow operation exceeded 500ms in {service}"
_ERROR_MESSAGES = (
    "upstream timeout after 3000ms calling dependency of {service}",
    "unhandled exception while processing {service} request",
    "connection reset by peer in {service}",
)


class SimulatedLogs(LogsProvider):
    """A sampled log stream: a few entries per resource per minute."""

    def __init__(self, inventory: SimulatedResources, noise: Noise, clock: Clock) -> None:
        self._inventory = inventory
        self._noise = noise
        self._clock = clock

    def search(
        self,
        resource: InfrastructureResource,
        window: TimeWindow,
        text: str | None = None,
        limit: int = 100,
    ) -> LogSearchResult:
        limit = max(1, min(limit, MAX_LOG_ENTRIES))
        if resource.type not in _LOGGING:
            return LogSearchResult(
                available=False, reason=f"{resource.type.value} has no application logs"
            )
        needle = (text or "").lower()
        entries: list[LogEntry] = []
        end = min(window.end, self._clock())
        for minute in range(
            int(end.timestamp()) // 60, int(window.start.timestamp()) // 60 - 1, -1
        ):
            for entry in self._minute(resource, minute):
                if not window.start <= entry.timestamp < end:
                    continue
                if needle in entry.message.lower():
                    entries.append(entry)
            if len(entries) > limit:
                return LogSearchResult(entries=entries[:limit], truncated=True)
        return LogSearchResult(entries=entries)

    def _minute(self, resource: InfrastructureResource, minute: int) -> list[LogEntry]:
        profile = self._inventory.profiles[resource.id]
        errors = error_rate(profile, resource.environment)
        offsets = sorted(
            (int(60_000 * self._noise.unit("log-t", resource.id, minute, i)) for i in range(3)),
            reverse=True,
        )
        entries = []
        for offset in offsets:
            roll = self._noise.unit("log-level", resource.id, minute, offset)
            if roll < errors:
                pick = int(self._noise.unit("log-msg", resource.id, minute, offset) * 3)
                level, template = LogLevel.ERROR, _ERROR_MESSAGES[pick]
            elif roll < errors + 0.01:
                level, template = LogLevel.WARNING, _WARNING_MESSAGE
            else:
                level, template = LogLevel.INFO, _INFO_MESSAGES[resource.type]
            entries.append(
                LogEntry(
                    timestamp=datetime.fromtimestamp(minute * 60, UTC)
                    + timedelta(milliseconds=offset),
                    resource_id=resource.id,
                    level=level,
                    message=template.format(service=resource.service),
                    origin=SIMULATED,
                )
            )
        return entries


class SimulatedDeployments(DeploymentProvider):
    """Working-hours deployments on some weekdays."""

    def __init__(self, noise: Noise, clock: Clock) -> None:
        self._noise = noise
        self._clock = clock

    def list_deployments(
        self, resources: Sequence[InfrastructureResource], window: TimeWindow
    ) -> list[Deployment]:
        found = []
        end = min(window.end, self._clock())
        for resource in resources:
            if resource.type not in _DEPLOYABLE:
                continue
            day = window.start.date()
            while day <= end.date():
                deployment = self._on_day(resource, day)
                if deployment and window.start <= deployment.deployed_at < end:
                    found.append(deployment)
                day += timedelta(days=1)
        return sorted(found, key=lambda d: (d.deployed_at, d.id), reverse=True)

    def _on_day(self, resource: InfrastructureResource, day: date) -> Deployment | None:
        key = ("deploy", resource.id, day)
        if day.weekday() >= 5 or self._noise.unit(*key) > 0.3:
            return None
        minute = 9 * 60 + int(self._noise.unit(*key, "minute") * 8 * 60)
        version = f"{day:%Y.%m.%d}"
        return Deployment(
            id=stable_id(IdPrefix.EVENT, f"deploy/{resource.id}/{day}"),
            resource_id=resource.id,
            deployed_at=datetime(day.year, day.month, day.day, tzinfo=UTC)
            + timedelta(minutes=minute),
            version=version,
            actor="ci-pipeline",
            description=f"Deployed {resource.name} {version}",
            origin=SIMULATED,
        )


class SimulatedCosts(CostProvider):
    def __init__(self, noise: Noise, clock: Clock) -> None:
        self._noise = noise
        self._clock = clock

    def daily_costs(self, start: date, end: date) -> list[CostRecord]:
        records = []
        day, stop = start, min(end, self._clock().date())  # today is incomplete
        while day < stop:
            for service, base in _DAILY_COST.items():
                for env, scale in _SCALE.items():
                    amount = base * max(scale, 0.08) * self._noise.around(0.07, service, env, day)
                    if day.weekday() >= 5:
                        amount *= 0.88
                    records.append(
                        CostRecord(
                            day=day,
                            service=service,
                            environment=env,
                            amount=Decimal(str(round(amount, 4))),
                            origin=SIMULATED,
                        )
                    )
            day += timedelta(days=1)
        return records


def simulation_providers(seed: int = 42, clock: Clock = utc_now) -> Providers:
    noise = Noise(seed)
    inventory = SimulatedResources()
    return Providers(
        origin=SIMULATED,
        resources=inventory,
        metrics=SimulatedMetrics(inventory, noise, clock),
        logs=SimulatedLogs(inventory, noise, clock),
        deployments=SimulatedDeployments(noise, clock),
        costs=SimulatedCosts(noise, clock),
    )
