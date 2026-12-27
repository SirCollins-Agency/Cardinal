//! Cross-language golden vectors. The CBOR and envelope constants mirror
//! `for Android/tests/test_cardinal_fabric.py` so Python and Rust cannot drift silently.

use cardinal_core::cbor::{self, Error, Value};
use cardinal_core::envelope::{event_hash, verify_chain, ChainEvent, Envelope, Taint};
use cardinal_core::graph::verify_thread;
use cardinal_core::routing::{
    check_provider_endpoint, route, Capability, Connectivity, Lane, ModelKind, ModelSpec,
    PrivacyMode, ProviderConfig, RoleFamily, RouteRequest, RouteStatus, RouterConfig, Task,
};
use cardinal_core::{hex_decode, hex_encode, sha256};

const VECTOR_ENVELOPE_1_HEX: &str = concat!(
    "ab017363617264696e616c2d656e76656c6f70652f31025000112233445566778899aabbccddeeff",
    "036b61756469742e726f757465046863617264696e616c051b0000019b2dcd7c0006666661627269",
    "6307a2016464656d6f020308677472757374656409400a010ba166736f7572636567766563746f7273"
);
const VECTOR_ENVELOPE_1_HASH: &str =
    "3600afef4ae72a46250473b56563e6b640c03ab85a2e59071139463547d3ee12";
const VECTOR_ENVELOPE_2_HEX: &str = concat!(
    "ab017363617264696e616c2d656e76656c6f70652f310250ffeeddccbbaa99887766554433221100",
    "037167726170682e6e6f64652e757073657274046863617264696e616c051b0000019b2dcd7c0106",
    "6764656661756c7407aa01666e5f64656d6f02646e6f74650377436f6e7465787420696e2e204163",
    "74696f6e206f75742e046764656661756c7405647573657206fb3feccccccccccccd07a0081b0000",
    "019b2dcd7c0109f60aa2616e26647461677382616161620864757365720958203600afef4ae72a46",
    "250473b56563e6b640c03ab85a2e59071139463547d3ee120a020ba0"
);
const VECTOR_ENVELOPE_2_HASH: &str =
    "bbb852296454a498f202a1e30f094753249dff9542abeae0d801a7f8f52e0e3d";

fn map(entries: Vec<(Value, Value)>) -> Value {
    Value::Map(entries)
}

fn lower(hex: &str) -> Vec<u8> {
    hex_decode(hex).expect("valid test hex")
}

