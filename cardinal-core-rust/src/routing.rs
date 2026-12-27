//! Deterministic, explainable routing policy shared with `cardinal_fabric.route_request`.
//!
//! The policy evaluates on-device catalog models and user-configured LAN/cloud providers
//! against explicit constraints (privacy, connectivity, task role, required capabilities,
//! available RAM and model override). Higher scores win; ties break by lane
//! (on-device < LAN < cloud) and then model name. The Rust implementation operates on caller
//! supplied specs so it has no Android or catalog dependencies.

use std::cmp::Ordering;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Task {
    Chat,
    Phone,
    Summary,
    Subagent,
    Embedding,
    Speech,
    Vision,
    Research,
}

impl Task {
    pub fn as_str(&self) -> &'static str {
        match self {
            Task::Chat => "chat",
            Task::Phone => "phone",
            Task::Summary => "summary",
            Task::Subagent => "subagent",
            Task::Embedding => "embedding",
            Task::Speech => "speech",
            Task::Vision => "vision",
            Task::Research => "research",
        }
    }

    pub fn parse(value: &str) -> Option<Self> {
        match value {
            "chat" => Some(Task::Chat),
            "phone" => Some(Task::Phone),
            "summary" => Some(Task::Summary),
            "subagent" => Some(Task::Subagent),
            "embedding" => Some(Task::Embedding),
            "speech" => Some(Task::Speech),
            "vision" => Some(Task::Vision),
            "research" => Some(Task::Research),
            _ => None,
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Capability {
    Tools,
    StructuredOutput,
    Vision,
    Multimodal,
    LongContext,
    Speech,
    Embedding,
}

impl Capability {
    pub fn as_str(&self) -> &'static str {
        match self {
            Capability::Tools => "tools",
            Capability::StructuredOutput => "structured_output",
            Capability::Vision => "vision",
            Capability::Multimodal => "multimodal",
            Capability::LongContext => "long_context",
            Capability::Speech => "speech",
            Capability::Embedding => "embedding",
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PrivacyMode {
    LocalOnly,
    AllowLan,
    AllowCloud,
}

impl PrivacyMode {
    pub fn as_str(&self) -> &'static str {
        match self {
            PrivacyMode::LocalOnly => "local_only",
            PrivacyMode::AllowLan => "allow_lan",
            PrivacyMode::AllowCloud => "allow_cloud",
        }
    }

    pub fn parse(value: &str) -> Option<Self> {
        match value {
            "local_only" => Some(PrivacyMode::LocalOnly),
            "allow_lan" => Some(PrivacyMode::AllowLan),
            "allow_cloud" => Some(PrivacyMode::AllowCloud),
            _ => None,
        }
    }

    pub fn rank(&self) -> u8 {
        match self {
            PrivacyMode::LocalOnly => 0,
            PrivacyMode::AllowLan => 1,
            PrivacyMode::AllowCloud => 2,
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Connectivity {
    Offline,
    Lan,
    Online,
}

impl Connectivity {
    pub fn as_str(&self) -> &'static str {
        match self {
            Connectivity::Offline => "offline",
            Connectivity::Lan => "lan",
            Connectivity::Online => "online",
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Lane {
    OnDevice,
    Lan,
    Cloud,
}

impl Lane {
    pub fn as_str(&self) -> &'static str {
        match self {
            Lane::OnDevice => "on_device",
            Lane::Lan => "lan",
            Lane::Cloud => "cloud",
        }
    }

    pub fn rank(&self) -> u8 {
        match self {
            Lane::OnDevice => 0,
            Lane::Lan => 1,
            Lane::Cloud => 2,
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum RoleFamily {
    Chat,
    Embedding,
    Speech,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ModelKind {
    Model,
    Embedding,
    SpeechRecognition,
}

#[derive(Debug, Clone, PartialEq)]
pub struct ModelSpec {
    pub model_id: String,
    pub runtime: String,
    pub kind: ModelKind,
    pub role_family: RoleFamily,
    pub minimum_available_ram_bytes: u64,
    pub license: String,
    pub capabilities: Vec<Capability>,
    pub supports_vision: bool,
    pub installed: bool,
    pub quantization: Option<String>,
}

impl ModelSpec {
    pub fn new(
        model_id: &str,
        runtime: &str,
        kind: ModelKind,
        role_family: RoleFamily,
        minimum_available_ram_bytes: u64,
        license: &str,
    ) -> Self {
        ModelSpec {
            model_id: model_id.to_string(),
            runtime: runtime.to_string(),
            kind,
            role_family,
            minimum_available_ram_bytes,
            license: license.to_string(),
            capabilities: Vec::new(),
            supports_vision: false,
            installed: false,
            quantization: None,
        }
    }

    pub fn with_capabilities(mut self, capabilities: &[Capability]) -> Self {
        self.capabilities = capabilities.to_vec();
        self
    }

    pub fn with_quantization(mut self, quantization: &str) -> Self {
        self.quantization = Some(quantization.to_string());
        self
    }

    pub fn with_installed(mut self, installed: bool) -> Self {
        self.installed = installed;
        self
    }

    pub fn with_vision(mut self, supports_vision: bool) -> Self {
        self.supports_vision = supports_vision;
        self
    }

    fn effective_capabilities(&self) -> Vec<Capability> {
        let mut caps = self.capabilities.clone();
        if self.supports_vision {
            if !caps.contains(&Capability::Vision) {
                caps.push(Capability::Vision);
            }
            if !caps.contains(&Capability::Multimodal) {
                caps.push(Capability::Multimodal);
            }
        }
        caps
    }
}

#[derive(Debug, Clone, PartialEq)]
pub struct ProviderConfig {
    pub id: String,
    pub kind: String,
    pub lane: Lane,
    pub endpoint: String,
    pub models: Vec<String>,
    pub capabilities: Vec<Capability>,
    pub api_key_ref: Option<String>,
    pub enabled: bool,
}

impl ProviderConfig {
    pub fn new(
        id: &str,
        kind: &str,
        lane: Lane,
        endpoint: &str,
        models: &[&str],
    ) -> Self {
        ProviderConfig {
            id: id.to_string(),
            kind: kind.to_string(),
            lane,
            endpoint: endpoint.to_string(),
            models: models.iter().map(|item| item.to_string()).collect(),
            capabilities: vec![Capability::Tools, Capability::StructuredOutput],
            api_key_ref: None,
            enabled: true,
        }
    }

    pub fn with_capabilities(mut self, capabilities: &[Capability]) -> Self {
        self.capabilities = capabilities.to_vec();
        self
    }

    pub fn with_key_ref(mut self, reference: &str) -> Self {
        self.api_key_ref = Some(reference.to_string());
        self
    }

    pub fn with_enabled(mut self, enabled: bool) -> Self {
        self.enabled = enabled;
        self
    }
}

#[derive(Debug, Clone, PartialEq)]
pub struct RouterConfig {
    pub privacy_mode: PrivacyMode,
    pub providers: Vec<ProviderConfig>,
    pub role_preferences: Vec<(Task, String)>,
}

impl Default for RouterConfig {
    fn default() -> Self {
        RouterConfig {
            privacy_mode: PrivacyMode::LocalOnly,
            providers: Vec::new(),
            role_preferences: Vec::new(),
        }
    }
}

impl RouterConfig {
    fn role_preference(&self, task: Task) -> Option<&str> {
        self.role_preferences
            .iter()
            .find(|(candidate, _)| *candidate == task)
            .map(|(_, value)| value.as_str())
    }
}

#[derive(Debug, Clone, PartialEq)]
pub struct RouteRequest {
    pub task: Task,
    pub prompt: String,
    pub sensitive: bool,
    pub requires: Vec<Capability>,
    pub privacy: Option<PrivacyMode>,
    pub connectivity: Connectivity,
    pub available_ram_bytes: Option<u64>,
    pub memory_reserve_bytes: u64,
    pub model_override: Option<String>,
    pub needs_tools: bool,
}

impl Default for RouteRequest {
    fn default() -> Self {
        RouteRequest {
            task: Task::Chat,
            prompt: String::new(),
            sensitive: false,
            requires: Vec::new(),
            privacy: None,
            connectivity: Connectivity::Online,
            available_ram_bytes: None,
            memory_reserve_bytes: 512 * 1024 * 1024,
            model_override: None,
            needs_tools: false,
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum RouteStatus {
    Selected,
    DownloadRequired,
    CapabilityMissing,
}

impl RouteStatus {
    pub fn as_str(&self) -> &'static str {
        match self {
            RouteStatus::Selected => "selected",
            RouteStatus::DownloadRequired => "download_required",
            RouteStatus::CapabilityMissing => "capability_missing",
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Reason {
    pub code: String,
    pub detail: String,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Rejection {
    pub model: String,
    pub lane: Lane,
    pub provider_id: String,
    pub reason: String,
}

#[derive(Debug, Clone, PartialEq)]
pub struct Constraints {
    pub privacy_mode: PrivacyMode,
    pub connectivity: Connectivity,
    pub sensitive: bool,
    pub requires: Vec<Capability>,
    pub available_ram_bytes: Option<u64>,
    pub memory_reserve_bytes: u64,
    pub model_override: Option<String>,
}

#[derive(Debug, Clone, PartialEq)]
pub struct Alternative {
    pub model: String,
    pub lane: Lane,
    pub provider_id: String,
    pub status: RouteStatus,
    pub score: f64,
}

#[derive(Debug, Clone, PartialEq)]
pub struct RouteDecision {
    pub status: RouteStatus,
    pub task: Task,
    pub lane: Option<Lane>,
    pub runtime: Option<String>,
    pub provider_id: Option<String>,
    pub model: Option<String>,
    pub endpoint: Option<String>,
    pub score: Option<f64>,
    pub constraints: Constraints,
    pub reasons: Vec<Reason>,
    pub alternatives: Vec<Alternative>,
    pub rejected: Vec<Rejection>,
}

#[derive(Debug, Clone)]
struct Candidate {
    model: String,
    lane: Lane,
    provider_id: String,
    runtime: String,
    endpoint: Option<String>,
    score: f64,
    status: RouteStatus,
}

fn reason(code: &str, detail: impl Into<String>) -> Reason {
    Reason { code: code.to_string(), detail: detail.into() }
}

fn is_word_byte(byte: u8) -> bool {
    byte.is_ascii_alphanumeric() || byte == b'_'
}

fn contains_phrase(text: &str, phrase: &str) -> bool {
    let hay = text.to_ascii_lowercase().into_bytes();
    let needle = phrase.to_ascii_lowercase().into_bytes();
    if needle.is_empty() || needle.len() > hay.len() {
        return false;
    }
    for index in 0..=(hay.len() - needle.len()) {
        if hay[index..index + needle.len()] == needle[..] {
            let before_ok = index == 0 || !is_word_byte(hay[index - 1]);
            let after = index + needle.len();
            let after_ok = after == hay.len() || !is_word_byte(hay[after]);
            if before_ok && after_ok {
                return true;
            }
        }
    }
    false
}

const SENSITIVE_PHRASES: &[&str] = &[
    "password",
    "passcode",
    "otp",
    "seed phrase",
    "private key",
    "ssn",
    "social security",
    "bank card",
    "credit card",
    "card number",
    "passport",
    "medical record",
];

fn prompt_is_sensitive(prompt: &str) -> bool {
    SENSITIVE_PHRASES
        .iter()
        .any(|phrase| contains_phrase(prompt, phrase))
}

fn missing_capabilities(
    required: &[Capability],
    available: &[Capability],
    task: Task,
    vision_supported: bool,
) -> Vec<String> {
    let mut missing: Vec<&'static str> = Vec::new();
    let has = |capability: Capability| {
        available.contains(&capability)
            || (capability == Capability::Vision && vision_supported)
    };
    for capability in required {
        if !has(*capability) {
            missing.push(capability.as_str());
        }
    }
    if task == Task::Vision && !has(Capability::Vision) {
        missing.push("vision");
    }
    missing.sort_unstable();
    missing.dedup();
    missing.into_iter().map(|item| item.to_string()).collect()
}

fn capabilities_match(required: &[Capability], available: &[Capability], task: Task) -> bool {
    missing_capabilities(required, available, task, false).is_empty()
}

/// Enforce the provider endpoint policy shared with `for Android/cardinal_fabric.py`.
///
/// Cloud lanes require HTTPS and must not target loopback/private/link-local networks or
/// internal-only hostnames. Loopback and unspecified endpoints are reserved for the app's
/// embedded runtime. Plain HTTP is accepted only for a private LAN IP address, and API
/// credential references are never accepted over plain HTTP.
pub fn check_provider_endpoint(
    lane: Lane,
    endpoint: &str,
    has_key_ref: bool,
) -> Result<(), &'static str> {
    if endpoint.len() > 512 {
        return Err("invalid_url");
    }
    let trimmed = endpoint.trim();
    if trimmed.is_empty() {
        return Err("invalid_url");
    }
    let (scheme, rest) = trimmed
        .split_once("://")
        .ok_or("invalid_url")?;
    let scheme = scheme.to_ascii_lowercase();
    if scheme != "http" && scheme != "https" {
        return Err("invalid_url");
    }
    if rest.contains('?') || rest.contains('#') {
        return Err("query_or_fragment");
    }
    let (authority, _path) = match rest.find('/') {
        Some(index) => (&rest[..index], &rest[index..]),
        None => (rest, ""),
    };
    if authority.is_empty() || authority.contains('@') {
        return Err("credentials_in_endpoint");
    }
    let valid_port = |port: &str| {
        !port.is_empty()
            && port.bytes().all(|byte| byte.is_ascii_digit())
            && port.parse::<u32>().map(|value| value <= 65535).unwrap_or(false)
    };
    let (host_raw, port_ok) = if let Some(after_open) = authority.strip_prefix('[') {
        let (inside, after_close) = after_open
            .split_once(']')
            .ok_or("invalid_url")?;
        let port_ok = match after_close {
            "" => true,
            _ => match after_close.strip_prefix(':') {
                Some(port) => valid_port(port),
                None => false,
            },
        };
        (inside.to_string(), port_ok)
    } else {
        let mut parts = authority.splitn(2, ':');
        let host = parts.next().unwrap_or("");
        let port_ok = match parts.next() {
            None => true,
            Some(port) => valid_port(port),
        };
        if host.contains(':') {
            (String::new(), false)
        } else {
            (host.to_string(), port_ok)
        }
    };
    if host_raw.is_empty() || !port_ok {
        return Err("invalid_url");
    }
    let host = host_raw.trim_end_matches('.').to_ascii_lowercase();
    if host.is_empty() || host == "localhost" || host.ends_with(".localhost") {
        return Err("loopback_endpoint");
    }
    let ip: Option<std::net::IpAddr> = if host_raw.contains(':') {
        Some(std::net::IpAddr::V6(host.parse().map_err(|_| "invalid_url")?))
    } else if host_raw.bytes().all(|byte| byte.is_ascii_digit() || byte == b'.') && host_raw.contains('.') {
        Some(std::net::IpAddr::V4(host.parse().map_err(|_| "invalid_url")?))
    } else {
        None
    };
    if let Some(address) = ip {
        let mapped = match address {
            std::net::IpAddr::V6(v6) => v6.to_ipv4_mapped().map(std::net::IpAddr::V4),
            _ => None,
        };
        let address = mapped.unwrap_or(address);
        let loopback = address.is_loopback();
        let unspecified = address.is_unspecified();
        let link_local = match address {
            std::net::IpAddr::V4(v4) => v4.is_link_local(),
            std::net::IpAddr::V6(v6) => {
                let segments = v6.segments();
                (segments[0] & 0xffc0) == 0xfe80
            }
        };
        let multicast = address.is_multicast();
        if loopback || unspecified || link_local || multicast {
            return Err("loopback_endpoint");
        }
        let private = match address {
            std::net::IpAddr::V4(v4) => {
                let octets = v4.octets();
                octets[0] == 10
                    || (octets[0] == 172 && (16..=31).contains(&octets[1]))
                    || (octets[0] == 192 && octets[1] == 168)
            }
            std::net::IpAddr::V6(v6) => (v6.segments()[0] & 0xfe00) == 0xfc00,
        };
        if private && lane != Lane::Lan {
            return Err("private_cloud_endpoint");
        }
        if lane == Lane::Lan && scheme == "http" && !private {
            return Err("insecure_lan_endpoint");
        }
    } else {
        if lane == Lane::Cloud && (host.ends_with(".local") || host.ends_with(".internal")) {
            return Err("local_cloud_endpoint");
        }
        if lane == Lane::Lan && scheme == "http" {
            return Err("insecure_lan_endpoint");
        }
    }
    if lane == Lane::Cloud && scheme != "https" {
        return Err("cloud_requires_https");
    }
    if has_key_ref && scheme == "http" {
        return Err("credentials_over_http");
    }
    Ok(())
}

/// Evaluate the routing policy deterministically and explain the outcome.
pub fn route(
    request: &RouteRequest,
    config: &RouterConfig,
    models: &[ModelSpec],
) -> RouteDecision {
    let mut requires = request.requires.clone();
    if request.needs_tools && !requires.contains(&Capability::Tools) {
        requires.push(Capability::Tools);
    }
    requires.sort_by_key(|capability| capability.as_str());
    requires.dedup();

    let sensitive = request.sensitive || prompt_is_sensitive(&request.prompt);
    let mut privacy_mode = config.privacy_mode;
    if let Some(requested) = request.privacy {
        if requested.rank() < privacy_mode.rank() {
            privacy_mode = requested;
        }
    }
    if sensitive {
        privacy_mode = PrivacyMode::LocalOnly;
    }

    let mut reasons: Vec<Reason> = vec![
        reason("task", request.task.as_str()),
        reason("privacy_mode", privacy_mode.as_str()),
        reason("connectivity", request.connectivity.as_str()),
    ];
    if sensitive {
        reasons.push(reason(
            "sensitive_input",
            "hard constraint inferred from the request",
        ));
    }
    if request.needs_tools {
        reasons.push(reason(
            "tools_requested",
            "hard constraint inferred from the request",
        ));
    }

    let mut usable: Vec<Candidate> = Vec::new();
    let mut rejected: Vec<Rejection> = Vec::new();
    let reject = |candidate: &Candidate, reason_code: String, rejected: &mut Vec<Rejection>| {
        rejected.push(Rejection {
            model: candidate.model.clone(),
            lane: candidate.lane,
            provider_id: candidate.provider_id.clone(),
            reason: reason_code,
        });
    };

    const CHAT_FAMILIES: &[RoleFamily] = &[RoleFamily::Chat];
    const EMBEDDING_FAMILIES: &[RoleFamily] = &[RoleFamily::Embedding];
    const SPEECH_FAMILIES: &[RoleFamily] = &[RoleFamily::Speech];
    let compatible: &[RoleFamily] = match request.task {
        Task::Embedding => EMBEDDING_FAMILIES,
        Task::Speech => SPEECH_FAMILIES,
        _ => CHAT_FAMILIES,
    };

    // ---- on-device lane
    for model in models {
        let capabilities = model.effective_capabilities();
        let mut candidate = Candidate {
            model: model.model_id.clone(),
            lane: Lane::OnDevice,
            provider_id: "on-device".to_string(),
            runtime: model.runtime.clone(),
            endpoint: None,
            score: 0.0,
            status: if model.installed {
                RouteStatus::Selected
            } else {
                RouteStatus::DownloadRequired
            },
        };
        if !compatible.contains(&model.role_family) {
            reject(&candidate, "role_mismatch".to_string(), &mut rejected);
            continue;
        }
        if let Some(overridden) = &request.model_override {
            let qualified = format!("on-device/{}", model.model_id);
            if overridden != &model.model_id && overridden != &qualified {
                reject(&candidate, "model_override_mismatch".to_string(), &mut rejected);
                continue;
            }
        }
        let missing = missing_capabilities(
            &requires,
            &capabilities,
            request.task,
            model.supports_vision,
        );
        if !missing.is_empty() {
            reject(
                &candidate,
                format!("missing_capabilities:{}", missing.join(",")),
                &mut rejected,
            );
            continue;
        }
        if let Some(available_ram) = request.available_ram_bytes {
            let allowed = available_ram.saturating_sub(request.memory_reserve_bytes);
            if model.minimum_available_ram_bytes > allowed {
                reject(
                    &candidate,
                    format!(
                        "needs_{}_bytes_available_{}_reserve_{}",
                        model.minimum_available_ram_bytes, available_ram, request.memory_reserve_bytes
                    ),
                    &mut rejected,
                );
                continue;
            }
        }
        let mut score = 10.0;
        if model.installed {
            score += 100.0;
        }
        let memory_gb = model.minimum_available_ram_bytes as f64 / (1024.0 * 1024.0 * 1024.0);
        match request.task {
            Task::Phone | Task::Summary => score -= memory_gb * 4.0,
            Task::Vision => score += memory_gb * 3.0,
            _ => score += memory_gb * 2.0,
        }
        if model.quantization.as_deref() == Some("Q4_K_M") {
            score += 0.5;
        }
        if requires.contains(&Capability::Vision) && model.supports_vision {
            score += 2.0;
        }
        if let Some(preference) = config.role_preference(request.task) {
            let qualified = format!("on-device/{}", model.model_id);
            if preference == model.model_id || preference == qualified {
                score += 40.0;
                reasons.push(reason(
                    "role_preference",
                    format!("{} prefers {}", request.task.as_str(), model.model_id),
                ));
            }
        }
        candidate.score = score;
        usable.push(candidate);
    }

    // ---- remote lanes (embedding and speech stay on-device in 1.0)
    for provider in &config.providers {
        let base = Candidate {
            model: "*".to_string(),
            lane: provider.lane,
            provider_id: provider.id.clone(),
            runtime: "openai-compatible".to_string(),
            endpoint: Some(provider.endpoint.clone()),
            score: 0.0,
            status: RouteStatus::Selected,
        };
        if request.task == Task::Embedding || request.task == Task::Speech {
            continue;
        }
        if !provider.enabled {
            reject(&base, "provider_disabled".to_string(), &mut rejected);
            continue;
        }
        if let Err(code) = check_provider_endpoint(
            provider.lane,
            &provider.endpoint,
            provider.api_key_ref.as_deref().map(|value| !value.is_empty()).unwrap_or(false),
        ) {
            reject(&base, format!("invalid_endpoint:{code}"), &mut rejected);
            continue;
        }
        if provider.lane == Lane::Lan && privacy_mode == PrivacyMode::LocalOnly {
            reject(&base, "privacy_local_only".to_string(), &mut rejected);
            continue;
        }
        if provider.lane == Lane::Cloud && privacy_mode != PrivacyMode::AllowCloud {
            reject(&base, "cloud_not_enabled".to_string(), &mut rejected);
            continue;
        }
        if request.connectivity == Connectivity::Offline {
            reject(&base, "offline".to_string(), &mut rejected);
            continue;
        }
        if provider.lane == Lane::Cloud && request.connectivity == Connectivity::Lan {
            reject(&base, "lan_only_connectivity".to_string(), &mut rejected);
            continue;
        }
        if provider.lane == Lane::Cloud
            && provider.api_key_ref.as_deref().map(str::is_empty).unwrap_or(true)
        {
            reject(&base, "missing_credentials".to_string(), &mut rejected);
            continue;
        }
        if !capabilities_match(&requires, &provider.capabilities, request.task) {
            let missing = missing_capabilities(
                &requires,
                &provider.capabilities,
                request.task,
                false,
            );
            reject(
                &base,
                format!("missing_capabilities:{}", missing.join(",")),
                &mut rejected,
            );
            continue;
        }
        for model_name in &provider.models {
            let mut candidate = Candidate {
                model: model_name.clone(),
                lane: provider.lane,
                provider_id: provider.id.clone(),
                runtime: "openai-compatible".to_string(),
                endpoint: Some(provider.endpoint.clone()),
                score: 0.0,
                status: RouteStatus::Selected,
            };
            let qualified = format!("{}/{}", provider.id, model_name);
            if let Some(overridden) = &request.model_override {
                if overridden != &qualified && overridden != model_name {
                    reject(&candidate, "model_override_mismatch".to_string(), &mut rejected);
                    continue;
                }
            }
            let mut score = 40.0;
            if provider.lane == Lane::Lan {
                score += 15.0;
            }
            if let Some(preference) = config.role_preference(request.task) {
                if preference == qualified || preference == model_name {
                    score += 40.0;
                    reasons.push(reason(
                        "role_preference",
                        format!("{} prefers {}", request.task.as_str(), qualified),
                    ));
                }
            }
            candidate.score = score;
            usable.push(candidate);
        }
    }

    usable.sort_by(|left, right| {
        right
            .score
            .partial_cmp(&left.score)
            .unwrap_or(Ordering::Equal)
            .then_with(|| left.lane.rank().cmp(&right.lane.rank()))
            .then_with(|| left.model.cmp(&right.model))
    });
    let chosen_index = usable
        .iter()
        .position(|candidate| candidate.status == RouteStatus::Selected)
        .or(if usable.is_empty() { None } else { Some(0) });
    let chosen = chosen_index.map(|index| usable[index].clone());

    let status = match &chosen {
        Some(candidate) if candidate.status == RouteStatus::Selected => RouteStatus::Selected,
        Some(_) => RouteStatus::DownloadRequired,
        None => RouteStatus::CapabilityMissing,
    };
    if let Some(candidate) = &chosen {
        if status == RouteStatus::Selected {
            reasons.push(reason(
                "chosen",
                format!(
                    "{}/{} score={} lane={}",
                    candidate.provider_id,
                    candidate.model,
                    candidate.score,
                    candidate.lane.as_str()
                ),
            ));
        } else if status == RouteStatus::DownloadRequired {
            reasons.push(reason(
                "download_required",
                format!(
                    "{} is the best fit but is not installed yet",
                    candidate.model
                ),
            ));
        }
    } else {
        reasons.push(reason(
            "capability_missing",
            "no model or provider satisfies the privacy, connectivity and capability constraints",
        ));
    }

    let alternatives = usable
        .iter()
        .take(6)
        .map(|candidate| Alternative {
            model: candidate.model.clone(),
            lane: candidate.lane,
            provider_id: candidate.provider_id.clone(),
            status: candidate.status,
            score: candidate.score,
        })
        .collect();
    rejected.truncate(20);

    let (lane, runtime, provider_id, model, endpoint, score) = match &chosen {
        Some(candidate) => (
            Some(candidate.lane),
            Some(candidate.runtime.clone()),
            Some(candidate.provider_id.clone()),
            Some(candidate.model.clone()),
            candidate.endpoint.clone(),
            Some(candidate.score),
        ),
        None => (None, None, None, None, None, None),
    };

    RouteDecision {
        status,
        task: request.task,
        lane,
        runtime,
        provider_id,
        model,
        endpoint,
        score,
        constraints: Constraints {
            privacy_mode,
            connectivity: request.connectivity,
            sensitive,
            requires,
            available_ram_bytes: request.available_ram_bytes,
            memory_reserve_bytes: request.memory_reserve_bytes,
            model_override: request.model_override.clone(),
        },
        reasons,
        alternatives,
        rejected,
    }
}
