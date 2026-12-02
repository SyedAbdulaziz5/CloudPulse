"""Structured enums shared across CloudPulse."""

from __future__ import annotations

from enum import StrEnum


class DataOrigin(StrEnum):
    """Where a piece of data came from. Simulated data is always labelled in the UI."""

    SIMULATED = "simulated"
    AWS = "aws"


class Environment(StrEnum):
    DEV = "dev"
    STAGING = "staging"
    PROD = "prod"
    SANDBOX = "sandbox"  # disposable environment; the only target for controlled remediation


class ResourceType(StrEnum):
    LAMBDA_FUNCTION = "lambda_function"
    API_GATEWAY = "api_gateway"
    DATABASE = "database"
    S3_BUCKET = "s3_bucket"
    APP_SERVICE = "app_service"
    SQS_QUEUE = "sqs_queue"
    DYNAMODB_TABLE = "dynamodb_table"


class HealthStatus(StrEnum):
    HEALTHY = "healthy"
    WARNING = "warning"
    CRITICAL = "critical"
    UNKNOWN = "unknown"


class Severity(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"

    @property
    def rank(self) -> int:
        return _SEVERITY_RANK[self]


_SEVERITY_RANK = {Severity.LOW: 1, Severity.MEDIUM: 2, Severity.HIGH: 3, Severity.CRITICAL: 4}


class MetricName(StrEnum):
    CPU_UTILIZATION = "cpu_utilization"
    MEMORY_UTILIZATION = "memory_utilization"
    REQUEST_COUNT = "request_count"
    LATENCY = "latency"
    ERRORS_4XX = "errors_4xx"
    ERRORS_5XX = "errors_5xx"
    INVOCATIONS = "invocations"
    LAMBDA_ERRORS = "lambda_errors"
    THROTTLES = "throttles"
    DURATION = "duration"
    DB_CONNECTIONS = "db_connections"
    DB_LATENCY = "db_latency"


class MetricStatistic(StrEnum):
    AVERAGE = "average"
    SUM = "sum"
    MAXIMUM = "maximum"
    P50 = "p50"
    P95 = "p95"


class MetricUnit(StrEnum):
    PERCENT = "percent"
    COUNT = "count"
    MILLISECONDS = "milliseconds"
    BYTES = "bytes"


class EventSource(StrEnum):
    CLOUDWATCH_ALARM = "cloudwatch_alarm"
    DEPLOYMENT = "deployment"
    LAMBDA = "lambda"
    API_GATEWAY = "api_gateway"
    DATABASE = "database"
    COST_ANOMALY = "cost_anomaly"
    DETECTOR = "detector"
    MANUAL = "manual"


class IncidentStatus(StrEnum):
    OPEN = "open"
    INVESTIGATING = "investigating"
    MITIGATED = "mitigated"
    RESOLVED = "resolved"


class IncidentEventKind(StrEnum):
    CREATED = "created"
    EVENT_ATTACHED = "event_attached"
    STATUS_CHANGED = "status_changed"
    SEVERITY_CHANGED = "severity_changed"
    INVESTIGATION_STARTED = "investigation_started"
    INVESTIGATION_COMPLETED = "investigation_completed"
    RECOMMENDATION_CREATED = "recommendation_created"
    APPROVAL_DECIDED = "approval_decided"
    NOTE = "note"


class InvestigationStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class InvestigationEngine(StrEnum):
    BEDROCK_LLM = "bedrock_llm"
    RULE_BASED = "rule_based"  # deterministic fallback; never presented as an LLM result


class Confidence(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"


class ToolExecutionStatus(StrEnum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    TIMED_OUT = "timed_out"
    REJECTED = "rejected"  # parameter validation or limit violation


class EvidenceKind(StrEnum):
    METRIC_WINDOW = "metric_window"
    LOG_EXCERPT = "log_excerpt"
    DEPLOYMENT = "deployment"
    COST_RECORD = "cost_record"
    INFRA_EVENT = "infra_event"
    RESOURCE_CONFIG = "resource_config"
    RUNBOOK = "runbook"


class RecommendationStatus(StrEnum):
    PROPOSED = "proposed"
    APPROVED = "approved"
    REJECTED = "rejected"
    RESOLVED = "resolved"


class RecommendationMode(StrEnum):
    ADVISORY = "advisory"  # human performs the action
    ALLOWLISTED_ACTION = "allowlisted_action"  # simulated, approval-gated, sandbox only


class RiskLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class ApprovalDecision(StrEnum):
    APPROVED = "approved"
    REJECTED = "rejected"
    RESOLVED = "resolved"


class ActorRole(StrEnum):
    VIEWER = "viewer"
    ENGINEER = "engineer"
    APPROVER = "approver"


class CostAnomalySource(StrEnum):
    AWS_COST_ANOMALY_DETECTION = "aws_cost_anomaly_detection"
    LOCAL_DETECTOR = "local_detector"


class CostAnomalyStatus(StrEnum):
    OPEN = "open"
    ACKNOWLEDGED = "acknowledged"
    RESOLVED = "resolved"


class IntegrationState(StrEnum):
    CONNECTED = "connected"
    DEGRADED = "degraded"
    UNAVAILABLE = "unavailable"
    DISABLED = "disabled"


class OperatingMode(StrEnum):
    DEMO = "demo"
    AWS = "aws"
