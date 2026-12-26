# ADR 0002: SQLite event log with materialized graph projections

- Status: Accepted
- Date: 2026-12-26

## Context

The agent needs queryable memory with provenance, taint, TTL, auditability, forget/delete and
portable export. A heavy graph database or hidden vector store would add size, background memory
and opaque state to a phone app.

## Decision

Use SQLite in app-private storage as the sole source of truth: append-only hash-chained events
(canonical CBOR) plus rebuildable materialized node/edge projections, metadata tables and
content-addressed blobs. Query the materialized tables for normal operations; `forget` appends an
event and removes projections; `rebuild_projection` replays events. Export a self-contained
`.cardinal-thread` bundle with default secret redaction and re-chaining.

## Consequences

- Small footprint, transactional durability, easy backup/export and testability.
- Projections can be rebuilt and verified against the event chain.
- No graph server, no network dependency, no hidden memory outside SQLite and blobs.
- Projection queries are simple SQL rather than a graph query language; complex analytics can be
  added later as replayable projections.
