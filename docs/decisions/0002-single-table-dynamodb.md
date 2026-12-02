# ADR 0002: Single DynamoDB table behind a repository interface

- Status: Accepted
- Date: 2026-12-02

## Context

All persisted entities need the same three access patterns: get by ID, list by
type (newest first, filtered), and list by parent.

## Decision

- One on-demand table with two generic indexes, described in
  [data-model.md](../data-model.md).
- A generic `Repository[T]` interface with DynamoDB and in-memory
  implementations. Both run the same contract test suite.
- Store the entity body as a JSON string and copy only filterable fields to
  top-level attributes.

## Consequences

- New entity types need a spec, not new infrastructure.
- Filters are applied after the index read, so a very selective filter over a
  large type reads more than it returns.
- Every entity of a type shares one `gsi1` partition. That is fine at this
  scale; a high-volume deployment would shard the key by time bucket.
- Index reads are eventually consistent; reads by ID are strongly consistent.
- The JSON body cannot be partially updated or queried by arbitrary field.
