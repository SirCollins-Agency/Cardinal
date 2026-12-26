# ADR 0001: Canonical CBOR for internal records, JSON at edges

- Status: Accepted
- Date: 2026-12-26

## Context

Cardinal needs deterministic hashing and a tamper-evident event log for its graph/fabric, while
models, MCP, UI HTTP APIs and configuration are JSON-oriented. Encoding ambiguity (map key order,
float widths, indefinite lengths) would make cross-language hash chains fragile.

## Decision

Use deterministic CBOR (RFC 8949 Section 4.2.1) for internal trust envelopes, events, audit
receipts, `.cardinal-thread` bundles and digest calculations. Keep JSON at model/MCP/UI/export
edges where protocols require it. Implement the codec in both Python and dependency-free Rust with
shared golden vectors.

## Consequences

- Hashes are stable across Python and Rust and across platforms.
- Internal integer-key records use compact, explicit CDDL (`schemas/cardinal.cddl`).
- JSON configuration remains easy for users/tools to inspect; conversion happens at boundaries.
- Two implementations must be kept aligned by golden-vector tests (done in CI).
- Canonical encoding is not encryption; secret redaction is handled separately on export.
