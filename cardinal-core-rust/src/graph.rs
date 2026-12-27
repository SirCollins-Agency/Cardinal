//! Typed graph payload validation and portable `.cardinal-thread` bundle verification.

use crate::cbor::{self, map_get, Error, Result, Value};
use std::collections::BTreeMap;
use crate::envelope::{verify_chain, ChainEvent, Envelope, Taint, THREAD_FORMAT};
use crate::sha256;

pub const NODE_KINDS: &[&str] = &[
    "note", "fact", "entity", "message", "task", "artifact", "source", "model", "evidence",
    "intent", "preference", "routine", "character", "workspace", "project", "event", "tool",
    "provider", "skill", "summary",
];

pub const EDGE_KINDS: &[&str] = &[
    "mentions", "derived_from", "supports", "contradicts", "part_of", "produced", "used_model",
    "about", "follows", "prefers", "located_in", "requires", "associated_with", "authored",
    "cites", "member_of", "before", "after",
];

/// Identifier rule shared with the Python graph: starts alphanumeric, then
/// alphanumerics or `_`, `.`, `:`, `-`, at most 128 characters.
pub fn valid_identifier(value: &str) -> bool {
    let bytes = value.as_bytes();
    if bytes.is_empty() || bytes.len() > 128 {
        return false;
    }
    if !bytes[0].is_ascii_alphanumeric() {
        return false;
    }
    bytes[1..]
        .iter()
        .all(|byte| byte.is_ascii_alphanumeric() || matches!(*byte, b'_' | b'.' | b':' | b'-'))
}

fn number(value: &Value) -> Option<f64> {
    match value {
        Value::Float(value) => Some(*value),
        Value::Unsigned(value) => Some(*value as f64),
        Value::Negative(value) => Some(-1.0 - (*value as f64)),
        _ => None,
    }
}

fn validate_cbor_bytes(value: &Value, field: &str) -> Result<Vec<u8>> {
    let raw = value
        .as_bytes()
        .ok_or_else(|| Error::new(format!("{field} must be CBOR bytes")))?;
    if !cbor::is_canonical(raw) {
        return Err(Error::new(format!("{field} is not canonical CBOR")));
    }
    Ok(raw.to_vec())
}

#[derive(Debug, Clone, PartialEq)]
pub struct NodePayload {
    pub node_id: String,
    pub kind: String,
    pub label: String,
    pub workspace: String,
    pub taint: Taint,
    pub confidence: f64,
    pub provenance: Value,
    pub created_at: u64,
    pub expires_at: Option<u64>,
    pub data: Value,
}

impl NodePayload {
    pub fn from_value(value: &Value) -> Result<Self> {
        let map = value
            .as_map()
            .ok_or_else(|| Error::new("node payload must be a map"))?;
        if map.len() != 10 {
            return Err(Error::new("node payload must contain exactly keys 1 through 10"));
        }
        for key in 1..=10u64 {
            if map_get(map, key).is_none() {
                return Err(Error::new(format!("node payload missing key {key}")));
            }
        }
        let node_id = map_get(map, 1)
            .and_then(Value::as_text)
            .ok_or_else(|| Error::new("node id must be text"))?
            .to_string();
        if !valid_identifier(&node_id) {
            return Err(Error::new("invalid node id"));
        }
        let kind = map_get(map, 2)
            .and_then(Value::as_text)
            .ok_or_else(|| Error::new("node kind must be text"))?
            .to_string();
        if !NODE_KINDS.contains(&kind.as_str()) {
            return Err(Error::new(format!("unknown node kind: {kind}")));
        }
        let label = map_get(map, 3)
            .and_then(Value::as_text)
            .ok_or_else(|| Error::new("node label must be text"))?
            .trim()
            .to_string();
        if label.is_empty() {
            return Err(Error::new("node label must be non-empty"));
        }
        let workspace = map_get(map, 4)
            .and_then(Value::as_text)
            .ok_or_else(|| Error::new("node workspace must be text"))?
            .to_string();
        let taint_text = map_get(map, 5)
            .and_then(Value::as_text)
            .ok_or_else(|| Error::new("node taint must be text"))?;
        let taint = Taint::parse(taint_text)?;
        let confidence = number(map_get(map, 6).unwrap())
            .ok_or_else(|| Error::new("node confidence must be a number"))?;
        if !(0.0..=1.0).contains(&confidence) {
            return Err(Error::new("node confidence must be between 0 and 1"));
        }
        let provenance = map_get(map, 7).unwrap().clone();
        if !matches!(provenance, Value::Map(_)) {
            return Err(Error::new("node provenance must be a map"));
        }
        let created_at = map_get(map, 8)
            .and_then(Value::as_u64)
            .ok_or_else(|| Error::new("node created_at must be an integer"))?;
        let expires_at = match map_get(map, 9).unwrap() {
            Value::Null => None,
            Value::Unsigned(value) => Some(*value),
            _ => return Err(Error::new("node expires_at must be null or an integer")),
        };
        let data = map_get(map, 10).unwrap().clone();
        Ok(NodePayload {
            node_id,
            kind,
            label,
            workspace,
            taint,
            confidence,
            provenance,
            created_at,
            expires_at,
            data,
        })
    }

