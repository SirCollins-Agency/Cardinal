//! Canonical CBOR trust envelopes and the SHA-256 hash-chained event/audit log.
//!
//! Envelope keys mirror `for Android/cardinal_graph.py` and `schemas/cardinal.cddl`:
//! 1 version, 2 envelope id, 3 kind, 4 actor, 5 timestamp ms, 6 session, 7 payload,
//! 8 taint, 9 previous hash, 10 sequence, 11 provenance.

use crate::cbor::{self, map_get, Error, Result, Value};
use crate::sha256;

pub const ENVELOPE_VERSION: &str = "cardinal-envelope/1";
pub const THREAD_FORMAT: &str = "cardinal-thread/1";

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Taint {
    Trusted,
    User,
    Derived,
    Untrusted,
    Synthetic,
    Secret,
}

impl Taint {
    pub fn as_str(&self) -> &'static str {
        match self {
            Taint::Trusted => "trusted",
            Taint::User => "user",
            Taint::Derived => "derived",
            Taint::Untrusted => "untrusted",
            Taint::Synthetic => "synthetic",
            Taint::Secret => "secret",
        }
    }

    pub fn parse(value: &str) -> Result<Self> {
        match value {
            "trusted" => Ok(Taint::Trusted),
            "user" => Ok(Taint::User),
            "derived" => Ok(Taint::Derived),
            "untrusted" => Ok(Taint::Untrusted),
            "synthetic" => Ok(Taint::Synthetic),
            "secret" => Ok(Taint::Secret),
            other => Err(Error::new(format!("unknown taint label: {other:?}"))),
        }
    }
}

#[derive(Debug, Clone, PartialEq)]
pub struct Envelope {
    pub version: String,
    pub id: Vec<u8>,
    pub kind: String,
    pub actor: String,
    pub ts_ms: u64,
    pub session: String,
    pub payload: Value,
    pub taint: Taint,
    pub prev_hash: Vec<u8>,
    pub seq: u64,
    pub provenance: Value,
}

impl Envelope {
    pub fn new(
        kind: &str,
        payload: Value,
        seq: u64,
        prev_hash: &[u8],
        id: Vec<u8>,
        ts_ms: u64,
        session: &str,
        taint: Taint,
        provenance: Value,
    ) -> Result<Self> {
        let envelope = Envelope {
            version: ENVELOPE_VERSION.to_string(),
            id,
            kind: kind.to_string(),
            actor: "cardinal".to_string(),
            ts_ms,
            session: session.to_string(),
            payload,
            taint,
            prev_hash: prev_hash.to_vec(),
            seq,
            provenance,
        };
        envelope.validate()?;
        Ok(envelope)
    }

    pub fn validate(&self) -> Result<()> {
        if self.version != ENVELOPE_VERSION {
            return Err(Error::new("unsupported envelope version"));
        }
        if self.id.len() != 16 {
            return Err(Error::new("envelope id must be 16 bytes"));
        }
        if self.kind.is_empty() || self.actor.is_empty() || self.session.is_empty() {
            return Err(Error::new("envelope kind, actor and session must be non-empty"));
        }
        if self.seq < 1 {
            return Err(Error::new("envelope sequence must be a positive integer"));
        }
        if self.prev_hash.len() != 0 && self.prev_hash.len() != 32 {
            return Err(Error::new("envelope prev_hash must be empty or 32 bytes"));
        }
        if !matches!(self.provenance, Value::Map(_)) {
            return Err(Error::new("envelope provenance must be a map"));
        }
        Ok(())
    }

    pub fn to_value(&self) -> Value {
        Value::Map(vec![
            (Value::Unsigned(1), Value::text(&self.version)),
            (Value::Unsigned(2), Value::Bytes(self.id.clone())),
            (Value::Unsigned(3), Value::text(&self.kind)),
            (Value::Unsigned(4), Value::text(&self.actor)),
            (Value::Unsigned(5), Value::Unsigned(self.ts_ms)),
            (Value::Unsigned(6), Value::text(&self.session)),
            (Value::Unsigned(7), self.payload.clone()),
            (Value::Unsigned(8), Value::text(self.taint.as_str())),
            (Value::Unsigned(9), Value::Bytes(self.prev_hash.clone())),
            (Value::Unsigned(10), Value::Unsigned(self.seq)),
            (Value::Unsigned(11), self.provenance.clone()),
        ])
    }

