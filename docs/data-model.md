# Data model

Domain models live in `packages/core` (Pydantic, strict: unknown fields rejected,
timestamps must be timezone-aware and are normalised to UTC, money is `Decimal`).
Persistence lives in `packages/storage`.

## Entities

| Model | Persisted | Notes |
| --- | --- | --- |
| `InfrastructureResource` | yes | `depends_on` feeds correlation |
| `InfrastructureEvent` | yes | `fingerprint` is the deduplication key |
| `Incident` | yes | versioned; enforced status transitions |
| `IncidentEvent` | yes | timeline / audit trail, child of an incident |
| `Investigation` | yes | embeds report, evidence references and tool executions |
| `Recommendation` | yes | versioned, child of an incident |
| `Approval` | yes | record of a human decision, child of a recommendation |
| `CostAnomaly` | yes | |
| `EvidenceReference` | inside reports | conclusions may only cite evidence in the same report |
| `MetricSample`, `CostRecord` | no | read on demand from the provider |
| `IntegrationStatus` | no | computed on request |

IDs are prefixed ULIDs (`inc_01J...`): unique and sortable by creation time.

## DynamoDB table

One on-demand table, two global secondary indexes.

| Access pattern | Index | Partition key | Sort key |
| --- | --- | --- | --- |
| Get by ID | table | `PK = <entity>#<id>` | `SK = #` |
| List a type, newest first | `gsi1-by-type` | `GSI1PK = <entity>` | `GSI1SK = <timestamp>#<id>` |
| List children of a parent | `gsi2-by-parent` (sparse) | `GSI2PK = <entity>#p#<parent>` | `GSI2SK = <timestamp>#<id>` |

- `data` holds the entity as JSON; filterable fields are copied to `f_<name>`.
- Versioned entities use a conditional write on `version`; a stale write fails
  with `version_conflict` (HTTP 409).
- Pagination cursors are opaque and encode the last item's sort key.

Trade-offs are recorded in
[ADR 0002](decisions/0002-single-table-dynamodb.md).