#[test]
fn sha256_known_vectors() {
    assert_eq!(
        hex_encode(&sha256(b"")),
        "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    );
    assert_eq!(
        hex_encode(&sha256(b"abc")),
        "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    );
    assert_eq!(
        hex_encode(&sha256(b"abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq")),
        "248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1"
    );
}

#[test]
fn cbor_rfc8949_vectors() {
    let vectors: Vec<(Value, &str)> = vec![
        (Value::Unsigned(0), "00"),
        (Value::Unsigned(1), "01"),
        (Value::Unsigned(10), "0a"),
        (Value::Unsigned(23), "17"),
        (Value::Unsigned(24), "1818"),
        (Value::Unsigned(100), "1864"),
        (Value::Unsigned(1000), "1903e8"),
        (Value::Unsigned(1000000), "1a000f4240"),
        (Value::Unsigned(1000000000000), "1b000000e8d4a51000"),
        (Value::Negative(0), "20"),
        (Value::Negative(9), "29"),
        (Value::Negative(99), "3863"),
        (Value::Negative(999), "3903e7"),
        (Value::Float(1.0), "f93c00"),
        (Value::Float(1.5), "f93e00"),
        (Value::Float(65504.0), "f97bff"),
        (Value::Float(100000.0), "fa47c35000"),
        (Value::Float(1.1), "fb3ff199999999999a"),
        (Value::Float(0.0), "f90000"),
        (Value::Float(-0.0), "f98000"),
        (Value::Float(f64::INFINITY), "f97c00"),
        (Value::Float(f64::NEG_INFINITY), "f9fc00"),
        (Value::Float(1e300), "fb7e37e43c8800759c"),
        (Value::Float(2f64.powi(-24)), "f90001"),
        (Value::Bytes(vec![]), "40"),
        (Value::Bytes(vec![1, 2, 3, 4]), "4401020304"),
        (Value::text(""), "60"),
        (Value::text("a"), "6161"),
        (Value::text("IETF"), "6449455446"),
        (
            Value::Array(vec![Value::text("a"), map(vec![(Value::text("b"), Value::text("c"))])]),
            "826161a161626163",
        ),
        (
            map(vec![
                (Value::text("a"), Value::Unsigned(1)),
                (Value::text("b"), Value::Array(vec![Value::Unsigned(2), Value::Unsigned(3)])),
            ]),
            "a26161016162820203",
        ),
    ];
    for (value, expected) in vectors {
        assert_eq!(cbor::dumps_hex(&value).unwrap(), expected, "encoding {value:?}");
        let decoded = cbor::loads_canonical(&lower(expected)).unwrap();
        assert_eq!(decoded, value, "roundtrip {expected}");
    }
}

#[test]
fn cbor_canonical_rules() {
    assert_eq!(
        cbor::dumps_hex(&map(vec![
            (Value::text("b"), Value::Unsigned(1)),
            (Value::text("a"), Value::Unsigned(2)),
        ]))
        .unwrap(),
        "a2616102616201"
    );
    assert_eq!(
        cbor::dumps_hex(&map(vec![
            (Value::Unsigned(10), Value::Unsigned(1)),
            (Value::Unsigned(100), Value::Unsigned(2)),
            (Value::text("a"), Value::Unsigned(3)),
        ]))
        .unwrap(),
        "a30a01186402616103"
    );
    assert_eq!(cbor::dumps_hex(&Value::Float(f64::NAN)).unwrap(), "f97e00");
    assert_eq!(
        cbor::dumps_hex(&Value::Tag(1, Box::new(Value::Unsigned(1363896240)))).unwrap(),
        "c11a514b67b0"
    );
    let negative_zero = cbor::loads_canonical(&lower("f98000")).unwrap();
    match negative_zero {
        Value::Float(value) => assert_eq!(value.to_bits(), (-0.0f64).to_bits()),
        other => panic!("expected float, got {other:?}"),
    }
    assert!(!cbor::is_canonical(&lower("a2616201616102")));
    assert!(cbor::is_canonical(&lower("a2616102616201")));
    assert!(matches!(
        cbor::loads_canonical(&lower("a2616102616102")),
        Err(Error(_))
    ));
    assert!(cbor::loads(&[]).is_err());
    assert!(cbor::loads(&lower("0000")).is_err());
    assert_eq!(
        cbor::dumps_hex(&map(vec![
            (Value::Unsigned(1), Value::text("cardinal-envelope/1")),
            (Value::Unsigned(2), Value::Bytes(lower("00112233445566778899aabbccddeeff"))),
        ]))
        .unwrap(),
        "a2017363617264696e616c2d656e76656c6f70652f31025000112233445566778899aabbccddeeff"
    );
}

fn vector_envelope_1() -> Envelope {
    Envelope {
        version: "cardinal-envelope/1".to_string(),
        id: lower("00112233445566778899aabbccddeeff"),
        kind: "audit.route".to_string(),
        actor: "cardinal".to_string(),
        ts_ms: 1_766_000_000_000,
        session: "fabric".to_string(),
        payload: map(vec![
            (Value::Unsigned(1), Value::text("demo")),
            (Value::Unsigned(2), Value::Unsigned(3)),
        ]),
        taint: Taint::Trusted,
        prev_hash: vec![],
        seq: 1,
        provenance: map(vec![(Value::text("source"), Value::text("vectors"))]),
    }
}

fn vector_envelope_2(previous_hash: &[u8]) -> Envelope {
    Envelope {
        version: "cardinal-envelope/1".to_string(),
        id: lower("ffeeddccbbaa99887766554433221100"),
        kind: "graph.node.upsert".to_string(),
        actor: "cardinal".to_string(),
        ts_ms: 1_766_000_000_001,
        session: "default".to_string(),
        payload: map(vec![
            (Value::Unsigned(1), Value::text("n_demo")),
            (Value::Unsigned(2), Value::text("note")),
            (Value::Unsigned(3), Value::text("Context in. Action out.")),
            (Value::Unsigned(4), Value::text("default")),
            (Value::Unsigned(5), Value::text("user")),
            (Value::Unsigned(6), Value::Float(0.9)),
            (Value::Unsigned(7), map(vec![])),
            (Value::Unsigned(8), Value::Unsigned(1_766_000_000_001)),
            (Value::Unsigned(9), Value::Null),
            (
                Value::Unsigned(10),
                map(vec![
                    (Value::text("n"), Value::Negative(6)),
                    (Value::text("tags"), Value::Array(vec![Value::text("a"), Value::text("b")])),
                ]),
            ),
        ]),
        taint: Taint::User,
        prev_hash: previous_hash.to_vec(),
        seq: 2,
        provenance: map(vec![]),
    }
}

#[test]
fn envelope_golden_vectors_match_python() {
    let first = vector_envelope_1();
    let encoded = first.encode().unwrap();
    assert_eq!(hex_encode(&encoded), VECTOR_ENVELOPE_1_HEX);
    assert_eq!(hex_encode(&sha256(&encoded)), VECTOR_ENVELOPE_1_HASH);

    let decoded = cbor::loads_canonical(&encoded).unwrap();
    let parsed = Envelope::from_value(&decoded).unwrap();
    assert_eq!(parsed, first);

    let first_hash = event_hash(&[], &encoded);
    assert_eq!(hex_encode(&first_hash), VECTOR_ENVELOPE_1_HASH);
    let second = vector_envelope_2(&first_hash);
    let encoded_second = second.encode().unwrap();
    assert_eq!(hex_encode(&encoded_second), VECTOR_ENVELOPE_2_HEX);
    assert_eq!(
        hex_encode(&event_hash(&first_hash, &encoded_second)),
        VECTOR_ENVELOPE_2_HASH
    );
    assert_eq!(Envelope::from_value(&cbor::loads_canonical(&encoded_second).unwrap()).unwrap(), second);
}

#[test]
fn audit_chain_verifies_and_detects_tampering() {
    let first = vector_envelope_1();
    let first_cbor = first.encode().unwrap();
    let first_hash = event_hash(&[], &first_cbor);
    let second = vector_envelope_2(&first_hash);
    let second_cbor = second.encode().unwrap();
    let second_hash = event_hash(&first_hash, &second_cbor);
    let events = vec![
        ChainEvent { seq: 1, prev_hash: vec![], hash: first_hash, cbor: first_cbor.clone() },
        ChainEvent {
            seq: 2,
            prev_hash: first_hash.to_vec(),
            hash: second_hash,
            cbor: second_cbor.clone(),
        },
    ];
    let summary = verify_chain(&events).unwrap();
    assert_eq!(summary.events, 2);
    assert_eq!(hex_encode(&summary.head), VECTOR_ENVELOPE_2_HASH);

    let mut tampered = events.clone();
    tampered[1].cbor[10] ^= 0x01;
    assert!(verify_chain(&tampered).is_err());

    let mut broken_prev = events.clone();
    broken_prev[1].prev_hash = vec![0u8; 32];
    assert!(verify_chain(&broken_prev).is_err());

    let mut gap = events.clone();
    gap[1].seq = 3;
    assert!(verify_chain(&gap).is_err());

    assert!(verify_chain(&[]).is_ok());
}

#[test]
fn thread_bundle_verifies_and_rejects_tampering() {
    let first = vector_envelope_1();
    let first_cbor = first.encode().unwrap();
    let first_hash = event_hash(&[], &first_cbor);
    let blob_content = b"cardinal payload".to_vec();
    let blob_digest = hex_encode(&sha256(&blob_content));
    let bundle = map(vec![
        (Value::Unsigned(1), Value::text("cardinal-thread/1")),
        (Value::Unsigned(2), Value::Unsigned(1_766_000_000_000)),
        (Value::Unsigned(3), Value::Bytes(first_hash.to_vec())),
        (Value::Unsigned(4), Value::Unsigned(1)),
        (
            Value::Unsigned(5),
            Value::Array(vec![Value::Array(vec![
                Value::Unsigned(1),
                Value::Bytes(vec![]),
                Value::Bytes(first_hash.to_vec()),
                Value::Bytes(first_cbor.clone()),
            ])]),
        ),
        (Value::Unsigned(6), Value::Array(vec![])),
        (Value::Unsigned(7), Value::Array(vec![])),
        (
            Value::Unsigned(8),
            Value::Array(vec![map(vec![
                (Value::Unsigned(1), Value::text(&blob_digest)),
                (Value::Unsigned(2), Value::Unsigned(blob_content.len() as u64)),
                (Value::Unsigned(3), Value::text("text/plain")),
                (Value::Unsigned(4), Value::Unsigned(1_766_000_000_000)),
                (Value::Unsigned(5), Value::Bytes(blob_content.clone())),
            ])]),
        ),
        (Value::Unsigned(9), Value::Bool(false)),
        (Value::Unsigned(10), Value::Unsigned(0)),
    ]);
    let raw = cbor::dumps(&bundle).unwrap();
    assert!(cbor::is_canonical(&raw));
    let summary = verify_thread(&raw).unwrap();
    assert_eq!(summary.events, 1);
    assert_eq!(summary.blobs, 1);
    assert_eq!(summary.head, VECTOR_ENVELOPE_1_HASH);
    assert!(!summary.secret_included);

    let tampered_event = {
        let mut copy = bundle.clone();
        if let Value::Map(entries) = &mut copy {
            for (key, value) in entries.iter_mut() {
                if *key == Value::Unsigned(5) {
                    if let Value::Array(events) = value {
                        if let Value::Array(event) = &mut events[0] {
                            if let Value::Bytes(bytes) = &mut event[3] {
                                bytes[10] ^= 0x01;
                            }
                        }
                    }
                }
            }
        }
        cbor::dumps(&copy).unwrap()
    };
    assert!(verify_thread(&tampered_event).is_err());

    let tampered_blob = {
        let mut copy = bundle.clone();
        if let Value::Map(entries) = &mut copy {
            for (key, value) in entries.iter_mut() {
                if *key == Value::Unsigned(8) {
                    if let Value::Array(blobs) = value {
                        if let Value::Map(blob) = &mut blobs[0] {
                            for (blob_key, blob_value) in blob.iter_mut() {
                                if *blob_key == Value::Unsigned(5) {
                                    if let Value::Bytes(bytes) = blob_value {
                                        bytes[0] ^= 0x01;
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
        cbor::dumps(&copy).unwrap()
    };
    assert!(verify_thread(&tampered_blob).is_err());
}

#[test]
fn graph_payload_roundtrip() {
    let payload = map(vec![
        (Value::Unsigned(1), Value::text("n_demo")),
        (Value::Unsigned(2), Value::text("note")),
        (Value::Unsigned(3), Value::text("Context in. Action out.")),
        (Value::Unsigned(4), Value::text("default")),
        (Value::Unsigned(5), Value::text("user")),
        (Value::Unsigned(6), Value::Float(0.9)),
        (Value::Unsigned(7), map(vec![])),
        (Value::Unsigned(8), Value::Unsigned(1_766_000_000_001)),
        (Value::Unsigned(9), Value::Null),
        (
            Value::Unsigned(10),
            map(vec![(Value::text("tags"), Value::Array(vec![Value::text("a"), Value::text("b")]))]),
        ),
    ]);
    let node = cardinal_core::NodePayload::from_value(&payload).unwrap();
    assert_eq!(node.kind, "note");
    assert_eq!(node.taint, Taint::User);
    assert_eq!(node.to_value(), payload);
    let mut bad = payload.clone();
    if let Value::Map(entries) = &mut bad {
        for (key, value) in entries.iter_mut() {
            if *key == Value::Unsigned(2) {
                *value = Value::text("not_a_kind");
            }
        }
    }
    assert!(cardinal_core::NodePayload::from_value(&bad).is_err());
}

fn sample_models() -> Vec<ModelSpec> {
    vec![ModelSpec::new(
        "qwen3.5-0.8b-q4-k-m",
        "llama.cpp",
        ModelKind::Model,
        RoleFamily::Chat,
        1_500_000_000,
        "Apache-2.0",
    )
    .with_capabilities(&[
        Capability::Tools,
        Capability::StructuredOutput,
        Capability::Vision,
        Capability::Multimodal,
    ])
    .with_quantization("Q4_K_M")
    .with_vision(true)
    .with_installed(false)]
}

fn lan_config() -> RouterConfig {
    RouterConfig {
        privacy_mode: PrivacyMode::AllowCloud,
        providers: vec![ProviderConfig::new(
            "ollama-lan",
            "ollama",
            Lane::Lan,
            "http://192.168.1.20:11434/v1",
            &["qwen3:4b"],
        )
        .with_capabilities(&[Capability::Tools, Capability::StructuredOutput])],
        role_preferences: vec![],
    }
}

#[test]
fn routing_matches_explainable_policy() {
    let models = sample_models();
    let config = lan_config();

    let lan = route(&RouteRequest::default(), &config, &models);
    assert_eq!(lan.status, RouteStatus::Selected);
    assert_eq!(lan.lane, Some(Lane::Lan));
    assert_eq!(lan.provider_id.as_deref(), Some("ollama-lan"));
    assert_eq!(lan.model.as_deref(), Some("qwen3:4b"));
    assert_eq!(lan.score, Some(55.0));
    assert_eq!(lan.constraints.privacy_mode, PrivacyMode::AllowCloud);

    let offline = route(
        &RouteRequest { connectivity: Connectivity::Offline, ..RouteRequest::default() },
        &config,
        &models,
    );
    assert_eq!(offline.status, RouteStatus::DownloadRequired);
    assert_eq!(offline.lane, Some(Lane::OnDevice));
    assert_eq!(offline.model.as_deref(), Some("qwen3.5-0.8b-q4-k-m"));
    assert!(offline.reasons.iter().any(|item| item.code == "download_required"));

    let local = route(
        &RouteRequest { privacy: Some(PrivacyMode::LocalOnly), ..RouteRequest::default() },
        &config,
        &models,
    );
    assert_eq!(local.lane, Some(Lane::OnDevice));
    assert_eq!(local.constraints.privacy_mode, PrivacyMode::LocalOnly);

    let sensitive = route(
        &RouteRequest {
            task: Task::Phone,
            prompt: "my credit card number is 4111".to_string(),
            connectivity: Connectivity::Lan,
            ..RouteRequest::default()
        },
        &config,
        &models,
    );
    assert_eq!(sensitive.constraints.privacy_mode, PrivacyMode::LocalOnly);
    assert_eq!(sensitive.lane, Some(Lane::OnDevice));
    assert!(sensitive.reasons.iter().any(|item| item.code == "sensitive_input"));

    let vision = route(
        &RouteRequest {
            task: Task::Vision,
            requires: vec![Capability::Vision],
            connectivity: Connectivity::Lan,
            ..RouteRequest::default()
        },
        &config,
        &models,
    );
    assert_eq!(vision.status, RouteStatus::DownloadRequired);
    assert_eq!(vision.lane, Some(Lane::OnDevice));
    assert!(vision
        .rejected
        .iter()
        .any(|item| item.reason == "missing_capabilities:vision"));

    let missing = route(
        &RouteRequest {
            requires: vec![Capability::LongContext],
            connectivity: Connectivity::Lan,
            ..RouteRequest::default()
        },
        &config,
        &models,
    );
    assert_eq!(missing.status, RouteStatus::CapabilityMissing);
    assert!(missing
        .rejected
        .iter()
        .any(|item| item.reason == "missing_capabilities:long_context"));

    let override_ok = route(
        &RouteRequest {
            model_override: Some("ollama-lan/qwen3:4b".to_string()),
            ..RouteRequest::default()
        },
        &config,
        &models,
    );
    assert_eq!(override_ok.lane, Some(Lane::Lan));
    assert_eq!(override_ok.model.as_deref(), Some("qwen3:4b"));

    let override_bad = route(
        &RouteRequest {
            model_override: Some("nope/model".to_string()),
            ..RouteRequest::default()
        },
        &config,
        &models,
    );
    assert_eq!(override_bad.status, RouteStatus::CapabilityMissing);
    assert!(override_bad
        .rejected
        .iter()
        .any(|item| item.reason == "model_override_mismatch"));

    let tight_embedding = route(
        &RouteRequest {
            task: Task::Embedding,
            available_ram_bytes: Some(64 * 1024 * 1024),
            ..RouteRequest::default()
        },
        &config,
        &models,
    );
    assert_eq!(tight_embedding.status, RouteStatus::CapabilityMissing);
}

#[test]
fn routing_cloud_and_installed_on_device() {
    let models = sample_models();
    let cloud_only = RouterConfig {
        privacy_mode: PrivacyMode::AllowCloud,
        providers: vec![ProviderConfig::new(
            "cloud-api",
            "openai-compatible",
            Lane::Cloud,
            "https://api.example.test/v1",
            &["large-model"],
        )
        .with_capabilities(&[Capability::Tools, Capability::Vision])
        .with_key_ref("CLOUD_API_KEY")],
        role_preferences: vec![],
    };
    let cloud = route(&RouteRequest::default(), &cloud_only, &models);
    assert_eq!(cloud.status, RouteStatus::Selected);
    assert_eq!(cloud.lane, Some(Lane::Cloud));
    assert_eq!(cloud.model.as_deref(), Some("large-model"));
    assert_eq!(cloud.score, Some(40.0));

    let locked = RouterConfig { privacy_mode: PrivacyMode::LocalOnly, ..cloud_only.clone() };
    let locked_decision = route(&RouteRequest::default(), &locked, &models);
    assert_ne!(locked_decision.lane, Some(Lane::Cloud));
    assert_eq!(locked_decision.lane, Some(Lane::OnDevice));
    assert!(locked_decision
        .rejected
        .iter()
        .any(|item| item.reason == "cloud_not_enabled"));

    let no_credentials = RouterConfig {
        privacy_mode: PrivacyMode::AllowCloud,
        providers: vec![ProviderConfig::new(
            "cloud-api",
            "openai-compatible",
            Lane::Cloud,
            "https://api.example.test/v1",
            &["large-model"],
        )],
        role_preferences: vec![],
    };
    let unauthorised = route(&RouteRequest::default(), &no_credentials, &models);
    assert_eq!(unauthorised.lane, Some(Lane::OnDevice));
    assert!(unauthorised
        .rejected
        .iter()
        .any(|item| item.reason == "missing_credentials"));

    let installed_models: Vec<ModelSpec> =
        models.into_iter().map(|model| model.with_installed(true)).collect();
    let phone = route(
        &RouteRequest { task: Task::Phone, prompt: "open clock".to_string(), ..RouteRequest::default() },
        &RouterConfig::default(),
        &installed_models,
    );
    assert_eq!(phone.status, RouteStatus::Selected);
    assert_eq!(phone.lane, Some(Lane::OnDevice));
    assert_eq!(phone.model.as_deref(), Some("qwen3.5-0.8b-q4-k-m"));
    assert!(phone.score.unwrap() > 100.0);
}


#[test]
fn endpoint_policy_shared_golden_vectors() {
    let table = include_str!("../../for Android/tests/vectors/endpoint_policy.tsv");
    let mut checked = 0usize;
    for line in table.lines() {
        if line.is_empty() || line.starts_with('#') {
            continue;
        }
        let fields: Vec<&str> = line.split('\t').collect();
        assert_eq!(fields.len(), 4, "malformed vector: {line}");
        let lane = match fields[0] {
            "lan" => Lane::Lan,
            "cloud" => Lane::Cloud,
            other => panic!("unexpected lane {other}"),
        };
        let accepted = fields[3] == "yes";
        let result = check_provider_endpoint(lane, fields[1], fields[2] == "yes");
        assert_eq!(
            result.is_ok(),
            accepted,
            "lane={} endpoint={:?} key={} -> {:?}",
            fields[0],
            fields[1],
            fields[2],
            result
        );
        checked += 1;
    }
    assert!(checked > 40);
}

#[test]
fn routing_needs_tools_requires_tools_capability() {
    let models = sample_models();
    let config = RouterConfig {
        privacy_mode: PrivacyMode::AllowLan,
        providers: vec![ProviderConfig::new(
            "ollama-lan",
            "ollama",
            Lane::Lan,
            "http://192.168.1.20:11434/v1",
            &["qwen3:4b"],
        )
        .with_capabilities(&[])],
        role_preferences: vec![],
    };
    let decision = route(
        &RouteRequest {
            prompt: "use a tool".to_string(),
            needs_tools: true,
            ..RouteRequest::default()
        },
        &config,
        &models,
    );
    assert_ne!(decision.lane, Some(Lane::Lan));
    assert!(decision.constraints.requires.contains(&Capability::Tools));
    assert!(decision.reasons.iter().any(|item| item.code == "tools_requested"));
    assert!(decision
        .rejected
        .iter()
        .any(|item| item.reason == "missing_capabilities:tools"));
}

#[test]
fn routing_long_sensitive_prompt_fails_closed_to_local() {
    let models = sample_models();
    let config = lan_config();
    let mut prompt = "filler text before the secret ".repeat(800);
    prompt.push_str(" my password is hunter2 ");
    prompt.push_str(&"filler text after the secret ".repeat(1600));
    assert!(prompt.len() > 32768);
    let decision = route(
        &RouteRequest { prompt, ..RouteRequest::default() },
        &config,
        &models,
    );
    assert_eq!(decision.constraints.privacy_mode, PrivacyMode::LocalOnly);
    assert_eq!(decision.lane, Some(Lane::OnDevice));
    assert!(decision.reasons.iter().any(|item| item.code == "sensitive_input"));
}

fn graph_node_payload(
    id: &str,
    kind: &str,
    label: &str,
    taint: &str,
    created_at: u64,
    expires_at: Option<u64>,
) -> Value {
    map(vec![
        (Value::Unsigned(1), Value::text(id)),
        (Value::Unsigned(2), Value::text(kind)),
        (Value::Unsigned(3), Value::text(label)),
        (Value::Unsigned(4), Value::text("default")),
        (Value::Unsigned(5), Value::text(taint)),
        (Value::Unsigned(6), Value::Float(0.9)),
        (Value::Unsigned(7), map(vec![])),
        (Value::Unsigned(8), Value::Unsigned(created_at)),
        (
            Value::Unsigned(9),
            expires_at.map(Value::Unsigned).unwrap_or(Value::Null),
        ),
        (Value::Unsigned(10), map(vec![])),
    ])
}

fn graph_edge_payload(
    id: &str,
    src: &str,
    dst: &str,
    kind: &str,
    taint: &str,
    created_at: u64,
    expires_at: Option<u64>,
) -> Value {
    map(vec![
        (Value::Unsigned(1), Value::text(id)),
        (Value::Unsigned(2), Value::text(src)),
        (Value::Unsigned(3), Value::text(dst)),
        (Value::Unsigned(4), Value::text(kind)),
        (Value::Unsigned(5), Value::Float(0.5)),
        (Value::Unsigned(6), Value::text(taint)),
        (Value::Unsigned(7), Value::Unsigned(created_at)),
        (
            Value::Unsigned(8),
            expires_at.map(Value::Unsigned).unwrap_or(Value::Null),
        ),
        (Value::Unsigned(9), map(vec![])),
    ])
}

fn graph_projection_node(
    id: &str,
    kind: &str,
    label: &str,
    taint: &str,
    created_at: u64,
    expires_at: Option<u64>,
) -> Value {
    let empty = cbor::dumps(&map(vec![])).unwrap();
    Value::Array(vec![
        Value::text(id),
        Value::text(kind),
        Value::text(label),
        Value::text("default"),
        Value::text(taint),
        Value::Float(0.9),
        Value::Bytes(empty.clone()),
        Value::Unsigned(created_at),
        expires_at.map(Value::Unsigned).unwrap_or(Value::Null),
        Value::Bytes(empty),
    ])
}

fn graph_projection_edge(
    id: &str,
    src: &str,
    dst: &str,
    kind: &str,
    taint: &str,
    created_at: u64,
    expires_at: Option<u64>,
) -> Value {
    let empty = cbor::dumps(&map(vec![])).unwrap();
    Value::Array(vec![
        Value::text(id),
        Value::text(src),
        Value::text(dst),
        Value::text(kind),
        Value::Float(0.5),
        Value::text(taint),
        Value::Unsigned(created_at),
        expires_at.map(Value::Unsigned).unwrap_or(Value::Null),
        Value::Bytes(empty),
    ])
}

fn chain_graph_events(entries: Vec<(&str, Value)>) -> Vec<ChainEvent> {
    let mut previous: Vec<u8> = Vec::new();
    let mut events = Vec::new();
    for (index, (kind, payload)) in entries.into_iter().enumerate() {
        let seq = index as u64 + 1;
        let envelope = Envelope::new(
            kind,
            payload,
            seq,
            &previous,
            vec![0x42; 16],
            1000 + seq,
            "default",
            Taint::Trusted,
            map(vec![]),
        )
        .unwrap();
        let event = ChainEvent::from_envelope(&envelope, &previous).unwrap();
        previous = event.hash.to_vec();
        events.push(event);
    }
    events
}

fn graph_thread_bundle(
    events: &[ChainEvent],
    nodes: Vec<Value>,
    edges: Vec<Value>,
    secret_included: bool,
) -> Vec<u8> {
    let head = events.last().map(|event| event.hash.to_vec()).unwrap_or_default();
    let event_values = events
        .iter()
        .map(|event| {
            Value::Array(vec![
                Value::Unsigned(event.seq),
                Value::Bytes(event.prev_hash.clone()),
                Value::Bytes(event.hash.to_vec()),
                Value::Bytes(event.cbor.clone()),
            ])
        })
        .collect();
    let bundle = map(vec![
        (Value::Unsigned(1), Value::text("cardinal-thread/1")),
        (Value::Unsigned(2), Value::Unsigned(1_766_000_000_000)),
        (Value::Unsigned(3), Value::Bytes(head)),
        (Value::Unsigned(4), Value::Unsigned(events.len() as u64)),
        (Value::Unsigned(5), Value::Array(event_values)),
        (Value::Unsigned(6), Value::Array(nodes)),
        (Value::Unsigned(7), Value::Array(edges)),
        (Value::Unsigned(8), Value::Array(vec![])),
        (Value::Unsigned(9), Value::Bool(secret_included)),
        (Value::Unsigned(10), Value::Unsigned(0)),
    ]);
    cbor::dumps(&bundle).unwrap()
}

#[test]
fn thread_bundle_replays_graph_projection_and_rejects_forgery() {
    let valid_events = chain_graph_events(vec![
        (
            "graph.node.upsert",
            graph_node_payload("n_one", "note", "One", "user", 100, None),
        ),
        (
            "graph.node.upsert",
            graph_node_payload("n_two", "evidence", "Temp", "untrusted", 100, Some(250)),
        ),
        (
            "graph.edge.upsert",
            graph_edge_payload("e_cross", "n_one", "n_two", "mentions", "untrusted", 100, None),
        ),
        (
            "graph.edge.upsert",
            graph_edge_payload("e_self", "n_one", "n_one", "supports", "user", 100, None),
        ),
        (
            "graph.node.forget",
            map(vec![
                (Value::Unsigned(1), Value::text("n_two")),
                (Value::Unsigned(2), Value::Bool(true)),
            ]),
        ),
    ]);
    let valid = graph_thread_bundle(
        &valid_events,
        vec![graph_projection_node("n_one", "note", "One", "user", 100, None)],
        vec![graph_projection_edge(
            "e_self", "n_one", "n_one", "supports", "user", 100, None,
        )],
        false,
    );
    let summary = verify_thread(&valid).unwrap();
    assert_eq!(summary.events, 5);
    assert_eq!(summary.nodes, 1);
    assert_eq!(summary.edges, 1);

    let forged_label = graph_thread_bundle(
        &valid_events,
        vec![graph_projection_node(
            "n_one", "note", "FORGED", "user", 100, None,
        )],
        vec![graph_projection_edge(
            "e_self", "n_one", "n_one", "supports", "user", 100, None,
        )],
        false,
    );
    assert!(verify_thread(&forged_label)
        .unwrap_err()
        .to_string()
        .contains("projections"));

    let stale_projection = graph_thread_bundle(
        &valid_events,
        vec![
            graph_projection_node("n_one", "note", "One", "user", 100, None),
            graph_projection_node("n_two", "evidence", "Temp", "untrusted", 100, Some(250)),
        ],
        vec![
            graph_projection_edge("e_cross", "n_one", "n_two", "mentions", "untrusted", 100, None),
            graph_projection_edge("e_self", "n_one", "n_one", "supports", "user", 100, None),
        ],
        false,
    );
    assert!(verify_thread(&stale_projection).is_err());

    let missing_edge = graph_thread_bundle(
        &valid_events,
        vec![graph_projection_node("n_one", "note", "One", "user", 100, None)],
        vec![],
        false,
    );
    assert!(verify_thread(&missing_edge)
        .unwrap_err()
        .to_string()
        .contains("projections"));
}

#[test]
fn thread_bundle_handles_non_cascade_forget_prune_and_redaction() {
    let isolated_forget = chain_graph_events(vec![
        (
            "graph.node.upsert",
            graph_node_payload("n_one", "note", "One", "user", 100, None),
        ),
        (
            "graph.node.upsert",
            graph_node_payload("n_two", "note", "Two", "user", 100, None),
        ),
        (
            "graph.edge.upsert",
            graph_edge_payload("e_self", "n_one", "n_one", "supports", "user", 100, None),
        ),
        (
            "graph.node.forget",
            map(vec![
                (Value::Unsigned(1), Value::text("n_two")),
                (Value::Unsigned(2), Value::Bool(false)),
            ]),
        ),
    ]);
    let raw = graph_thread_bundle(
        &isolated_forget,
        vec![graph_projection_node("n_one", "note", "One", "user", 100, None)],
        vec![graph_projection_edge(
            "e_self", "n_one", "n_one", "supports", "user", 100, None,
        )],
        false,
    );
    let summary = verify_thread(&raw).unwrap();
    assert_eq!(summary.nodes, 1);
    assert_eq!(summary.edges, 1);

    // A non-cascade forget leaves an incident edge in the log; redaction drops it
    // because its endpoint is gone, and a dangling projected edge is rejected.
    let dangling_forget = chain_graph_events(vec![
        (
            "graph.node.upsert",
            graph_node_payload("n_one", "note", "One", "user", 100, None),
        ),
        (
            "graph.node.upsert",
            graph_node_payload("n_two", "note", "Two", "user", 100, None),
        ),
        (
            "graph.edge.upsert",
            graph_edge_payload("e_cross", "n_one", "n_two", "mentions", "user", 100, None),
        ),
        (
            "graph.node.forget",
            map(vec![
                (Value::Unsigned(1), Value::text("n_two")),
                (Value::Unsigned(2), Value::Bool(false)),
            ]),
        ),
    ]);
    let valid_redacted = graph_thread_bundle(
        &dangling_forget,
        vec![graph_projection_node("n_one", "note", "One", "user", 100, None)],
        vec![],
        false,
    );
    assert!(verify_thread(&valid_redacted).is_ok());
    let forged_dangling = graph_thread_bundle(
        &dangling_forget,
        vec![graph_projection_node("n_one", "note", "One", "user", 100, None)],
        vec![graph_projection_edge(
            "e_cross", "n_one", "n_two", "mentions", "user", 100, None,
        )],
        false,
    );
    assert!(verify_thread(&forged_dangling).is_err());

    let pruned = chain_graph_events(vec![
        (
            "graph.node.upsert",
            graph_node_payload("n_one", "note", "One", "user", 100, None),
        ),
        (
            "graph.node.upsert",
            graph_node_payload("n_two", "evidence", "Temp", "untrusted", 100, Some(150)),
        ),
        (
            "graph.edge.upsert",
            graph_edge_payload("e_cross", "n_one", "n_two", "mentions", "untrusted", 100, None),
        ),
        (
            "graph.edge.upsert",
            graph_edge_payload("e_self", "n_one", "n_one", "supports", "user", 100, None),
        ),
        (
            "graph.prune",
            map(vec![(Value::Unsigned(1), Value::Unsigned(150))]),
        ),
    ]);
    let valid_pruned = graph_thread_bundle(
        &pruned,
        vec![graph_projection_node("n_one", "note", "One", "user", 100, None)],
        vec![graph_projection_edge(
            "e_self", "n_one", "n_one", "supports", "user", 100, None,
        )],
        false,
    );
    assert_eq!(verify_thread(&valid_pruned).unwrap().nodes, 1);
    let stale_pruned = graph_thread_bundle(
        &pruned,
        vec![
            graph_projection_node("n_one", "note", "One", "user", 100, None),
            graph_projection_node("n_two", "evidence", "Temp", "untrusted", 100, Some(150)),
        ],
        vec![
            graph_projection_edge("e_cross", "n_one", "n_two", "mentions", "untrusted", 100, None),
            graph_projection_edge("e_self", "n_one", "n_one", "supports", "user", 100, None),
        ],
        false,
    );
    assert!(verify_thread(&stale_pruned).is_err());

    let secret_events = chain_graph_events(vec![(
        "graph.node.upsert",
        graph_node_payload("n_secret", "note", "Secret", "secret", 100, None),
    )]);
    let secret_bundle = graph_thread_bundle(
        &secret_events,
        vec![graph_projection_node(
            "n_secret", "note", "Secret", "secret", 100, None,
        )],
        vec![],
        false,
    );
    assert!(verify_thread(&secret_bundle)
        .unwrap_err()
        .to_string()
        .contains("secret-tainted"));
}
