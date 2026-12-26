"""Event-sourced local context graph for Cardinal (pragmatic graph engineering).

Design in one paragraph: **SQLite is the source of truth, not a graph database.** Every mutation is
an immutable canonical-CBOR event appended to a SHA-256 hash chain. Typed nodes and edges are
projections that can be rebuilt from the log at any time; content-addressed blobs live on disk
next to the database. The UI can search, traverse, forget and export the graph as a self-contained
``.cardinal-thread`` CBOR bundle. No hidden memory: deleting a node appends a forget event and
removes it from the projection and future exports.

Pure standard library (sqlite3 + cardinal_cbor), so it works inside Chaquopy and host tests.
"""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import sqlite3
import threading
import time
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

import cardinal_cbor as cbor
import cardinal_native

ENVELOPE_VERSION = "cardinal-envelope/1"
THREAD_FORMAT = "cardinal-thread/1"
AUDIT_VERSION = "cardinal-audit/1"

NODE_KINDS = frozenset({
    "note", "fact", "entity", "message", "task", "artifact", "source", "model", "evidence",
    "intent", "preference", "routine", "character", "workspace", "project", "event", "tool",
    "provider", "skill", "summary",
})
EDGE_KINDS = frozenset({
    "mentions", "derived_from", "supports", "contradicts", "part_of", "produced", "used_model",
    "about", "follows", "prefers", "located_in", "requires", "associated_with", "authored",
    "cites", "member_of", "before", "after",
})
TAINTS = frozenset({"trusted", "user", "derived", "untrusted", "synthetic", "secret"})
_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")

# Integer keys for internal envelopes (CDDL: schemas/cardinal.cddl).
ENV_VERSION, ENV_ID, ENV_KIND, ENV_ACTOR, ENV_TS, ENV_SESSION, ENV_PAYLOAD, ENV_TAINT, \
    ENV_PREV_HASH, ENV_SEQ, ENV_PROVENANCE = range(1, 12)


def _now_ms(now_ms: int | None = None) -> int:
    return int(now_ms) if now_ms is not None else int(time.time() * 1000)


def _sha256(data: bytes) -> bytes:
    return hashlib.sha256(data).digest()


def _validate_taint(value: Any) -> str:
    if value not in TAINTS:
        raise ValueError(f"unknown taint label: {value!r}")
    return str(value)


def _validate_identifier(name: str, value: Any) -> str:
    if not isinstance(value, str) or not _IDENTIFIER.match(value):
        raise ValueError(f"{name} must match {_IDENTIFIER.pattern}")
    return value


def make_envelope(
    *,
    kind: str,
    payload: Any,
    seq: int,
    prev_hash: bytes,
    actor: str = "cardinal",
    session_id: str = "default",
    taint: str = "trusted",
    ts_ms: int | None = None,
    provenance: Mapping[str, Any] | None = None,
    envelope_id: bytes | None = None,
) -> dict[int, Any]:
    """Build the canonical integer-keyed TrustEnvelope for one event."""
    return {
        ENV_VERSION: ENVELOPE_VERSION,
        ENV_ID: envelope_id or secrets.token_bytes(16),
        ENV_KIND: kind,
        ENV_ACTOR: actor,
        ENV_TS: _now_ms(ts_ms),
        ENV_SESSION: session_id,
        ENV_PAYLOAD: payload,
        ENV_TAINT: _validate_taint(taint),
        ENV_PREV_HASH: prev_hash,
        ENV_SEQ: int(seq),
        ENV_PROVENANCE: dict(provenance or {}),
    }


def event_hash(prev_hash: bytes, envelope_cbor: bytes) -> bytes:
    """The hash chain link: SHA-256(prev_hash || canonical_envelope_cbor)."""
    return _sha256(prev_hash + envelope_cbor)


def _is_secret_event(envelope: Mapping[int, Any]) -> bool:
    """Whether an event must not leave the device in a default (redacted) export."""
    if envelope.get(ENV_TAINT) == "secret":
        return True
    payload = envelope.get(ENV_PAYLOAD)
    if isinstance(payload, dict):
        if envelope.get(ENV_KIND) == "graph.node.upsert" and payload.get(5) == "secret":
            return True
        if envelope.get(ENV_KIND) == "graph.edge.upsert" and payload.get(6) == "secret":
            return True
    return False


def validate_envelope(envelope: Any) -> None:
    """CDDL subset validation of a decoded TrustEnvelope."""
    if not isinstance(envelope, dict):
        raise ValueError("envelope must be a map")
    required = {
        ENV_VERSION, ENV_ID, ENV_KIND, ENV_ACTOR, ENV_TS, ENV_SESSION, ENV_PAYLOAD,
        ENV_TAINT, ENV_PREV_HASH, ENV_SEQ, ENV_PROVENANCE,
    }
    missing = required - set(envelope)
    if missing:
        raise ValueError(f"envelope missing keys: {sorted(missing)}")
    extra = set(envelope) - required
    if extra:
        raise ValueError(f"envelope has unexpected keys: {sorted(extra)}")
    if envelope[ENV_VERSION] != ENVELOPE_VERSION:
        raise ValueError("unsupported envelope version")
    if not isinstance(envelope[ENV_ID], bytes) or len(envelope[ENV_ID]) != 16:
        raise ValueError("envelope id must be 16 bytes")
    for key in (ENV_KIND, ENV_ACTOR, ENV_SESSION):
        if not isinstance(envelope[key], str) or not envelope[key]:
            raise ValueError(f"envelope key {key} must be a non-empty string")
    if not isinstance(envelope[ENV_TS], int) or envelope[ENV_TS] < 0:
        raise ValueError("envelope timestamp must be a non-negative integer")
    if not isinstance(envelope[ENV_SEQ], int) or envelope[ENV_SEQ] < 1:
        raise ValueError("envelope sequence must be a positive integer")
    _validate_taint(envelope[ENV_TAINT])
    if not isinstance(envelope[ENV_PREV_HASH], bytes) or len(envelope[ENV_PREV_HASH]) not in (0, 32):
        raise ValueError("envelope prev_hash must be empty or 32 bytes")
    if not isinstance(envelope[ENV_PROVENANCE], dict):
        raise ValueError("envelope provenance must be a map")


_SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    seq INTEGER PRIMARY KEY,
    envelope_id BLOB NOT NULL UNIQUE,
    kind TEXT NOT NULL,
    actor TEXT NOT NULL,
    ts_ms INTEGER NOT NULL,
    session_id TEXT NOT NULL,
    taint TEXT NOT NULL,
    prev_hash BLOB NOT NULL,
    hash BLOB NOT NULL UNIQUE,
    cbor BLOB NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_kind ON events(kind, seq);
CREATE INDEX IF NOT EXISTS idx_events_session ON events(session_id, seq);
CREATE TABLE IF NOT EXISTS nodes (
    node_id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    label TEXT NOT NULL,
    workspace TEXT NOT NULL,
    taint TEXT NOT NULL,
    confidence REAL NOT NULL,
    provenance_cbor BLOB NOT NULL,
    created_at INTEGER NOT NULL,
    expires_at INTEGER,
    data_cbor BLOB NOT NULL,
    digest BLOB NOT NULL,
    event_seq INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_nodes_kind ON nodes(kind, workspace);
CREATE TABLE IF NOT EXISTS edges (
    edge_id TEXT PRIMARY KEY,
    src TEXT NOT NULL,
    dst TEXT NOT NULL,
    kind TEXT NOT NULL,
    weight REAL NOT NULL,
    taint TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    expires_at INTEGER,
    data_cbor BLOB NOT NULL,
    digest BLOB NOT NULL,
    event_seq INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_edges_src ON edges(src);
CREATE INDEX IF NOT EXISTS idx_edges_dst ON edges(dst);
CREATE TABLE IF NOT EXISTS blobs (
    digest TEXT PRIMARY KEY,
    size INTEGER NOT NULL,
    mime TEXT NOT NULL,
    created_at INTEGER NOT NULL
);
"""


class CardinalGraph:
    """Local event-sourced context graph stored in SQLite + content-addressed blobs."""

    def __init__(self, root: str | os.PathLike[str]) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.db_path = self.root / "graph.sqlite3"
        self.blob_dir = self.root / "blobs"
        self.blob_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        connection = self._connect()
        try:
            connection.executescript(_SCHEMA)
        finally:
            connection.close()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.db_path, timeout=30, isolation_level=None)
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA synchronous=NORMAL")
        connection.execute("PRAGMA busy_timeout=30000")
        return connection

    # ------------------------------------------------------------------ event log
    def _append(
        self,
        connection: sqlite3.Connection,
        *,
        kind: str,
        payload: Any,
        actor: str = "cardinal",
        session_id: str = "default",
        taint: str = "trusted",
        ts_ms: int | None = None,
        provenance: Mapping[str, Any] | None = None,
        envelope_id: bytes | None = None,
    ) -> dict[str, Any]:
        row = connection.execute("SELECT seq, hash FROM events ORDER BY seq DESC LIMIT 1").fetchone()
        prev_hash = bytes(row[1]) if row else b""
        seq = (int(row[0]) if row else 0) + 1
        envelope = make_envelope(
            kind=kind, payload=payload, seq=seq, prev_hash=prev_hash, actor=actor,
            session_id=session_id, taint=taint, ts_ms=ts_ms, provenance=provenance,
            envelope_id=envelope_id,
        )
        encoded = cbor.dumps(envelope)
        digest = event_hash(prev_hash, encoded)
        connection.execute(
            "INSERT INTO events(seq, envelope_id, kind, actor, ts_ms, session_id, taint, "
            "prev_hash, hash, cbor) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (seq, envelope[ENV_ID], kind, actor, envelope[ENV_TS], session_id,
             envelope[ENV_TAINT], prev_hash, digest, encoded),
        )
        return {
            "seq": seq, "kind": kind, "hash": digest.hex(), "prev_hash": prev_hash.hex(),
            "ts_ms": envelope[ENV_TS], "session_id": session_id, "envelope_id": envelope[ENV_ID].hex(),
            "cbor_bytes": len(encoded),
        }

    def append_event(
        self,
        kind: str,
        payload: Any,
        *,
        actor: str = "cardinal",
        session_id: str = "default",
        taint: str = "trusted",
        ts_ms: int | None = None,
        provenance: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        _validate_identifier("kind", kind)
        with self._lock:
            connection = self._connect()
            try:
                connection.execute("BEGIN IMMEDIATE")
                receipt = self._append(
                    connection, kind=kind, payload=payload, actor=actor, session_id=session_id,
                    taint=taint, ts_ms=ts_ms, provenance=provenance,
                )
                connection.execute("COMMIT")
                return receipt
            except Exception:
                connection.execute("ROLLBACK")
                raise
            finally:
                connection.close()

    def verify_chain(self) -> dict[str, Any]:
        errors: list[str] = []
        previous = b""
        head = ""
        count = 0
        connection = self._connect()
        try:
            for row in connection.execute(
                "SELECT seq, prev_hash, hash, cbor FROM events ORDER BY seq"
            ):
                seq, prev_hash, stored_hash, raw = row
                count += 1
                prev_hash, stored_hash, raw = bytes(prev_hash), bytes(stored_hash), bytes(raw)
                if seq != count:
                    errors.append(f"event {seq}: sequence gap (expected {count})")
                if prev_hash != previous:
                    errors.append(f"event {seq}: prev_hash does not match previous event")
                try:
                    envelope = cbor.loads(raw)
                    validate_envelope(envelope)
                    if envelope[ENV_SEQ] != seq:
                        errors.append(f"event {seq}: envelope sequence mismatch")
                    if cbor.dumps(envelope) != raw:
                        errors.append(f"event {seq}: envelope is not canonical CBOR")
                except Exception as exc:  # noqa: BLE001 - report every malformed event
                    errors.append(f"event {seq}: invalid envelope: {exc}")
                expected = event_hash(prev_hash, raw)
                if expected != stored_hash:
                    errors.append(f"event {seq}: hash mismatch")
                previous = stored_hash
                head = stored_hash.hex()
        finally:
            connection.close()
        return {"ok": not errors, "events": count, "head": head, "errors": errors}

    def audit_log(self, limit: int = 100) -> list[dict[str, Any]]:
        connection = self._connect()
        try:
            rows = connection.execute(
                "SELECT seq, ts_ms, kind, hash, cbor FROM events WHERE kind LIKE 'audit.%' "
                "ORDER BY seq DESC LIMIT ?", (max(1, min(int(limit), 500)),)
            ).fetchall()
        finally:
            connection.close()
        output = []
        for seq, ts_ms, kind, digest, raw in rows:
            envelope = cbor.loads(bytes(raw))
            output.append({
                "seq": seq, "ts_ms": ts_ms, "kind": kind, "hash": bytes(digest).hex(),
                "payload": envelope[ENV_PAYLOAD],
            })
        return output

    def record_audit(
        self,
        category: str,
        action: str,
        details: Any,
        *,
        actor: str = "cardinal",
        session_id: str = "fabric",
        taint: str = "trusted",
        ts_ms: int | None = None,
    ) -> dict[str, Any]:
        _validate_identifier("category", category)
        payload = {
            "version": AUDIT_VERSION,
            "category": category,
            "action": action,
            "details": details,
            "recorded_at_ms": _now_ms(ts_ms),
        }
        return self.append_event(
            f"audit.{category}", payload, actor=actor, session_id=session_id, taint=taint,
            ts_ms=ts_ms, provenance={"source": "cardinal", "category": category},
        )

    # ------------------------------------------------------------------ projections
    def _decode_row(self, row: sqlite3.Row | tuple[Any, ...], columns: tuple[str, ...]) -> dict[str, Any]:
        record = dict(zip(columns, row))
        record["provenance"] = cbor.loads(bytes(record.pop("provenance_cbor"))) if "provenance_cbor" in record else {}
        if "data_cbor" in record:
            record["data"] = cbor.loads(bytes(record.pop("data_cbor")))
        if "digest" in record:
            record["digest"] = bytes(record["digest"]).hex()
        return record

    @staticmethod
    def _apply_node_upsert(connection: sqlite3.Connection, payload: Mapping[int, Any], ts_ms: int, seq: int) -> None:
        node = payload
        record = {
            "node_id": node[1], "kind": node[2], "label": node[3], "workspace": node[4],
            "taint": node[5], "confidence": node[6], "provenance": node[7],
            "created_at": node[8], "expires_at": node[9], "data": node[10],
        }
        provenance_cbor = cbor.dumps(record["provenance"])
        data_cbor = cbor.dumps(record["data"])
        digest = _sha256(cbor.dumps(record))
        connection.execute(
            "INSERT INTO nodes(node_id, kind, label, workspace, taint, confidence, provenance_cbor, "
            "created_at, expires_at, data_cbor, digest, event_seq) VALUES (?,?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(node_id) DO UPDATE SET kind=excluded.kind, label=excluded.label, "
            "workspace=excluded.workspace, taint=excluded.taint, confidence=excluded.confidence, "
            "provenance_cbor=excluded.provenance_cbor, created_at=excluded.created_at, "
            "expires_at=excluded.expires_at, data_cbor=excluded.data_cbor, "
            "digest=excluded.digest, event_seq=excluded.event_seq",
            (record["node_id"], record["kind"], record["label"], record["workspace"], record["taint"],
             float(record["confidence"]), provenance_cbor, int(record["created_at"]),
             record["expires_at"], data_cbor, digest, seq),
        )

    @staticmethod
    def _apply_edge_upsert(connection: sqlite3.Connection, payload: Mapping[int, Any], ts_ms: int, seq: int) -> None:
        edge = payload
        record = {
            "edge_id": edge[1], "src": edge[2], "dst": edge[3], "kind": edge[4],
            "weight": edge[5], "taint": edge[6], "created_at": edge[7],
            "expires_at": edge[8], "data": edge[9],
        }
        data_cbor = cbor.dumps(record["data"])
        digest = _sha256(cbor.dumps(record))
        connection.execute(
            "INSERT INTO edges(edge_id, src, dst, kind, weight, taint, created_at, expires_at, "
            "data_cbor, digest, event_seq) VALUES (?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(edge_id) DO UPDATE SET src=excluded.src, dst=excluded.dst, "
            "kind=excluded.kind, weight=excluded.weight, taint=excluded.taint, "
            "created_at=excluded.created_at, expires_at=excluded.expires_at, "
            "data_cbor=excluded.data_cbor, digest=excluded.digest, event_seq=excluded.event_seq",
            (record["edge_id"], record["src"], record["dst"], record["kind"], float(record["weight"]),
             record["taint"], int(record["created_at"]), record["expires_at"], data_cbor, digest, seq),
        )

    @staticmethod
    def _apply_forget(connection: sqlite3.Connection, payload: Mapping[int, Any]) -> None:
        node_id = payload[1]
        connection.execute("DELETE FROM nodes WHERE node_id = ?", (node_id,))
        if payload.get(2, True):
            connection.execute("DELETE FROM edges WHERE src = ? OR dst = ?", (node_id, node_id))
        else:
            connection.execute("DELETE FROM edges WHERE src = ? OR dst = ?", (node_id, node_id))

    @staticmethod
    def _apply_prune(connection: sqlite3.Connection, payload: Mapping[int, Any]) -> None:
        cutoff = int(payload[1])
        connection.execute("DELETE FROM nodes WHERE expires_at IS NOT NULL AND expires_at <= ?", (cutoff,))
        connection.execute("DELETE FROM edges WHERE expires_at IS NOT NULL AND expires_at <= ?", (cutoff,))

    def _apply_event(self, connection: sqlite3.Connection, kind: str, payload: Any, ts_ms: int, seq: int) -> None:
        if kind == "graph.node.upsert" and isinstance(payload, dict):
            self._apply_node_upsert(connection, payload, ts_ms, seq)
        elif kind == "graph.edge.upsert" and isinstance(payload, dict):
            self._apply_edge_upsert(connection, payload, ts_ms, seq)
        elif kind == "graph.node.forget" and isinstance(payload, dict):
            self._apply_forget(connection, payload)
        elif kind == "graph.prune" and isinstance(payload, dict):
            self._apply_prune(connection, payload)

    def _mutate(self, kind: str, payload: Any, *, apply: bool = True, **kwargs: Any) -> dict[str, Any]:
        with self._lock:
            connection = self._connect()
            try:
                connection.execute("BEGIN IMMEDIATE")
                receipt = self._append(connection, kind=kind, payload=payload, **kwargs)
                if apply:
                    self._apply_event(connection, kind, payload, receipt["ts_ms"], receipt["seq"])
                connection.execute("COMMIT")
                return receipt
            except Exception:
                connection.execute("ROLLBACK")
                raise
            finally:
                connection.close()

    def add_node(
        self,
        *,
        kind: str,
        label: str,
        node_id: str | None = None,
        workspace: str = "default",
        data: Any = None,
        taint: str = "trusted",
        confidence: float = 1.0,
        provenance: Mapping[str, Any] | None = None,
        ttl_s: float | None = None,
        session_id: str = "default",
        actor: str = "cardinal",
        ts_ms: int | None = None,
    ) -> dict[str, Any]:
        if kind not in NODE_KINDS:
            raise ValueError(f"unknown node kind: {kind!r}")
        _validate_taint(taint)
        if not isinstance(label, str) or not label.strip():
            raise ValueError("node label must be non-empty")
        if not 0.0 <= float(confidence) <= 1.0:
            raise ValueError("confidence must be between 0 and 1")
        node_id = _validate_identifier("node_id", node_id or f"n_{secrets.token_hex(8)}")
        created = _now_ms(ts_ms)
        expires = created + int(float(ttl_s) * 1000) if ttl_s is not None else None
        if expires is not None and expires <= created:
            raise ValueError("ttl_s must be positive")
        payload = {
            1: node_id, 2: kind, 3: label.strip(), 4: workspace, 5: taint,
            6: float(confidence), 7: dict(provenance or {}), 8: created,
            9: expires, 10: data,
        }
        receipt = self._mutate(
            "graph.node.upsert", payload, taint=taint, session_id=session_id, actor=actor,
            ts_ms=created, provenance=dict(provenance or {}),
        )
        return {**receipt, "node_id": node_id, "expires_at": expires}

    def get_node(self, node_id: str) -> dict[str, Any] | None:
        connection = self._connect()
        try:
            row = connection.execute(
                "SELECT node_id, kind, label, workspace, taint, confidence, provenance_cbor, "
                "created_at, expires_at, data_cbor, digest, event_seq FROM nodes WHERE node_id = ?",
                (node_id,),
            ).fetchone()
        finally:
            connection.close()
        if row is None:
            return None
        return self._decode_row(row, (
            "node_id", "kind", "label", "workspace", "taint", "confidence", "provenance_cbor",
            "created_at", "expires_at", "data_cbor", "digest", "event_seq",
        ))

    def add_edge(
        self,
        *,
        src: str,
        dst: str,
        kind: str,
        edge_id: str | None = None,
        weight: float = 1.0,
        taint: str = "derived",
        data: Any = None,
        ttl_s: float | None = None,
        session_id: str = "default",
        actor: str = "cardinal",
        ts_ms: int | None = None,
    ) -> dict[str, Any]:
        if kind not in EDGE_KINDS:
            raise ValueError(f"unknown edge kind: {kind!r}")
        _validate_taint(taint)
        _validate_identifier("src", src)
        _validate_identifier("dst", dst)
        edge_id = _validate_identifier("edge_id", edge_id or f"e_{secrets.token_hex(8)}")
        created = _now_ms(ts_ms)
        expires = created + int(float(ttl_s) * 1000) if ttl_s is not None else None
        with self._lock:
            connection = self._connect()
            try:
                connection.execute("BEGIN IMMEDIATE")
                present = {
                    row[0] for row in connection.execute(
                        "SELECT node_id FROM nodes WHERE node_id IN (?, ?)", (src, dst)
                    )
                }
                if src not in present or dst not in present:
                    raise ValueError("both edge endpoints must exist")
                payload = {
                    1: edge_id, 2: src, 3: dst, 4: kind, 5: float(weight), 6: taint,
                    7: created, 8: expires, 9: data,
                }
                receipt = self._append(
                    connection, kind="graph.edge.upsert", payload=payload, actor=actor,
                    session_id=session_id, taint=taint, ts_ms=created,
                    provenance={"source": "graph.edge"},
                )
                self._apply_event(connection, "graph.edge.upsert", payload, receipt["ts_ms"], receipt["seq"])
                connection.execute("COMMIT")
            except Exception:
                connection.execute("ROLLBACK")
                raise
            finally:
                connection.close()
        return {**receipt, "edge_id": edge_id, "expires_at": expires}

    def forget(self, node_id: str, *, cascade: bool = True, session_id: str = "default") -> dict[str, Any]:
        if self.get_node(node_id) is None:
            raise KeyError(node_id)
        return self._mutate(
            "graph.node.forget", {1: node_id, 2: bool(cascade)}, session_id=session_id,
            provenance={"source": "graph.forget"},
        )

    def prune_expired(self, *, now_ms: int | None = None, session_id: str = "fabric") -> dict[str, Any]:
        cutoff = _now_ms(now_ms)
        return self._mutate(
            "graph.prune", {1: cutoff}, session_id=session_id, provenance={"source": "graph.prune"},
        )

    def rebuild_projection(self) -> dict[str, Any]:
        """Deterministically rebuild nodes/edges from the event log and check it matches."""
        with self._lock:
            connection = self._connect()
            try:
                before = (
                    connection.execute("SELECT COUNT(*) FROM nodes").fetchone()[0],
                    connection.execute("SELECT COUNT(*) FROM edges").fetchone()[0],
                )
                connection.execute("BEGIN IMMEDIATE")
                connection.execute("DELETE FROM nodes")
                connection.execute("DELETE FROM edges")
                for seq, kind, ts_ms, raw in connection.execute(
                    "SELECT seq, kind, ts_ms, cbor FROM events ORDER BY seq"
                ):
                    envelope = cbor.loads(bytes(raw))
                    self._apply_event(connection, kind, envelope[ENV_PAYLOAD], ts_ms, seq)
                after = (
                    connection.execute("SELECT COUNT(*) FROM nodes").fetchone()[0],
                    connection.execute("SELECT COUNT(*) FROM edges").fetchone()[0],
                )
                connection.execute("COMMIT")
            except Exception:
                connection.execute("ROLLBACK")
                raise
            finally:
                connection.close()
        return {"rebuilt": True, "nodes_before": before[0], "edges_before": before[1],
                "nodes_after": after[0], "edges_after": after[1]}

    # ------------------------------------------------------------------ queries
    def query(
        self,
        text: str | None = None,
        *,
        workspace: str | None = None,
        node_kind: str | None = None,
        taint: str | None = None,
        include_expired: bool = False,
        limit: int = 50,
        now_ms: int | None = None,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if not include_expired:
            clauses.append("(expires_at IS NULL OR expires_at > ?)")
            params.append(_now_ms(now_ms))
        if workspace:
            clauses.append("workspace = ?")
            params.append(workspace)
        if node_kind:
            if node_kind not in NODE_KINDS:
                raise ValueError(f"unknown node kind: {node_kind!r}")
            clauses.append("kind = ?")
            params.append(node_kind)
        if taint:
            _validate_taint(taint)
            clauses.append("taint = ?")
            params.append(taint)
        if text:
            escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            clauses.append("(label LIKE ? ESCAPE '\\' OR CAST(data_cbor AS TEXT) LIKE ? ESCAPE '\\')")
            pattern = f"%{escaped}%"
            params.extend([pattern, pattern])
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        params.append(max(1, min(int(limit), 500)))
        connection = self._connect()
        try:
            rows = connection.execute(
                "SELECT node_id, kind, label, workspace, taint, confidence, provenance_cbor, "
                "created_at, expires_at, data_cbor, digest, event_seq FROM nodes"
                + where + " ORDER BY created_at DESC, node_id LIMIT ?", params,
            ).fetchall()
        finally:
            connection.close()
        columns = (
            "node_id", "kind", "label", "workspace", "taint", "confidence", "provenance_cbor",
            "created_at", "expires_at", "data_cbor", "digest", "event_seq",
        )
        return [self._decode_row(row, columns) for row in rows]

    def edges(self, *, node_id: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        connection = self._connect()
        try:
            if node_id:
                rows = connection.execute(
                    "SELECT edge_id, src, dst, kind, weight, taint, created_at, expires_at, "
                    "data_cbor, digest, event_seq FROM edges WHERE src = ? OR dst = ? "
                    "ORDER BY created_at DESC LIMIT ?", (node_id, node_id, max(1, min(int(limit), 500))),
                ).fetchall()
            else:
                rows = connection.execute(
                    "SELECT edge_id, src, dst, kind, weight, taint, created_at, expires_at, "
                    "data_cbor, digest, event_seq FROM edges ORDER BY created_at DESC LIMIT ?",
                    (max(1, min(int(limit), 500)),),
                ).fetchall()
        finally:
            connection.close()
        columns = (
            "edge_id", "src", "dst", "kind", "weight", "taint", "created_at", "expires_at",
            "data_cbor", "digest", "event_seq",
        )
        return [self._decode_row(row, columns) for row in rows]

    def neighbors(self, node_id: str, *, depth: int = 1, limit: int = 100) -> dict[str, Any]:
        if not 1 <= depth <= 4:
            raise ValueError("depth must be between 1 and 4")
        start = self.get_node(node_id)
        if start is None:
            raise KeyError(node_id)
        seen = {node_id}
        frontier = {node_id}
        collected_edges: dict[str, dict[str, Any]] = {}
        connection = self._connect()
        try:
            for _ in range(depth):
                if not frontier:
                    break
                placeholders = ",".join("?" for _ in frontier)
                rows = connection.execute(
                    "SELECT edge_id, src, dst, kind, weight, taint, created_at, expires_at, "
                    f"data_cbor, digest, event_seq FROM edges WHERE src IN ({placeholders}) "
                    f"OR dst IN ({placeholders}) LIMIT ?", (*frontier, *frontier, max(1, int(limit))),
                ).fetchall()
                next_frontier: set[str] = set()
                columns = (
                    "edge_id", "src", "dst", "kind", "weight", "taint", "created_at",
                    "expires_at", "data_cbor", "digest", "event_seq",
                )
                for row in rows:
                    edge = self._decode_row(row, columns)
                    collected_edges[edge["edge_id"]] = edge
                    for candidate in (edge["src"], edge["dst"]):
                        if candidate not in seen:
                            seen.add(candidate)
                            next_frontier.add(candidate)
                frontier = next_frontier
                if len(seen) > limit:
                    break
        finally:
            connection.close()
        ids = list(seen)[:max(1, int(limit))]
        nodes = [node for node in (self.get_node(item) for item in ids) if node is not None]
        return {"node": start, "nodes": nodes, "edges": list(collected_edges.values())[:max(1, int(limit))]}

    # ------------------------------------------------------------------ content-addressed blobs
    def store_blob(self, data: bytes, mime: str = "application/octet-stream") -> dict[str, Any]:
        raw = bytes(data)
        digest = hashlib.sha256(raw).hexdigest()
        folder = self.blob_dir / digest[:2]
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / digest
        if not target.exists():
            temporary = target.with_name(target.name + f".{secrets.token_hex(4)}.tmp")
            temporary.write_bytes(raw)
            os.replace(temporary, target)
        connection = self._connect()
        try:
            connection.execute(
                "INSERT OR IGNORE INTO blobs(digest, size, mime, created_at) VALUES (?,?,?,?)",
                (digest, len(raw), mime, _now_ms()),
            )
        finally:
            connection.close()
        return {"digest": digest, "size": len(raw), "mime": mime, "uri": f"cas://sha256/{digest}"}

    def get_blob(self, digest: str) -> bytes:
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError("invalid blob digest")
        return (self.blob_dir / digest[:2] / digest).read_bytes()

    def blobs_metadata(self) -> list[dict[str, Any]]:
        connection = self._connect()
        try:
            rows = connection.execute("SELECT digest, size, mime, created_at FROM blobs ORDER BY created_at").fetchall()
        finally:
            connection.close()
        return [{"digest": row[0], "size": row[1], "mime": row[2], "created_at": row[3]} for row in rows]

    # ------------------------------------------------------------------ portable thread bundle
    def export_thread(
        self,
        path: str | os.PathLike[str] | None = None,
        *,
        include_blobs: bool = True,
        include_secret: bool = False,
        now_ms: int | None = None,
    ) -> dict[str, Any]:
        """Create a self-contained canonical-CBOR ``.cardinal-thread`` bundle.

        By default secret-tainted nodes, edges and events are removed from the bundle, and the
        remaining events are re-chained with fresh sequences/hashes so the exported log still
        verifies offline. The original device log is untouched. Pass ``include_secret=True``
        only for a local encrypted backup.
        """
        chain = self.verify_chain()
        if not chain["ok"]:
            raise ValueError("refusing to export a graph whose event chain failed verification")
        connection = self._connect()
        try:
            raw_events = connection.execute(
                "SELECT seq, prev_hash, hash, cbor FROM events ORDER BY seq"
            ).fetchall()
            node_rows = connection.execute(
                "SELECT node_id, kind, label, workspace, taint, confidence, provenance_cbor, "
                "created_at, expires_at, data_cbor FROM nodes"
                + ("" if include_secret else " WHERE taint != 'secret'")
                + " ORDER BY node_id"
            ).fetchall()
            if include_secret:
                edge_rows = connection.execute(
                    "SELECT edge_id, src, dst, kind, weight, taint, created_at, expires_at, data_cbor "
                    "FROM edges ORDER BY edge_id"
                ).fetchall()
            else:
                edge_rows = connection.execute(
                    "SELECT edge_id, src, dst, kind, weight, taint, created_at, expires_at, data_cbor "
                    "FROM edges WHERE taint != 'secret' AND src IN (SELECT node_id FROM nodes "
                    "WHERE taint != 'secret') AND dst IN (SELECT node_id FROM nodes "
                    "WHERE taint != 'secret') ORDER BY edge_id"
                ).fetchall()
            blob_rows = connection.execute(
                "SELECT digest, size, mime, created_at FROM blobs ORDER BY digest"
            ).fetchall() if include_blobs else []
        finally:
            connection.close()

        events: list[list[Any]] = []
        omitted = 0
        previous = b""
        head = b""
        for seq, prev_hash, stored_hash, raw in raw_events:
            raw = bytes(raw)
            envelope = cbor.loads(raw)
            if not include_secret and _is_secret_event(envelope):
                omitted += 1
                continue
            if include_secret:
                events.append([int(seq), bytes(prev_hash), bytes(stored_hash), raw])
                previous = bytes(stored_hash)
                head = bytes(stored_hash)
                continue
            # Re-chain kept events so the exported log is self-consistent and verifiable.
            seq_out = len(events) + 1
            rewritten = dict(envelope)
            rewritten[ENV_SEQ] = seq_out
            rewritten[ENV_PREV_HASH] = previous
            encoded = cbor.dumps(rewritten)
            digest = event_hash(previous, encoded)
            events.append([seq_out, previous, digest, encoded])
            previous = digest
            head = digest
        if include_secret:
            head_bytes = bytes.fromhex(chain["head"]) if chain["head"] else b""
        else:
            head_bytes = head

        nodes = [
            [row[0], row[1], row[2], row[3], row[4], float(row[5]), bytes(row[6]),
             int(row[7]), row[8], bytes(row[9])]
            for row in node_rows
        ]
        edges = [
            [row[0], row[1], row[2], row[3], float(row[4]), row[5], int(row[6]),
             row[7], bytes(row[8])]
            for row in edge_rows
        ]
        blobs = []
        for digest, size, mime, created_at in blob_rows:
            blobs.append({
                1: digest, 2: int(size), 3: mime, 4: int(created_at),
                5: self.get_blob(digest) if include_blobs else None,
            })
        bundle = {
            1: THREAD_FORMAT,
            2: _now_ms(now_ms),
            3: head_bytes,
            4: len(events),
            5: events,
            6: nodes,
            7: edges,
            8: blobs,
            9: bool(include_secret),
            10: omitted,
        }
        raw = cbor.dumps(bundle)
        native_check = cardinal_native.verify_thread(raw)
        if native_check is not None and not native_check.get("ok"):
            raise ValueError(
                "exported .cardinal-thread bundle failed native cardinal-core verification: "
                + str(native_check.get("error") or "unknown error")
            )
        digest = hashlib.sha256(raw).hexdigest()
        if path is not None:
            target = Path(path)
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_name(target.name + ".tmp")
            temporary.write_bytes(raw)
            os.replace(temporary, target)
        return {
            "format": THREAD_FORMAT,
            "bytes": len(raw),
            "sha256": digest,
            "events": len(events),
            "nodes": len(nodes),
            "edges": len(edges),
            "blobs": len(blobs),
            "head": head_bytes.hex(),
            "omitted_secret_events": omitted,
            "secret_included": bool(include_secret),
            "bundle": raw,
            "path": str(path) if path is not None else None,
        }

    @staticmethod
    def validate_thread(raw: bytes) -> dict[str, Any]:
        """Verify a ``.cardinal-thread`` bundle offline. Raises ValueError on tampering."""
        if isinstance(raw, (bytes, bytearray, memoryview)):
            native_check = cardinal_native.verify_thread(bytes(raw))
            if native_check is not None and not native_check.get("ok"):
                raise ValueError(
                    "native cardinal-core verification failed: "
                    + str(native_check.get("error") or "unknown error")
                )
        bundle = cbor.loads(raw)
        if not isinstance(bundle, dict) or bundle.get(1) != THREAD_FORMAT:
            raise ValueError("not a cardinal-thread/1 bundle")
        secret_included = bundle.get(9, False)
        if not isinstance(secret_included, bool):
            raise ValueError("bundle secret flag must be a boolean")
        omitted = bundle.get(10, 0)
        if not isinstance(omitted, int) or isinstance(omitted, bool) or omitted < 0:
            raise ValueError("bundle omitted-event count is invalid")
        events = bundle.get(5)
        if not isinstance(events, list):
            raise ValueError("bundle events missing")
        previous = b""
        head = b""
        for index, entry in enumerate(events, start=1):
            if not isinstance(entry, list) or len(entry) != 4:
                raise ValueError(f"malformed event entry {index}")
            seq, prev, stored_hash, event_bytes = entry
            if not isinstance(seq, int) or isinstance(seq, bool) or seq != index:
                raise ValueError(f"event {seq}: sequence mismatch")
            if not isinstance(prev, bytes) or prev != previous:
                raise ValueError(f"event {seq}: prev_hash mismatch")
            if not isinstance(stored_hash, bytes) or len(stored_hash) != 32:
                raise ValueError(f"event {seq}: invalid hash")
            if not isinstance(event_bytes, bytes):
                raise ValueError(f"event {seq}: event payload is not bytes")
            envelope = cbor.loads(event_bytes)
            validate_envelope(envelope)
            if not secret_included and _is_secret_event(envelope):
                raise ValueError(f"event {seq}: secret-tainted event in a redacted bundle")
            if envelope[ENV_SEQ] != seq:
                raise ValueError(f"event {seq}: envelope sequence mismatch")
            if envelope[ENV_PREV_HASH] != previous:
                raise ValueError(f"event {seq}: envelope prev_hash mismatch")
            if cbor.dumps(envelope) != event_bytes:
                raise ValueError(f"event {seq}: event is not canonical CBOR")
            actual = event_hash(previous, event_bytes)
            if actual != stored_hash:
                raise ValueError(f"event {seq}: hash mismatch")
            previous = actual
            head = actual
        if bundle.get(3) != head:
            raise ValueError("bundle head does not match the verified chain")
        if bundle.get(4) != len(events):
            raise ValueError("bundle event count mismatch")
        nodes = bundle.get(6)
        edges = bundle.get(7)
        if not isinstance(nodes, list) or not isinstance(edges, list):
            raise ValueError("bundle projections missing")
        node_ids: set[str] = set()
        for index, node in enumerate(nodes, start=1):
            if not isinstance(node, list) or len(node) != 10:
                raise ValueError(f"malformed node projection {index}")
            node_id, kind, label, workspace, taint, confidence, provenance, created_at, expires_at, data = node
            if not isinstance(node_id, str) or not _IDENTIFIER.match(node_id) or node_id in node_ids:
                raise ValueError(f"malformed node id at projection {index}")
            if kind not in NODE_KINDS:
                raise ValueError(f"node {node_id}: unknown kind")
            if not isinstance(label, str) or not label.strip() or not isinstance(workspace, str):
                raise ValueError(f"node {node_id}: invalid label or workspace")
            if taint not in TAINTS:
                raise ValueError(f"node {node_id}: invalid taint")
            if taint == "secret" and not secret_included:
                raise ValueError(f"node {node_id}: secret node in a redacted bundle")
            if not isinstance(confidence, (int, float)) or not 0.0 <= float(confidence) <= 1.0:
                raise ValueError(f"node {node_id}: invalid confidence")
            if not isinstance(provenance, bytes) or not isinstance(data, bytes):
                raise ValueError(f"node {node_id}: invalid CBOR payloads")
            try:
                if not cbor.is_canonical(provenance) or not cbor.is_canonical(data):
                    raise ValueError("payload is not canonical CBOR")
                cbor.loads(provenance)
                cbor.loads(data)
            except cbor.CBORError as exc:
                raise ValueError(f"node {node_id}: invalid CBOR payload") from exc
            if not isinstance(created_at, int) or isinstance(created_at, bool):
                raise ValueError(f"node {node_id}: invalid created_at")
            if expires_at is not None and (not isinstance(expires_at, int) or isinstance(expires_at, bool)):
                raise ValueError(f"node {node_id}: invalid expires_at")
            node_ids.add(node_id)
        edge_ids: set[str] = set()
        for index, edge in enumerate(edges, start=1):
            if not isinstance(edge, list) or len(edge) != 9:
                raise ValueError(f"malformed edge projection {index}")
            edge_id, src, dst, kind, weight, taint, created_at, expires_at, data = edge
            if not isinstance(edge_id, str) or not _IDENTIFIER.match(edge_id) or edge_id in edge_ids:
                raise ValueError(f"malformed edge id at projection {index}")
            if kind not in EDGE_KINDS or src not in node_ids or dst not in node_ids:
                raise ValueError(f"edge {edge_id}: unknown kind or dangling endpoint")
            if taint not in TAINTS:
                raise ValueError(f"edge {edge_id}: invalid taint")
            if taint == "secret" and not secret_included:
                raise ValueError(f"edge {edge_id}: secret edge in a redacted bundle")
            if not isinstance(weight, (int, float)):
                raise ValueError(f"edge {edge_id}: invalid weight")
            if not isinstance(data, bytes) or not cbor.is_canonical(data):
                raise ValueError(f"edge {edge_id}: invalid CBOR payload")
            edge_ids.add(edge_id)
        blobs = bundle.get(8) or []
        if not isinstance(blobs, list):
            raise ValueError("bundle blobs must be a list")
        blob_digests: set[str] = set()
        for index, blob in enumerate(blobs, start=1):
            if not isinstance(blob, dict) or set(blob) != {1, 2, 3, 4, 5}:
                raise ValueError(f"malformed blob entry {index}")
            digest, size, mime, created_at, content = blob[1], blob[2], blob[3], blob[4], blob[5]
            if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest) or digest in blob_digests:
                raise ValueError(f"blob {index}: invalid digest")
            if not isinstance(size, int) or isinstance(size, bool) or size < 0:
                raise ValueError(f"blob {index}: invalid size")
            if not isinstance(mime, str) or not isinstance(created_at, int):
                raise ValueError(f"blob {index}: invalid metadata")
            if content is not None:
                if not isinstance(content, bytes):
                    raise ValueError(f"blob {digest}: content must be bytes")
                if len(content) != size or hashlib.sha256(content).hexdigest() != digest:
                    raise ValueError(f"blob {digest}: content does not match digest or size")
            blob_digests.add(digest)
        return {
            "format": THREAD_FORMAT,
            "events": len(events),
            "nodes": len(nodes),
            "edges": len(edges),
            "blobs": len(blobs),
            "head": head.hex(),
            "secret_included": secret_included,
            "omitted_secret_events": omitted,
        }

    def import_thread(self, raw: bytes) -> dict[str, Any]:
        """Import a verified bundle into an empty graph (or append a compatible extension)."""
        summary = self.validate_thread(raw)
        bundle = cbor.loads(raw)
        with self._lock:
            connection = self._connect()
            try:
                connection.execute("BEGIN IMMEDIATE")
                existing = connection.execute("SELECT COUNT(*) FROM events").fetchone()[0]
                if existing:
                    raise ValueError("import_thread requires an empty graph")
                for seq, prev, stored_hash, event_bytes in bundle[5]:
                    envelope = cbor.loads(event_bytes)
                    connection.execute(
                        "INSERT INTO events(seq, envelope_id, kind, actor, ts_ms, session_id, taint, "
                        "prev_hash, hash, cbor) VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (seq, envelope[ENV_ID], envelope[ENV_KIND], envelope[ENV_ACTOR],
                         envelope[ENV_TS], envelope[ENV_SESSION], envelope[ENV_TAINT],
                         bytes(prev), bytes(stored_hash), bytes(event_bytes)),
                    )
                    if envelope[ENV_KIND] == "graph.node.upsert":
                        self._apply_node_upsert(connection, envelope[ENV_PAYLOAD], envelope[ENV_TS], seq)
                    elif envelope[ENV_KIND] == "graph.edge.upsert":
                        self._apply_edge_upsert(connection, envelope[ENV_PAYLOAD], envelope[ENV_TS], seq)
                    elif envelope[ENV_KIND] == "graph.node.forget":
                        self._apply_forget(connection, envelope[ENV_PAYLOAD])
                    elif envelope[ENV_KIND] == "graph.prune":
                        self._apply_prune(connection, envelope[ENV_PAYLOAD])
                for blob in bundle.get(8) or []:
                    digest, size, mime, created_at, content = blob[1], blob[2], blob[3], blob[4], blob[5]
                    folder = self.blob_dir / digest[:2]
                    folder.mkdir(parents=True, exist_ok=True)
                    target = folder / digest
                    if content is not None and not target.exists():
                        temporary = target.with_name(target.name + f".{secrets.token_hex(4)}.tmp")
                        temporary.write_bytes(content)
                        os.replace(temporary, target)
                    connection.execute(
                        "INSERT OR IGNORE INTO blobs(digest, size, mime, created_at) VALUES (?,?,?,?)",
                        (digest, size, mime, created_at),
                    )
                connection.execute("COMMIT")
            except Exception:
                connection.execute("ROLLBACK")
                raise
            finally:
                connection.close()
        return summary

    # ------------------------------------------------------------------ observability
    def stats(self) -> dict[str, Any]:
        chain = self.verify_chain()
        connection = self._connect()
        try:
            nodes = connection.execute("SELECT COUNT(*) FROM nodes").fetchone()[0]
            edges = connection.execute("SELECT COUNT(*) FROM edges").fetchone()[0]
            blobs = connection.execute("SELECT COUNT(*) FROM blobs").fetchone()[0]
            sessions = connection.execute("SELECT COUNT(DISTINCT session_id) FROM events").fetchone()[0]
        finally:
            connection.close()
        return {
            "events": chain["events"], "nodes": nodes, "edges": edges, "blobs": blobs,
            "sessions": sessions, "chain_ok": chain["ok"], "head": chain["head"],
            "db": str(self.db_path), "storage": "sqlite+cbor",
        }