    pub fn from_value(value: &Value) -> Result<Self> {
        let map = value
            .as_map()
            .ok_or_else(|| Error::new("envelope must be a map"))?;
        if map.len() != 11 {
            return Err(Error::new("envelope must contain exactly keys 1 through 11"));
        }
        for key in 1..=11u64 {
            if map_get(map, key).is_none() {
                return Err(Error::new(format!("envelope missing key {key}")));
            }
        }
        let version = map_get(map, 1)
            .and_then(Value::as_text)
            .ok_or_else(|| Error::new("envelope version must be text"))?
            .to_string();
        if version != ENVELOPE_VERSION {
            return Err(Error::new("unsupported envelope version"));
        }
        let id = map_get(map, 2)
            .and_then(Value::as_bytes)
            .ok_or_else(|| Error::new("envelope id must be bytes"))?
            .to_vec();
        if id.len() != 16 {
            return Err(Error::new("envelope id must be 16 bytes"));
        }
        let kind = map_get(map, 3)
            .and_then(Value::as_text)
            .ok_or_else(|| Error::new("envelope kind must be text"))?
            .to_string();
        let actor = map_get(map, 4)
            .and_then(Value::as_text)
            .ok_or_else(|| Error::new("envelope actor must be text"))?
            .to_string();
        let ts_ms = map_get(map, 5)
            .and_then(Value::as_u64)
            .ok_or_else(|| Error::new("envelope timestamp must be a non-negative integer"))?;
        let session = map_get(map, 6)
            .and_then(Value::as_text)
            .ok_or_else(|| Error::new("envelope session must be text"))?
            .to_string();
        let payload = map_get(map, 7)
            .ok_or_else(|| Error::new("envelope payload is missing"))?
            .clone();
        let taint_text = map_get(map, 8)
            .and_then(Value::as_text)
            .ok_or_else(|| Error::new("envelope taint must be text"))?;
        let taint = Taint::parse(taint_text)?;
        let prev_hash = map_get(map, 9)
            .and_then(Value::as_bytes)
            .ok_or_else(|| Error::new("envelope prev_hash must be bytes"))?
            .to_vec();
        let seq = map_get(map, 10)
            .and_then(Value::as_u64)
            .ok_or_else(|| Error::new("envelope sequence must be a positive integer"))?;
        let provenance = map_get(map, 11)
            .ok_or_else(|| Error::new("envelope provenance is missing"))?
            .clone();
        let envelope = Envelope {
            version, id, kind, actor, ts_ms, session, payload, taint, prev_hash, seq, provenance,
        };
        envelope.validate()?;
        Ok(envelope)
    }

    /// Canonical CBOR encoding of the envelope.
    pub fn encode(&self) -> Result<Vec<u8>> {
        cbor::dumps(&self.to_value())
    }

    pub fn is_secret_event(&self) -> bool {
        if self.taint == Taint::Secret {
            return true;
        }
        if let Some(payload) = self.payload.as_map() {
            if self.kind == "graph.node.upsert" {
                if let Some(taint) = map_get(payload, 5).and_then(Value::as_text) {
                    if taint == "secret" {
                        return true;
                    }
                }
            }
            if self.kind == "graph.edge.upsert" {
                if let Some(taint) = map_get(payload, 6).and_then(Value::as_text) {
                    if taint == "secret" {
                        return true;
                    }
                }
            }
        }
        false
    }
}

/// The hash chain link: `SHA-256(prev_hash || canonical_envelope_cbor)`.
pub fn event_hash(prev_hash: &[u8], envelope_cbor: &[u8]) -> [u8; 32] {
    let mut buffer = Vec::with_capacity(prev_hash.len() + envelope_cbor.len());
    buffer.extend_from_slice(prev_hash);
    buffer.extend_from_slice(envelope_cbor);
    sha256::sha256(&buffer)
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ChainEvent {
    pub seq: u64,
    pub prev_hash: Vec<u8>,
    pub hash: [u8; 32],
    pub cbor: Vec<u8>,
}

impl ChainEvent {
    pub fn from_envelope(envelope: &Envelope, prev_hash: &[u8]) -> Result<Self> {
        let cbor = envelope.encode()?;
        let hash = event_hash(prev_hash, &cbor);
        Ok(ChainEvent {
            seq: envelope.seq,
            prev_hash: prev_hash.to_vec(),
            hash,
            cbor,
        })
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ChainSummary {
    pub events: usize,
    pub head: [u8; 32],
}

/// Verify a hash-chained audit log starting from the empty previous hash and sequence 1.
/// Every event must be canonical CBOR containing a valid envelope whose sequence matches.
pub fn verify_chain(events: &[ChainEvent]) -> Result<ChainSummary> {
    let mut previous = [0u8; 32];
    let mut previous_len = 0usize;
    for (index, event) in events.iter().enumerate() {
        let expected_seq = (index as u64) + 1;
        if event.seq != expected_seq {
            return Err(Error::new(format!(
                "event {}: sequence mismatch (expected {})",
                event.seq, expected_seq
            )));
        }
        if event.prev_hash.as_slice() != &previous[..previous_len] {
            return Err(Error::new(format!(
                "event {}: prev_hash does not match previous event",
                event.seq
            )));
        }
        let value = cbor::loads_canonical(&event.cbor)
            .map_err(|error| Error::new(format!("event {}: invalid canonical CBOR: {error}", event.seq)))?;
        let envelope = Envelope::from_value(&value)
            .map_err(|error| Error::new(format!("event {}: invalid envelope: {error}", event.seq)))?;
        if envelope.seq != event.seq {
            return Err(Error::new(format!("event {}: envelope sequence mismatch", event.seq)));
        }
        if envelope.prev_hash != event.prev_hash {
            return Err(Error::new(format!("event {}: envelope prev_hash mismatch", event.seq)));
        }
        let actual = event_hash(&event.prev_hash, &event.cbor);
        if actual != event.hash {
            return Err(Error::new(format!("event {}: hash mismatch", event.seq)));
        }
        previous = actual;
        previous_len = 32;
    }
    let head = if previous_len == 32 { previous } else { [0u8; 32] };
    Ok(ChainSummary { events: events.len(), head })
}
