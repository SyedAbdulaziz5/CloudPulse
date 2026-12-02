"""Derive resource health from recent metrics using fixed thresholds.

This is a coarse current-state indicator. Incident detection (baselines, windows,
configurable thresholds) is a separate engine.
"""

from __future__ import annotations

from collections.abc import Sequence

from cloudpulse_core.models import HealthStatus, MetricName, MetricStatistic
from cloudpulse_core.providers import MetricSeries

# (warning, critical)
ERROR_RATE_PERCENT = (2.0, 10.0)
LEVEL_THRESHOLDS: dict[MetricName, tuple[float, float]] = {
    MetricName.CPU_UTILIZATION: (80.0, 95.0),
    MetricName.MEMORY_UTILIZATION: (85.0, 95.0),
    MetricName.DB_LATENCY: (50.0, 200.0),
}
_ERROR_PAIRS = (
    (MetricName.ERRORS_5XX, MetricName.REQUEST_COUNT),
    (MetricName.LAMBDA_ERRORS, MetricName.INVOCATIONS),
)


def total(series: Sequence[MetricSeries], metric: MetricName) -> float | None:
    """Sum over the window, or None when there is no data."""
    points = [
        p.value
        for s in series
        if s.metric is metric and s.statistic is MetricStatistic.SUM
        for p in s.points
    ]
    return sum(points) if points else None


def traffic(series: Sequence[MetricSeries]) -> tuple[float, float] | None:
    """(requests, errors) for resources that report both, else None."""
    for errors_metric, requests_metric in _ERROR_PAIRS:
        requests, errors = total(series, requests_metric), total(series, errors_metric)
        if requests is not None and errors is not None:
            return requests, errors
    return None


def _grade(value: float, thresholds: tuple[float, float]) -> HealthStatus:
    warning, critical = thresholds
    if value >= critical:
        return HealthStatus.CRITICAL
    return HealthStatus.WARNING if value >= warning else HealthStatus.HEALTHY


def evaluate_health(series: Sequence[MetricSeries]) -> HealthStatus:
    """Worst grade across known signals; UNKNOWN when nothing can be judged."""
    grades: list[HealthStatus] = []
    counts = traffic(series)
    if counts and counts[0] > 0:
        grades.append(_grade(100 * counts[1] / counts[0], ERROR_RATE_PERCENT))
    for item in series:
        thresholds = LEVEL_THRESHOLDS.get(item.metric)
        if thresholds and item.points:
            average = sum(p.value for p in item.points) / len(item.points)
            grades.append(_grade(average, thresholds))
    for status in (HealthStatus.CRITICAL, HealthStatus.WARNING, HealthStatus.HEALTHY):
        if status in grades:
            return status
    return HealthStatus.UNKNOWN
