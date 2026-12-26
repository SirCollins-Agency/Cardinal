//! Cardinal core primitives (dependency-free).
//!
//! * [`cbor`] — deterministic CBOR encoding/decoding (RFC 8949 section 4.2.1)
//! * [`sha256`] — SHA-256 and hex helpers
//! * [`envelope`] — canonical trust envelopes and the hash-chained event log
//! * [`graph`] — typed graph payload validation and `.cardinal-thread` verification
//! * [`routing`] — deterministic, explainable model routing policy
//!
//! [`ffi`] is the small C ABI boundary used by the Android JNI wrapper. The rest of the
//! crate stays safe Rust; unsafe pointer handling is confined to that module.

#![deny(unsafe_op_in_unsafe_fn)]

pub mod cbor;
pub mod envelope;
pub mod ffi;
pub mod graph;
pub mod routing;
pub mod sha256;

pub use cbor::{dumps, dumps_hex, digest, digest_hex, is_canonical, loads, loads_canonical, Error, Result, Value};
pub use envelope::{
    event_hash, verify_chain, ChainEvent, ChainSummary, Envelope, Taint, ENVELOPE_VERSION,
    THREAD_FORMAT,
};
pub use graph::{
    valid_identifier, verify_thread, EdgePayload, NodePayload, ThreadSummary, EDGE_KINDS,
    NODE_KINDS,
};
pub use routing::{
    route, Alternative, Capability, Connectivity, Constraints, Lane, ModelKind, ModelSpec,
    PrivacyMode, ProviderConfig, Reason, Rejection, RoleFamily, RouteDecision, RouteRequest,
    RouteStatus, RouterConfig, Task,
};
pub use sha256::{hex_decode, hex_encode, sha256};
