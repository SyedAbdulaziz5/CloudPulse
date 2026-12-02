# CloudPulse

**AI-powered cloud operations, incident investigation and FinOps platform for AWS.**

[![CI](https://github.com/SyedAbdulaziz5/CloudPulse/actions/workflows/ci.yml/badge.svg)](https://github.com/SyedAbdulaziz5/CloudPulse/actions/workflows/ci.yml)

CloudPulse collects infrastructure metrics and events, detects abnormal
behavior, correlates related signals into incidents, investigates them with an
evidence-grounded AI agent, tracks AWS spending anomalies, and recommends
corrective actions that require human approval.

> **Status: under active development (Phase 2 of 14 complete: simulation and AWS data providers).**
> This README grows with each phase. Nothing below is claimed as built until
> its phase is complete.

## Planned architecture

```
CloudWatch alarms / AWS events
        │
        ▼
  EventBridge ──► SQS (+ DLQ) ──► Lambda consumer ──► Detection & correlation
                                                          │
                                   DynamoDB (incidents) ◄─┤
                                   S3 (evidence)       ◄──┘
                                          │
              FastAPI ◄───────────────────┘
                 │        ▲
                 ▼        │ read-only tools
         Next.js dashboard   LangGraph investigator (Amazon Bedrock / rule-based fallback)
```

## Modes

| Mode   | Data source                         | Needs AWS credentials |
| ------ | ----------------------------------- | --------------------- |
| `demo` | Deterministic, seeded simulation    | No                    |
| `aws`  | Real AWS APIs via least-privilege IAM | Yes                 |

AWS integrations are written with boto3 and tested with `moto` and botocore
stubs. They have not been run against a live account. LocalStack arrives in Phase 4. See [ADR 0001](docs/decisions/0001-monorepo-and-provider-strategy.md).

## Repository layout

```
apps/web            Next.js dashboard (TypeScript, Tailwind)
packages/core       Shared domain models and business logic (Python)
packages/storage    Repositories: in-memory and DynamoDB
packages/providers  Infrastructure data: simulation and AWS (read-only)
services/api        FastAPI backend
services/ingest     Event ingestion Lambda (EventBridge → SQS → Lambda)
examples/           Sample Lambda workload to monitor
infra/terraform     Infrastructure as code
docs/               Architecture docs and decision records
```

## Local development

Requirements: Python 3.12, [uv](https://docs.astral.sh/uv/), Node.js 24+, Docker.

```bash
cp .env.example .env
make install     # Python + web dependencies
make up          # DynamoDB Local + API in Docker (http://localhost:8080/health)
make web         # Dashboard at http://localhost:3100
make check       # Lint, type-check and test everything (needs `make up`)
make hooks       # Install pre-commit hooks (secret scanning, formatting)
```

API docs (OpenAPI) are at http://localhost:8080/docs. The storage design is in
[docs/data-model.md](docs/data-model.md), and the data providers in
[docs/providers.md](docs/providers.md).

## Tech stack

Next.js · React · TypeScript · Tailwind · FastAPI · Pydantic · boto3 ·
LangGraph · Amazon Bedrock · EventBridge · SQS · Lambda · DynamoDB · S3 ·
CloudWatch · Cost Explorer · Terraform · Docker · GitHub Actions

## License

[MIT](LICENSE)
