# Context graph and `.cardinal-thread`

Cardinal's local agent memory is an event-sourced graph stored in SQLite. SQLite is the source of
truth; typed nodes and edges are materialized projections that can be rebuilt. There is no graph
database server, no hidden memory store, and data stays in app-private storage.

Implementation: `for Android/cardinal_graph.py`; schema: `schemas/cardinal.cddl`.

## Event log

Table `events` stores, in sequence order:

- `seq`, `envelope_id`, `kind`, `actor`, `ts_ms`, `session_id`, `taint`
- `prev_hash` (32 bytes, empty for the first event)
- `hash` = SHA-256(`prev_hash` || canonical-CBOR(envelope))
- `cbor`: canonical deterministic CBOR bytes of the full envelope

Envelope keys (integer keys, CDDL in `schemas/cardinal.cddl`):

1. version `"cardinal-envelope/1"`
2. 16-byte envelope id
3. kind (e.g. `graph.node.upsert`, `graph.edge.upsert`, `graph.node.forget`, `graph.prune`,
   `audit.<domain>`)
4. actor (default `"cardinal"`)
5. timestamp ms
6. session id
7. payload
8. taint: `trusted`, `user`, `derived`, `untrusted`, `synthetic`, `secret`
9. previous hash (empty or 32 bytes)
10. sequence (1-based)
11. provenance map

`verify_chain()` recomputes every event's CBOR and hash chain and reports the first failure.

## Typed projections

Node kinds: `note`, `fact`, `entity`, `message`, `task`, `artifact`, `source`, `model`,
`evidence`, `intent`, `preference`, `routine`, `character`, `workspace`, `project`, `event`,
`tool`, `provider`, `skill`, `summary`.

Edge kinds: `mentions`, `derived_from`, `supports`, `contradicts`, `part_of`, `produced`,
`used_model`, `about`, `follows`, `prefers`, `located_in`, `requires`, `associated_with`,
`authored`, `cites`, `member_of`, `before`, `after`.

Identifiers match `^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$`. Nodes carry label, workspace, taint,
confidence (0..1), canonical-CBOR provenance/data payloads, created_at and optional expires_at.
Edges connect existing node IDs and carry weight, taint, timestamps and canonical-CBOR data.

Operations include `add_node`, `add_edge`, `get_node`, `query` (text/workspace/kind/taint),
`neighbors`, `forget` (emits a forget event and removes the projection), `prune_expired` (TTL),
`rebuild_projection` (replay events), `record_audit`, `audit_log`, `stats` and `verify_chain`.

## TTL and privacy

- Nodes/edges may carry `expires_at`; queries hide expired rows and `prune_expired` emits a prune
  event.
- Secret taint marks data that must not leave the device by default.
- Default `.cardinal-thread` export removes secret-tainted nodes, edges and events and re-chains
  kept events with new sequence numbers and hashes so the exported log verifies offline. The
  original local log is untouched. `include_secret=True` is only for a local encrypted backup.

## Content-addressed blobs

Blobs are stored under `<graph-root>/blobs/<first-two-hex>/<sha256>` with metadata in the `blobs`
table (digest, size, mime, created_at). The graph validates digest/size on import and export.

## `.cardinal-thread` bundle

A self-contained canonical-CBOR map (keys 1-10):

1. format `"cardinal-thread/1"`
2. created_at ms
3. head hash (bytes)
4. event count
5. events: array of `[seq, prev_hash, hash, envelope_cbor_bytes]`
6. node projections
7. edge projections
8. blobs: array of maps `{1: digest, 2: size, 3: mime, 4: created_at, 5: content_or_null}`
   (a missing key 8 is accepted as an empty list)
9. `secret_included` boolean
10. `omitted_secret_events` count

`export_thread(path=None, include_blobs=True, include_secret=False)` writes atomically. It first
verifies the local chain, then validates the produced bundle through the native Rust verifier when
running under Android (`cardinal_native.verify_thread`), failing closed on rejection.
`validate_thread(raw)` performs offline structural/hash/canonical-CBOR validation and calls the
native verifier first when on Android. `import_thread(raw)` validates and imports into an empty
graph, replaying mutations and restoring blob content.

## Native verification parity

Rust `cardinal-core-rust/src/graph.rs` verifies the same `.cardinal-thread` structure and hash
chain. Python and Rust both accept a missing/null blob table as empty and require canonical CBOR
for bundle events. Golden vectors and export/import tests keep the implementations aligned.
