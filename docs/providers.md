# Infrastructure data providers

Business logic reads infrastructure data only through the interfaces in
`cloudpulse_core.providers`. `CLOUDPULSE_MODE` selects the implementation.

| Interface | `demo` (simulation) | `aws` (read-only boto3) |
| --- | --- | --- |
| Resources | 30 resources across dev, staging, prod | Resource Groups Tagging API |
| Metrics | Seeded, per time bucket | CloudWatch `GetMetricData` |
| Logs | Sampled message stream | CloudWatch Logs Insights |
| Deployments | Weekday releases | CloudTrail `LookupEvents` |
| Costs | Daily cost per service | Not implemented yet (Phase 9) |

Only resources and metrics have HTTP endpoints so far. Logs, deployments and
costs are used by later phases.

## Simulation

Each value is a pure function of seed, resource, metric and time bucket, so the
same query always returns the same history and new points appear as time passes.
Change `CLOUDPULSE_SIMULATION_SEED` for a different dataset. The staging
notifications worker has a deliberately raised error rate.

## Metric availability

`metric_catalog.py` lists what each resource type exposes, for both modes. A
series is `available`, `no_data`, `unsupported` or `error`; missing values are
never filled in. Examples: RDS has no memory percentage, and S3 request metrics
need an `EntireBucket` request-metrics filter on the bucket.

## AWS mode

Status: tested with moto and botocore stubs. **Not run against a live account.**

Resources opt in with tags: `cloudpulse:monitored=true` and `Environment`
(`dev`, `staging`, `prod`, `sandbox`) are required, `Service` and
`cloudpulse:log-group` are optional. Resources without a valid `Environment` are
skipped with a warning.

Permissions used: `tag:GetResources`, `apigateway:GET`,
`cloudwatch:GetMetricData`, `logs:StartQuery`, `logs:GetQueryResults`,
`logs:StopQuery`, `cloudtrail:LookupEvents`. The scoped policy comes with
Terraform in Phase 11.

Known limits: one region; REST APIs only (not HTTP APIs); database latency is RDS
read latency; log levels are guessed from keywords; at most 5 CloudTrail pages
are read per event type.

## Health

`health.py` grades the last 15 minutes against fixed thresholds (for example a 2%
error rate is a warning, 10% is critical). Resources with nothing to judge are
`unknown`. Incident detection is a separate engine (Phase 5).
