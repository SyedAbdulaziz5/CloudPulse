# ADR 0001: Monorepo layout and DEMO/AWS provider strategy

- Status: Accepted
- Date: 2026-12-02

## Context

CloudPulse has a Next.js dashboard, a Python API, an event-ingestion Lambda,
shared detection/correlation logic, and Terraform. It must run fully in a
DEMO mode with no AWS credentials or paid AI access, and in an AWS mode
against real resources. There is currently no AWS account available, so the
AWS paths must be verifiable without one.

## Decision

1. **Single monorepo** with clear boundaries:
   - `apps/web`: Next.js dashboard (npm).
   - `packages/core`: shared Pydantic domain models and pure business logic
     (detection, correlation, cost analysis). No I/O.
   - `packages/storage`: repository interfaces and DynamoDB/in-memory backends.
   - `services/api`: FastAPI HTTP layer.
   - `services/ingest`: SQS-triggered Lambda consumer.
   - `infra/terraform`: infrastructure as code.
   - Python packages form a **uv workspace** so services share `core`
     without publishing it.
2. **Provider interfaces** (metrics, logs, deployments, resources, costs, LLM)
   with two implementations each: a deterministic, seeded **simulation
   provider** and a real **AWS provider** (boto3). Business logic depends
   only on the interfaces; demo data never leaks into it.
3. **Verification without an AWS account**: AWS providers are tested with
   `moto` and botocore stubs; the event pipeline runs on LocalStack; Terraform
   is validated in CI but not applied to a live account.
4. **DynamoDB Local** is the local datastore so local behavior matches the
   production data model.

## Consequences

- One `make check` runs everything CI runs.
- Two implementations per provider is more code, but makes the DEMO mode
  honest and the AWS mode testable.
- Claims about AWS behavior are limited to what mocks, LocalStack and
  Terraform validation prove; the README states this explicitly.