    pub fn to_value(&self) -> Value {
        Value::Map(vec![
            (Value::Unsigned(1), Value::text(&self.node_id)),
            (Value::Unsigned(2), Value::text(&self.kind)),
            (Value::Unsigned(3), Value::text(&self.label)),
            (Value::Unsigned(4), Value::text(&self.workspace)),
            (Value::Unsigned(5), Value::text(self.taint.as_str())),
            (Value::Unsigned(6), Value::Float(self.confidence)),
            (Value::Unsigned(7), self.provenance.clone()),
            (Value::Unsigned(8), Value::Unsigned(self.created_at)),
            (
                Value::Unsigned(9),
                self.expires_at.map(Value::Unsigned).unwrap_or(Value::Null),
            ),
            (Value::Unsigned(10), self.data.clone()),
        ])
    }
}

#[derive(Debug, Clone, PartialEq)]
pub struct EdgePayload {
    pub edge_id: String,
    pub src: String,
    pub dst: String,
    pub kind: String,
    pub weight: f64,
    pub taint: Taint,
    pub created_at: u64,
    pub expires_at: Option<u64>,
    pub data: Value,
}

impl EdgePayload {
    pub fn from_value(value: &Value) -> Result<Self> {
        let map = value
            .as_map()
            .ok_or_else(|| Error::new("edge payload must be a map"))?;
        if map.len() != 9 {
            return Err(Error::new("edge payload must contain exactly keys 1 through 9"));
        }
        for key in 1..=9u64 {
            if map_get(map, key).is_none() {
                return Err(Error::new(format!("edge payload missing key {key}")));
            }
        }
        let edge_id = map_get(map, 1)
            .and_then(Value::as_text)
            .ok_or_else(|| Error::new("edge id must be text"))?
            .to_string();
        let src = map_get(map, 2)
            .and_then(Value::as_text)
            .ok_or_else(|| Error::new("edge src must be text"))?
            .to_string();
        let dst = map_get(map, 3)
            .and_then(Value::as_text)
            .ok_or_else(|| Error::new("edge dst must be text"))?
            .to_string();
        if !valid_identifier(&edge_id) || !valid_identifier(&src) || !valid_identifier(&dst) {
            return Err(Error::new("invalid edge identifier"));
        }
        let kind = map_get(map, 4)
            .and_then(Value::as_text)
            .ok_or_else(|| Error::new("edge kind must be text"))?
            .to_string();
        if !EDGE_KINDS.contains(&kind.as_str()) {
            return Err(Error::new(format!("unknown edge kind: {kind}")));
        }
        let weight = number(map_get(map, 5).unwrap())
            .ok_or_else(|| Error::new("edge weight must be a number"))?;
        let taint_text = map_get(map, 6)
            .and_then(Value::as_text)
            .ok_or_else(|| Error::new("edge taint must be text"))?;
        let taint = Taint::parse(taint_text)?;
        let created_at = map_get(map, 7)
            .and_then(Value::as_u64)
            .ok_or_else(|| Error::new("edge created_at must be an integer"))?;
        let expires_at = match map_get(map, 8).unwrap() {
            Value::Null => None,
            Value::Unsigned(value) => Some(*value),
            _ => return Err(Error::new("edge expires_at must be null or an integer")),
        };
        let data = map_get(map, 9).unwrap().clone();
        Ok(EdgePayload {
            edge_id,
            src,
            dst,
            kind,
            weight,
            taint,
            created_at,
            expires_at,
            data,
        })
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ThreadSummary {
    pub events: usize,
    pub nodes: usize,
    pub edges: usize,
    pub blobs: usize,
    pub head: String,
    pub secret_included: bool,
    pub omitted_secret_events: u64,
}

#[derive(Debug, Clone, PartialEq)]
struct ReplayNode {
    node_id: String,
    kind: String,
    label: String,
    workspace: String,
    taint: Taint,
    confidence: f64,
    provenance: Vec<u8>,
    created_at: u64,
    expires_at: Option<u64>,
    data: Vec<u8>,
}

#[derive(Debug, Clone, PartialEq)]
struct ReplayEdge {
    edge_id: String,
    src: String,
    dst: String,
    kind: String,
    weight: f64,
    taint: Taint,
    created_at: u64,
    expires_at: Option<u64>,
    data: Vec<u8>,
}

fn signed_integer(value: &Value) -> Option<i128> {
    match value {
        Value::Unsigned(number) => Some(*number as i128),
        Value::Negative(magnitude) => Some(-1 - (*magnitude as i128)),
        _ => None,
    }
}

/// Replay graph events to the exact node/edge projections a valid bundle must contain.
fn replay_projection(
    envelopes: &[Envelope],
    secret_included: bool,
) -> Result<(BTreeMap<String, ReplayNode>, BTreeMap<String, ReplayEdge>)> {
    let mut nodes: BTreeMap<String, ReplayNode> = BTreeMap::new();
    let mut edges: BTreeMap<String, ReplayEdge> = BTreeMap::new();
    for envelope in envelopes {
        match envelope.kind.as_str() {
            "graph.node.upsert" => {
                let node = NodePayload::from_value(&envelope.payload)?;
                let entry = ReplayNode {
                    node_id: node.node_id.clone(),
                    kind: node.kind,
                    label: node.label,
                    workspace: node.workspace,
                    taint: node.taint,
                    confidence: node.confidence,
                    provenance: cbor::dumps(&node.provenance)?,
                    created_at: node.created_at,
                    expires_at: node.expires_at,
                    data: cbor::dumps(&node.data)?,
                };
                nodes.insert(node.node_id, entry);
            }
            "graph.edge.upsert" => {
                let edge = EdgePayload::from_value(&envelope.payload)?;
                let entry = ReplayEdge {
                    edge_id: edge.edge_id.clone(),
                    src: edge.src,
                    dst: edge.dst,
                    kind: edge.kind,
                    weight: edge.weight,
                    taint: edge.taint,
                    created_at: edge.created_at,
                    expires_at: edge.expires_at,
                    data: cbor::dumps(&edge.data)?,
                };
                edges.insert(edge.edge_id, entry);
            }
            "graph.node.forget" => {
                let map = envelope
                    .payload
                    .as_map()
                    .ok_or_else(|| invalid_thread("node forget payload must be a map"))?;
                if map.len() > 2
                    || map.iter().any(|(key, _)| !matches!(key, Value::Unsigned(1) | Value::Unsigned(2)))
                {
                    return Err(invalid_thread("node forget payload is malformed"));
                }
                let node_id = map_get(map, 1)
                    .and_then(Value::as_text)
                    .ok_or_else(|| invalid_thread("node forget payload is malformed"))?;
                if !valid_identifier(node_id) {
                    return Err(invalid_thread("invalid node forget identifier"));
                }
                let cascade = match map_get(map, 2) {
                    None => true,
                    Some(Value::Bool(flag)) => *flag,
                    Some(_) => return Err(invalid_thread("node forget cascade must be a boolean")),
                };
                if cascade {
                    edges.retain(|_, edge| edge.src != node_id && edge.dst != node_id);
                }
                nodes.remove(node_id);
            }
            "graph.prune" => {
                let map = envelope
                    .payload
                    .as_map()
                    .ok_or_else(|| invalid_thread("graph prune payload must be a map"))?;
                if map.len() != 1 || !matches!(map[0].0, Value::Unsigned(1)) {
                    return Err(invalid_thread("graph prune payload must contain key 1"));
                }
                let cutoff = signed_integer(&map[0].1)
                    .ok_or_else(|| invalid_thread("graph prune cutoff must be an integer"))?;
                nodes.retain(|_, node| {
                    !matches!(node.expires_at, Some(value) if (value as i128) <= cutoff)
                });
                edges.retain(|_, edge| {
                    !matches!(edge.expires_at, Some(value) if (value as i128) <= cutoff)
                });
            }
            _ => {}
        }
    }
    if !secret_included {
        edges.retain(|_, edge| nodes.contains_key(&edge.src) && nodes.contains_key(&edge.dst));
    }
    Ok((nodes, edges))
}

fn invalid_thread(message: impl Into<String>) -> Error {
    Error::new(message.into())
}

/// Verify a `.cardinal-thread` bundle offline: canonical CBOR framing, re-chained event log,
/// envelope validation, redaction rules, projection types and blob content digests.
pub fn verify_thread(raw: &[u8]) -> Result<ThreadSummary> {
    let value = cbor::loads_canonical(raw)?;
    let bundle = value
        .as_map()
        .ok_or_else(|| invalid_thread("not a cardinal-thread/1 bundle"))?;
    match map_get(bundle, 1).and_then(Value::as_text) {
        Some(THREAD_FORMAT) => {}
        _ => return Err(invalid_thread("not a cardinal-thread/1 bundle")),
    }
    if map_get(bundle, 2).and_then(Value::as_u64).is_none() {
        return Err(invalid_thread("bundle timestamp missing"));
    }
    let head_bytes = map_get(bundle, 3)
        .and_then(Value::as_bytes)
        .ok_or_else(|| invalid_thread("bundle head missing"))?;
    let count = map_get(bundle, 4)
        .and_then(Value::as_u64)
        .ok_or_else(|| invalid_thread("bundle event count missing"))?;
    let event_values = map_get(bundle, 5)
        .and_then(Value::as_array)
        .ok_or_else(|| invalid_thread("bundle events missing"))?;
    let node_values = map_get(bundle, 6)
        .and_then(Value::as_array)
        .ok_or_else(|| invalid_thread("bundle node projection missing"))?;
    let edge_values = map_get(bundle, 7)
        .and_then(Value::as_array)
        .ok_or_else(|| invalid_thread("bundle edge projection missing"))?;
    // Python validation treats a missing blob table as empty; keep both verifiers aligned.
    let empty_blobs: Vec<Value> = Vec::new();
    let blob_values = match map_get(bundle, 8) {
        None | Some(Value::Null) => &empty_blobs,
        Some(Value::Array(values)) => values,
        Some(_) => return Err(invalid_thread("bundle blob table is invalid")),
    };
    let secret_included = match map_get(bundle, 9) {
        None => false,
        Some(Value::Bool(flag)) => *flag,
        Some(_) => return Err(invalid_thread("bundle secret flag must be a boolean")),
    };
    let omitted = match map_get(bundle, 10) {
        None => 0,
        Some(Value::Unsigned(value)) => *value,
        Some(_) => return Err(invalid_thread("bundle omitted-event count is invalid")),
    };
    if count != event_values.len() as u64 {
        return Err(invalid_thread("bundle event count mismatch"));
    }

    let mut chain: Vec<ChainEvent> = Vec::with_capacity(event_values.len());
    let mut envelopes: Vec<Envelope> = Vec::with_capacity(event_values.len());
    for (index, entry) in event_values.iter().enumerate() {
        let item = entry
            .as_array()
            .ok_or_else(|| invalid_thread(format!("malformed event entry {}", index + 1)))?;
        if item.len() != 4 {
            return Err(invalid_thread(format!("malformed event entry {}", index + 1)));
        }
        let seq = item[0]
            .as_u64()
            .ok_or_else(|| invalid_thread(format!("malformed event sequence {}", index + 1)))?;
        let prev = item[1]
            .as_bytes()
            .ok_or_else(|| invalid_thread(format!("malformed event prev_hash {}", index + 1)))?;
        let stored = item[2]
            .as_bytes()
            .ok_or_else(|| invalid_thread(format!("malformed event hash {}", index + 1)))?;
        if stored.len() != 32 {
            return Err(invalid_thread(format!("event {}: invalid hash", seq)));
        }
        let event_cbor = item[3]
            .as_bytes()
            .ok_or_else(|| invalid_thread(format!("event {}: payload is not bytes", seq)))?;
        let envelope_value = cbor::loads_canonical(event_cbor)?;
        let envelope = Envelope::from_value(&envelope_value)?;
        envelopes.push(envelope.clone());
        if !secret_included && envelope.is_secret_event() {
            return Err(invalid_thread(format!(
                "event {seq}: secret-tainted event in a redacted bundle"
            )));
        }
        let mut hash = [0u8; 32];
        hash.copy_from_slice(stored);
        chain.push(ChainEvent {
            seq,
            prev_hash: prev.to_vec(),
            hash,
            cbor: event_cbor.to_vec(),
        });
    }
    let summary = verify_chain(&chain)?;
    let expected_head: &[u8] = if chain.is_empty() { &[] as &[u8] } else { summary.head.as_slice() };
    if head_bytes != expected_head {
        return Err(invalid_thread("bundle head does not match the verified chain"));
    }

    let mut actual_nodes: BTreeMap<String, ReplayNode> = BTreeMap::new();
    for (index, node) in node_values.iter().enumerate() {
        let item = node
            .as_array()
            .ok_or_else(|| invalid_thread(format!("malformed node projection {}", index + 1)))?;
        if item.len() != 10 {
            return Err(invalid_thread(format!("malformed node projection {}", index + 1)));
        }
        let node_id = item[0]
            .as_text()
            .ok_or_else(|| invalid_thread("node id must be text"))?
            .to_string();
        if !valid_identifier(&node_id) || actual_nodes.contains_key(&node_id) {
            return Err(invalid_thread("invalid or duplicate node id"));
        }
        let kind = item[1]
            .as_text()
            .ok_or_else(|| invalid_thread("node kind must be text"))?;
        if !NODE_KINDS.contains(&kind) {
            return Err(invalid_thread("unknown node kind"));
        }
        let label = item[2]
            .as_text()
            .ok_or_else(|| invalid_thread("node label must be text"))?;
        if label.trim().is_empty() {
            return Err(invalid_thread("invalid node label"));
        }
        let workspace = item[3]
            .as_text()
            .ok_or_else(|| invalid_thread("node workspace must be text"))?;
        let taint_text = item[4]
            .as_text()
            .ok_or_else(|| invalid_thread("node taint must be text"))?;
        let taint = Taint::parse(taint_text)?;
        if taint == Taint::Secret && !secret_included {
            return Err(invalid_thread("secret node in a redacted bundle"));
        }
        let confidence = number(&item[5])
            .ok_or_else(|| invalid_thread("node confidence must be a number"))?;
        if !(0.0..=1.0).contains(&confidence) {
            return Err(invalid_thread("node confidence out of range"));
        }
        let provenance = validate_cbor_bytes(&item[6], "node provenance")?;
        let data = validate_cbor_bytes(&item[9], "node data")?;
        let created_at = item[7]
            .as_u64()
            .ok_or_else(|| invalid_thread("node created_at must be an integer"))?;
        let expires_at = match &item[8] {
            Value::Null => None,
            Value::Unsigned(value) => Some(*value),
            _ => return Err(invalid_thread("node expires_at must be null or an integer")),
        };
        actual_nodes.insert(
            node_id.clone(),
            ReplayNode {
                node_id,
                kind: kind.to_string(),
                label: label.to_string(),
                workspace: workspace.to_string(),
                taint,
                confidence,
                provenance,
                created_at,
                expires_at,
                data,
            },
        );
    }

    let mut actual_edges: BTreeMap<String, ReplayEdge> = BTreeMap::new();
    for (index, edge) in edge_values.iter().enumerate() {
        let item = edge
            .as_array()
            .ok_or_else(|| invalid_thread(format!("malformed edge projection {}", index + 1)))?;
        if item.len() != 9 {
            return Err(invalid_thread(format!("malformed edge projection {}", index + 1)));
        }
        let edge_id = item[0]
            .as_text()
            .ok_or_else(|| invalid_thread("edge id must be text"))?
            .to_string();
        if !valid_identifier(&edge_id) || actual_edges.contains_key(&edge_id) {
            return Err(invalid_thread("invalid or duplicate edge id"));
        }
        let src = item[1]
            .as_text()
            .ok_or_else(|| invalid_thread("edge src must be text"))?;
        let dst = item[2]
            .as_text()
            .ok_or_else(|| invalid_thread("edge dst must be text"))?;
        if !actual_nodes.contains_key(src) || !actual_nodes.contains_key(dst) {
            return Err(invalid_thread("edge has a dangling endpoint"));
        }
        let kind = item[3]
            .as_text()
            .ok_or_else(|| invalid_thread("edge kind must be text"))?;
        if !EDGE_KINDS.contains(&kind) {
            return Err(invalid_thread("unknown edge kind"));
        }
        let weight = number(&item[4])
            .ok_or_else(|| invalid_thread("edge weight must be a number"))?;
        let taint_text = item[5]
            .as_text()
            .ok_or_else(|| invalid_thread("edge taint must be text"))?;
        let taint = Taint::parse(taint_text)?;
        if taint == Taint::Secret && !secret_included {
            return Err(invalid_thread("secret edge in a redacted bundle"));
        }
        let created_at = item[6]
            .as_u64()
            .ok_or_else(|| invalid_thread("edge created_at must be an integer"))?;
        let expires_at = match &item[7] {
            Value::Null => None,
            Value::Unsigned(value) => Some(*value),
            _ => return Err(invalid_thread("edge expires_at must be null or an integer")),
        };
        let data = validate_cbor_bytes(&item[8], "edge data")?;
        actual_edges.insert(
            edge_id.clone(),
            ReplayEdge {
                edge_id,
                src: src.to_string(),
                dst: dst.to_string(),
                kind: kind.to_string(),
                weight,
                taint,
                created_at,
                expires_at,
                data,
            },
        );
    }

    let (expected_nodes, expected_edges) = replay_projection(&envelopes, secret_included)?;
    if actual_nodes != expected_nodes || actual_edges != expected_edges {
        return Err(invalid_thread("bundle projections do not match the event log"));
    }

    let mut blob_digests: Vec<String> = Vec::with_capacity(blob_values.len());
    for (index, blob) in blob_values.iter().enumerate() {
        let map = blob
            .as_map()
            .ok_or_else(|| invalid_thread(format!("malformed blob entry {}", index + 1)))?;
        if map.len() != 5 {
            return Err(invalid_thread(format!("malformed blob entry {}", index + 1)));
        }
        let digest = map_get(map, 1)
            .and_then(Value::as_text)
            .ok_or_else(|| invalid_thread("blob digest must be text"))?;
        if digest.len() != 64
            || !digest.bytes().all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte))
            || blob_digests.iter().any(|seen| seen == digest)
        {
            return Err(invalid_thread("invalid or duplicate blob digest"));
        }
        let size = map_get(map, 2)
            .and_then(Value::as_u64)
            .ok_or_else(|| invalid_thread("blob size must be an integer"))?;
        if map_get(map, 3).and_then(Value::as_text).is_none()
            || map_get(map, 4).and_then(Value::as_u64).is_none()
        {
            return Err(invalid_thread("blob metadata is invalid"));
        }
        match map_get(map, 5) {
            Some(Value::Null) => {}
            Some(Value::Bytes(content)) => {
                if content.len() as u64 != size || sha256::hex_encode(&sha256::sha256(content)) != digest {
                    return Err(invalid_thread(format!(
                        "blob {digest}: content does not match digest or size"
                    )));
                }
            }
            _ => return Err(invalid_thread("blob content must be bytes or null")),
        }
        blob_digests.push(digest.to_string());
    }

    Ok(ThreadSummary {
        events: chain.len(),
        nodes: node_values.len(),
        edges: edge_values.len(),
        blobs: blob_values.len(),
        head: sha256::hex_encode(expected_head),
        secret_included,
        omitted_secret_events: omitted,
    })
}
