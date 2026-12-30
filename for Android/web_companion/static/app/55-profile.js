  // ---- Profile module: local-first identity, avatar, preferences and privacy -------------------
  // Backed by /mobile/profiles* (mobile_profile.py). Profiles stay in the app's private data dir;
  // the profile text reaches a model only when "include in conversations" is on and local-only is
  // off. The active profile name/avatar shows on the menu entry so switching is always visible.
  const userProfilePresets = ["teal", "blue", "violet", "amber", "rose", "ocean", "forest"];
  const userProfilePresetLabels = {
    teal: () => t("青绿"), blue: () => t("蓝"), violet: () => t("紫"), amber: () => t("琥珀"),
    rose: () => t("玫红"), ocean: () => t("海洋"), forest: () => t("森林"),
  };
  const userProfilePresetColors = {
    teal: "#0f766e", blue: "#2563eb", violet: "#7c3aed", amber: "#d97706",
    rose: "#e11d48", ocean: "#0891b2", forest: "#15803d",
  };
  let userProfiles = null;
  let userProfileDraftAvatar = { kind: "initials", preset: "teal", image: "", thumb: "", asset: "", thumb_asset: "", has_image: false };
  let userProfileCrop = null;
  let userProfileBusy = false;
  let assistantProfileBusy = false;
  let assistantIdentitySnapshot = null;
  let assistantDraftAvatar = { kind: "preset", preset: "teal", image: "", thumb: "", asset: "", thumb_asset: "", has_image: false };
  const generatedAvatarCache = new Map();
  const fullAvatarCache = new Map();
  const fullAvatarLoading = new Set();
  const presenceStates = ["auto", "available", "busy", "away", "focus", "offline"];
  const presenceLabels = {
    auto: () => t("自动"), available: () => t("在线"), busy: () => t("忙碌"),
    away: () => t("离开"), focus: () => t("专注"), offline: () => t("离线"),
  };

  function validDataImage(value) {
    return typeof value === "string" && value.startsWith("data:image/") ? value : "";
  }

  function userProfileInitials(name) {
    const text = String(name || "").trim();
    if (!text) return "?";
    const parts = text.split(/\s+/).filter(Boolean);
    if (parts.length > 1) return ((parts[0][0] || "") + (parts[parts.length - 1][0] || "")).toUpperCase();
    const letters = /^[A-Za-z0-9]/.test(text) ? text.slice(0, 2).toUpperCase() : text.slice(0, 1);
    return letters || "?";
  }

  /** Deterministic, locally generated default avatar (never fetched, never uploaded). */
  function generatedAvatarUrl(name, preset) {
    const initials = userProfileInitials(name);
    const key = `${preset}:${initials}`;
    if (generatedAvatarCache.has(key)) return generatedAvatarCache.get(key);
    const base = userProfilePresetColors[preset] || userProfilePresetColors.teal;
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 96 96">`
      + `<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="${base}"/><stop offset="1" stop-color="#0b1220"/></linearGradient></defs>`
      + `<rect width="96" height="96" rx="24" fill="url(#g)"/>`
      + `<circle cx="76" cy="20" r="26" fill="rgba(255,255,255,.16)"/><circle cx="16" cy="84" r="22" fill="rgba(255,255,255,.10)"/>`
      + `<text x="48" y="58" text-anchor="middle" font-family="system-ui,-apple-system,sans-serif" font-size="34" font-weight="650" fill="#fff">${initials.replace(/[<&>]/g, "")}</text></svg>`;
    const url = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
    generatedAvatarCache.set(key, url);
    return url;
  }

  function cleanAvatarDraft(avatar) {
    const value = avatar && typeof avatar === "object" ? avatar : {};
    const kind = ["initials", "preset", "image"].includes(value.kind) ? value.kind : "initials";
    const preset = userProfilePresets.includes(value.preset) ? value.preset : "teal";
    const image = validDataImage(value.image);
    const thumb = validDataImage(value.thumb);
    const asset = typeof value.asset === "string" ? value.asset : "";
    const thumb_asset = typeof value.thumb_asset === "string" ? value.thumb_asset : "";
    const hasImage = !!(image || thumb || asset || thumb_asset || value.has_image);
    return {
      kind: kind === "image" && hasImage ? "image" : (kind === "image" ? "initials" : kind),
      preset, image, thumb, asset, thumb_asset, has_image: hasImage,
    };
  }

  function userProfileAdoptAvatar(avatar) {
    userProfileDraftAvatar = cleanAvatarDraft(avatar);
  }

  function userProfileAdoptAvatarTo(target, avatar) {
    const draft = cleanAvatarDraft(avatar);
    if (target === "assistant") assistantDraftAvatar = draft;
    else userProfileDraftAvatar = draft;
  }

  async function fetchFullAvatar(profileId, asset) {
    if (!profileId || (asset && fullAvatarCache.has(asset))) return asset ? fullAvatarCache.get(asset) : "";
    const key = profileId === "assistant" ? "assistant" : profileId;
    if (fullAvatarLoading.has(key)) return "";
    fullAvatarLoading.add(key);
    try {
      const response = await fetch(`/mobile/profiles/avatar?id=${encodeURIComponent(profileId)}&size=full`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!response.ok) return "";
      const data = await response.json();
      const dataUrl = validDataImage(data?.data_url);
      if (!dataUrl) return "";
      fullAvatarCache.set(asset || key, dataUrl);
      fullAvatarCache.set(key, dataUrl);
      return dataUrl;
    } catch { return ""; }
    finally { fullAvatarLoading.delete(key); }
  }

  /** Paint an avatar from its local thumbnail or full asset; generated defaults need no network. */
  function renderUserProfileAvatar(node, avatar, name, options = {}) {
    if (!node) return;
    const value = avatar || userProfileDraftAvatar;
    const preset = userProfilePresets.includes(value.preset) ? value.preset : "teal";
    const small = options.small === true;
    node.dataset.preset = preset;
    node.style.background = userProfilePresetColors[preset] || userProfilePresetColors.teal;
    node.replaceChildren();
    const boundary = fullAvatarCache.get(value.asset) || fullAvatarCache.get(options.profileId || "");
    const preferred = small
      ? (validDataImage(value.thumb) || validDataImage(value.image) || boundary || "")
      : (validDataImage(value.image) || boundary || validDataImage(value.thumb) || "");
    if (value.kind === "image" && preferred) {
      const image = document.createElement("img");
      image.src = preferred;
      image.alt = "";
      image.decoding = "async";
      image.draggable = false;
      node.appendChild(image);
      node.classList.add("has-image");
      return;
    }
    node.classList.remove("has-image");
    if (value.kind === "image" && (value.asset || value.thumb_asset) && options.profileId) {
      // The big asset is fetched on demand; the generated initials show meanwhile.
      const span = document.createElement("span");
      span.textContent = userProfileInitials(name);
      node.appendChild(span);
      const asset = value.asset || value.thumb_asset;
      if (!fullAvatarLoading.has(options.profileId)) {
        void fetchFullAvatar(options.profileId, asset).then((url) => {
          if (url && node.isConnected) renderUserProfileAvatar(node, value, name, options);
        });
      }
      return;
    }
    if (value.kind === "preset") {
      const span = document.createElement("span");
      span.textContent = userProfileInitials(name);
      node.appendChild(span);
    } else {
      const image = document.createElement("img");
      image.src = generatedAvatarUrl(name, preset);
      image.alt = "";
      image.draggable = false;
      node.appendChild(image);
    }
  }

  function presenceLabel(state, message = "") {
    const label = (presenceLabels[state] || presenceLabels.auto)();
    return message ? `${label} · ${message}` : label;
  }

  function renderPresenceDot(node, state, message = "") {
    if (!node) return;
    const value = presenceStates.includes(state) ? state : "auto";
    node.dataset.presence = value;
    node.title = presenceLabel(value, message);
    node.setAttribute("aria-label", t("状态：{0}", presenceLabel(value, message)));
  }

  function renderPresenceOptions() {
    for (const select of [$("userProfilePresence"), $("assistantPresence")]) {
      if (!select || select.options.length) continue;
      for (const state of presenceStates) {
        const option = document.createElement("option");
        option.value = state;
        option.textContent = (presenceLabels[state] || presenceLabels.auto)();
        select.append(option);
      }
    }
  }

  function activeUserProfile() {
    if (!userProfiles) return null;
    return userProfiles.active || (userProfiles.profiles || []).find(item => item.id === userProfiles.active_id) || (userProfiles.profiles || [])[0] || null;
  }

  function renderUserProfilePresets() {
    const container = elements.userProfilePresets;
    if (!container) return;
    container.replaceChildren();
    for (const preset of userProfilePresets) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "user-profile-preset";
      button.dataset.preset = preset;
      button.style.background = userProfilePresetColors[preset];
      button.setAttribute("role", "radio");
      button.setAttribute("aria-checked", String(userProfileDraftAvatar.preset === preset && userProfileDraftAvatar.kind !== "image"));
      button.title = userProfilePresetLabels[preset]();
      button.setAttribute("aria-label", t("头像底色：{0}", userProfilePresetLabels[preset]()));
      button.addEventListener("click", () => {
        const keepsImage = userProfileDraftAvatar.kind === "image"
          && !!(userProfileDraftAvatar.image || userProfileDraftAvatar.thumb || userProfileDraftAvatar.asset || userProfileDraftAvatar.thumb_asset);
        userProfileDraftAvatar = {
          ...userProfileDraftAvatar,
          kind: keepsImage ? "image" : "preset",
          preset,
        };
        if (elements.userProfileCropPanel) elements.userProfileCropPanel.hidden = true;
        renderUserProfilePresets();
        renderUserProfileAvatar(elements.userProfileAvatarPreview, userProfileDraftAvatar, elements.userProfileDisplayName.value || elements.userProfileName.value);
      });
      container.appendChild(button);
    }
  }

  function renderUserProfileSwitcher(snapshot) {
    const container = elements.userProfileSwitcher;
    if (!container) return;
    const profiles = Array.isArray(snapshot?.profiles) ? snapshot.profiles : [];
    container.replaceChildren();
    container.hidden = profiles.length <= 1;
    for (const profile of profiles) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "user-profile-choice";
      button.dataset.profileId = profile.id;
      button.setAttribute("role", "radio");
      button.setAttribute("aria-checked", String(profile.id === snapshot.active_id));
      if (profile.id === snapshot.active_id) button.setAttribute("aria-current", "true");
      const avatar = document.createElement("span");
      avatar.className = "user-profile-avatar user-profile-avatar-small";
      renderUserProfileAvatar(avatar, profile.avatar, profile.display_name || profile.name, { small: true, profileId: profile.id });
      const label = document.createElement("span");
      const name = document.createElement("strong");
      const meta = document.createElement("small");
      name.textContent = profile.display_name || profile.name;
      meta.textContent = profile.name;
      label.append(name, meta);
      button.append(avatar, label);
      button.disabled = userProfileBusy;
      button.addEventListener("click", () => switchUserProfile(profile.id));
      container.appendChild(button);
    }
  }

  function renderAssistantAvatarPreview() {
    const preview = $("assistantAvatarPreview");
    if (!preview) return;
    const name = $("assistantName")?.value.trim() || assistantIdentitySnapshot?.name || "Cardinal";
    renderUserProfileAvatar(preview, assistantDraftAvatar, name, { profileId: "assistant" });
  }

  function renderAssistantIdentity(snapshot) {
    const assistant = snapshot?.assistant || { name: "Cardinal", role: "", avatar: { kind: "preset", preset: "teal" }, presence: "auto" };
    assistantIdentitySnapshot = assistant;
    const name = assistant.name || "Cardinal";
    const avatar = assistant.avatar || {};
    userProfileAdoptAvatarTo("assistant", avatar);
    renderAssistantAvatarPreview();
    if ($("assistantName")) $("assistantName").value = name;
    if ($("assistantRole")) $("assistantRole").value = assistant.role || "";
    if ($("assistantPresence")) $("assistantPresence").value = presenceStates.includes(assistant.presence) ? assistant.presence : "auto";
    if ($("assistantAvatarPreset")) $("assistantAvatarPreset").value = userProfilePresets.includes(avatar.preset) ? avatar.preset : "teal";
    const presence = assistant.presence || "auto";
    const assistantPresence = $("assistantPresenceCard");
    if (assistantPresence) {
      assistantPresence.textContent = t("AI 状态：{0}", presenceLabel(presence));
      renderPresenceDot($("assistantPresenceDot"), presence);
    }
    document.documentElement.dataset.assistantPresence = presence;
    syncStudioPresence();
  }

  function renderUserProfile(snapshot, { resetForm = true } = {}) {
    userProfiles = snapshot;
    const active = activeUserProfile();
    if (!active) return;
    renderPresenceOptions();
    if (resetForm) userProfileAdoptAvatar(active.avatar);
    const shownName = active.display_name || active.name;
    if (elements.userProfileActiveName) elements.userProfileActiveName.textContent = shownName;
    if (elements.userProfileActiveMeta) {
      const privacy = active.privacy || {};
      const privacyLabel = privacy.include_in_prompts && !privacy.local_only ? t("会随对话发送") : t("仅保存在本机");
      const presence = active.presence || { state: "auto", message: "" };
      elements.userProfileActiveMeta.textContent = [presenceLabel(presence.state, presence.message), active.role, privacyLabel].filter(Boolean).join(t(" · "));
    }
    if (elements.menuProfileSummary) elements.menuProfileSummary.textContent = shownName;
    renderPresenceDot($("userProfilePresenceDot"), active.presence?.state, active.presence?.message);
    renderPresenceDot($("headerPresenceDot"), active.presence?.state, active.presence?.message);
    renderUserProfileSwitcher(snapshot);
    renderUserProfilePresets();
    renderAssistantIdentity(snapshot);
    if (resetForm) {
      elements.userProfileName.value = active.name || "";
      elements.userProfileDisplayName.value = active.display_name || "";
      elements.userProfileRole.value = active.role || "";
      elements.userProfileBio.value = active.bio || "";
      if ($("userProfilePresence")) $("userProfilePresence").value = presenceStates.includes(active.presence?.state) ? active.presence.state : "auto";
      if ($("userProfilePresenceMessage")) $("userProfilePresenceMessage").value = active.presence?.message || "";
      const preferences = active.preferences || {};
      const privacy = active.privacy || {};
      elements.userProfileStyle.value = ["balanced", "concise", "detailed"].includes(preferences.response_style) ? preferences.response_style : "balanced";
      elements.userProfileTone.value = ["neutral", "friendly", "formal"].includes(preferences.tone) ? preferences.tone : "neutral";
      elements.userProfileLanguage.value = ["auto", "en", "zh", "zh-Hant", "ja", "ko"].includes(preferences.language) ? preferences.language : "auto";
      elements.userProfileAskBeforeActions.checked = preferences.ask_before_actions !== false;
      elements.userProfileIncludeInPrompts.checked = privacy.include_in_prompts === true && privacy.local_only !== true;
      elements.userProfileLocalOnly.checked = privacy.local_only === true;
      elements.userProfileScopedMemory.checked = privacy.profile_scoped_memory !== false;
      if (elements.userProfileCropPanel) elements.userProfileCropPanel.hidden = true;
      if (elements.userProfileAvatarInput) elements.userProfileAvatarInput.value = "";
    }
    renderUserProfileAvatar(elements.userProfileAvatarPreview, userProfileDraftAvatar, shownName, { profileId: active.id });
    renderHeaderIdentity(snapshot);
    window.dispatchEvent(new CustomEvent("agent-identity-changed", { detail: { snapshot } }));
    syncUserProfileControls();
  }

  /** Keep the header identity, quick viewer and studio presence in step with profile changes. */
  function renderHeaderIdentity(snapshot = userProfiles) {
    const active = activeUserProfileFrom(snapshot);
    if (!active) return;
    const shownName = active.display_name || active.name;
    const avatar = $("headerIdentityAvatar");
    renderUserProfileAvatar(avatar, active.avatar, shownName, { small: true, profileId: active.id });
    const button = $("btnIdentity");
    if (button) {
      const label = t("个人资料与状态：{0}（{1}）", shownName, presenceLabel(active.presence?.state || "auto", active.presence?.message || ""));
      button.title = label;
      button.setAttribute("aria-label", label);
    }
    renderPresenceDot($("headerPresenceDot"), active.presence?.state, active.presence?.message);
    if (typeof syncIdentityViewer === "function") syncIdentityViewer(snapshot);
    if (typeof syncStudioPresence === "function") syncStudioPresence();
  }

  function syncUserProfileControls() {
    const profiles = userProfiles?.profiles || [];
    const localOnly = !!elements.userProfileLocalOnly?.checked;
    if (elements.userProfileIncludeInPrompts) {
      if (localOnly) elements.userProfileIncludeInPrompts.checked = false;
      elements.userProfileIncludeInPrompts.disabled = userProfileBusy || localOnly;
    }
    if (elements.btnUserProfileSave) elements.btnUserProfileSave.disabled = userProfileBusy || !userProfiles;
    if (elements.btnUserProfileNew) elements.btnUserProfileNew.disabled = userProfileBusy || !userProfiles;
    if (elements.btnUserProfileDelete) elements.btnUserProfileDelete.disabled = userProfileBusy || !userProfiles || profiles.length <= 1;
    if (elements.btnUserProfileSwitch) {
      elements.btnUserProfileSwitch.disabled = userProfileBusy || profiles.length <= 1;
      elements.btnUserProfileSwitch.hidden = profiles.length <= 1;
    }
  }

  async function loadUserProfiles() {
    try {
      const snapshot = await apiJson("/mobile/profiles");
      if (disposed) return;
      const active = activeUserProfileFrom(snapshot);
      if (settingsPage === "profile") renderUserProfile(snapshot, { resetForm: true });
      else {
        userProfiles = snapshot;
        if (active) {
          if (elements.menuProfileSummary) elements.menuProfileSummary.textContent = active.display_name || active.name;
          renderUserProfileSwitcher(snapshot);
          renderPresenceOptions();
          renderPresenceDot($("userProfilePresenceDot"), active.presence?.state, active.presence?.message);
          renderAssistantIdentity(snapshot);
          renderHeaderIdentity(snapshot);
          if (typeof renderPersonalSuggestions === "function") renderPersonalSuggestions();
        }
      }
      if (settingsPage === "profile") pageStatus(elements.userProfileStatus, "");
    } catch (error) {
      if (disposed || settingsPage !== "profile") return;
      pageStatus(elements.userProfileStatus, t("读取个人资料失败: {0}", error.message), true);
    }
  }

  function activeUserProfileFrom(snapshot) {
    return snapshot?.active || (snapshot?.profiles || []).find(item => item.id === snapshot.active_id) || (snapshot?.profiles || [])[0] || null;
  }

  async function switchUserProfile(profileId) {
    if (userProfileBusy || !profileId || !userProfiles) return;
    if (profileId === userProfiles.active_id) { renderUserProfile(userProfiles, { resetForm: true }); return; }
    userProfileBusy = true;
    syncUserProfileControls();
    try {
      const snapshot = await apiJson("/mobile/profiles/active", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id: profileId }) });
      if (disposed) return;
      renderUserProfile(snapshot, { resetForm: true });
      pageStatus(elements.userProfileStatus, t("已切换资料"));
      haptic(16);
    } catch (error) {
      if (!disposed) pageStatus(elements.userProfileStatus, t("切换资料失败: {0}", error.message), true);
    } finally {
      userProfileBusy = false;
      if (!disposed) syncUserProfileControls();
    }
  }

  async function saveUserProfile(event) {
    event?.preventDefault();
    if (userProfileBusy || !userProfiles) return;
    const active = activeUserProfile();
    if (!active) return;
    const name = elements.userProfileName.value.trim();
    if (!name) { pageStatus(elements.userProfileStatus, t("资料名称不能为空"), true); return; }
    const localOnly = elements.userProfileLocalOnly.checked;
    const payload = {
      id: active.id,
      name,
      display_name: elements.userProfileDisplayName.value.trim(),
      role: elements.userProfileRole.value.trim(),
      bio: elements.userProfileBio.value.trim(),
      avatar: userProfileDraftAvatar,
      presence: {
        state: presenceStates.includes($("userProfilePresence")?.value) ? $("userProfilePresence").value : "auto",
        message: ($("userProfilePresenceMessage")?.value || "").trim().slice(0, 80),
      },
      preferences: {
        response_style: elements.userProfileStyle.value,
        tone: elements.userProfileTone.value,
        language: elements.userProfileLanguage.value,
        ask_before_actions: elements.userProfileAskBeforeActions.checked,
      },
      privacy: {
        local_only: localOnly,
        include_in_prompts: !localOnly && elements.userProfileIncludeInPrompts.checked,
        profile_scoped_memory: elements.userProfileScopedMemory.checked,
      },
    };
    userProfileBusy = true;
    syncUserProfileControls();
    pageStatus(elements.userProfileStatus, t("保存中..."));
    try {
      const snapshot = await apiJson("/mobile/profiles/update", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
      if (disposed) return;
      renderUserProfile(snapshot, { resetForm: true });
      pageStatus(elements.userProfileStatus, t("已保存资料"));
      haptic(16);
    } catch (error) {
      if (!disposed) pageStatus(elements.userProfileStatus, t("保存资料失败: {0}", error.message), true);
    } finally {
      userProfileBusy = false;
      if (!disposed) syncUserProfileControls();
    }
  }

  async function createUserProfile() {
    if (userProfileBusy || !userProfiles) return;
    const suggested = t("资料 {0}", (userProfiles.profiles || []).length + 1);
    const name = window.prompt(t("给新资料起个名字"), suggested);
    if (name === null) return;
    const clean = name.trim();
    if (!clean) { pageStatus(elements.userProfileStatus, t("资料名称不能为空"), true); return; }
    userProfileBusy = true;
    syncUserProfileControls();
    pageStatus(elements.userProfileStatus, t("创建中..."));
    try {
      let snapshot = await apiJson("/mobile/profiles/create", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: clean }) });
      const created = (snapshot.profiles || []).find(item => item.name.toLowerCase() === clean.toLowerCase());
      if (created) snapshot = await apiJson("/mobile/profiles/active", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id: created.id }) });
      if (disposed) return;
      renderUserProfile(snapshot, { resetForm: true });
      pageStatus(elements.userProfileStatus, t("已创建资料"));
    } catch (error) {
      if (!disposed) pageStatus(elements.userProfileStatus, t("创建资料失败: {0}", error.message), true);
    } finally {
      userProfileBusy = false;
      if (!disposed) syncUserProfileControls();
    }
  }

  async function deleteUserProfile() {
    if (userProfileBusy || !userProfiles) return;
    const active = activeUserProfile();
    if (!active || (userProfiles.profiles || []).length <= 1) return;
    if (!window.confirm(t("删除资料「{0}」？\n这只删除资料设置，不会删除工作区和聊天记录。", active.name))) return;
    userProfileBusy = true;
    syncUserProfileControls();
    pageStatus(elements.userProfileStatus, t("删除中..."));
    try {
      const snapshot = await apiJson("/mobile/profiles/delete", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id: active.id }) });
      if (disposed) return;
      renderUserProfile(snapshot, { resetForm: true });
      pageStatus(elements.userProfileStatus, t("已删除资料"));
    } catch (error) {
      if (!disposed) pageStatus(elements.userProfileStatus, t("删除资料失败: {0}", error.message), true);
    } finally {
      userProfileBusy = false;
      if (!disposed) syncUserProfileControls();
    }
  }

  function drawUserProfileCrop() {
    const canvas = elements.userProfileCropCanvas;
    if (!canvas || !userProfileCrop) return;
    const context = canvas.getContext("2d");
    if (!context) return;
    const size = canvas.width;
    const image = userProfileCrop.image;
    const base = Math.max(size / image.naturalWidth, size / image.naturalHeight);
    const scale = base * userProfileCrop.zoom;
    const width = image.naturalWidth * scale;
    const height = image.naturalHeight * scale;
    const maxX = Math.max(0, (width - size) / 2);
    const maxY = Math.max(0, (height - size) / 2);
    userProfileCrop.offsetX = Math.max(-maxX, Math.min(maxX, userProfileCrop.offsetX));
    userProfileCrop.offsetY = Math.max(-maxY, Math.min(maxY, userProfileCrop.offsetY));
    context.fillStyle = "#111";
    context.fillRect(0, 0, size, size);
    context.drawImage(image, (size - width) / 2 + userProfileCrop.offsetX, (size - height) / 2 + userProfileCrop.offsetY, width, height);
  }

  function beginUserProfileCrop(file) {
    if (!file) return;
    if (!/^image\/(png|jpeg|webp)$/.test(file.type || "")) {
      pageStatus(elements.userProfileStatus, t("请选择 PNG、JPEG 或 WebP 图片"), true);
      return;
    }
    if (file.size > 8 * 1024 * 1024) {
      pageStatus(elements.userProfileStatus, t("图片太大，请选择 8 MB 以内的图片"), true);
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      const image = new Image();
      image.onload = () => {
        if (disposed) return;
        userProfileCrop = { image, zoom: 1, offsetX: 0, offsetY: 0 };
        elements.userProfileCropZoom.value = "1";
        elements.userProfileCropPanel.hidden = false;
        drawUserProfileCrop();
        pageStatus(elements.userProfileStatus, t("拖动图片调整位置，再点「使用这张头像」"));
      };
      image.onerror = () => pageStatus(elements.userProfileStatus, t("无法读取这张图片"), true);
      image.src = String(reader.result || "");
    };
    reader.onerror = () => pageStatus(elements.userProfileStatus, t("无法读取这张图片"), true);
    reader.readAsDataURL(file);
  }

  function applyUserProfileCrop() {
    if (!userProfileCrop || !elements.userProfileCropCanvas) return;
    try {
      drawUserProfileCrop();
      let image = elements.userProfileCropCanvas.toDataURL("image/jpeg", 0.88);
      if (!image.startsWith("data:image/jpeg;base64,") || image.length > 700000) {
        image = elements.userProfileCropCanvas.toDataURL("image/jpeg", 0.7);
      }
      if (!image.startsWith("data:image/jpeg;base64,") || image.length > 700000) throw new Error(t("图片太大，请换一张更小的图片"));
      userProfileDraftAvatar = { kind: "image", preset: userProfileDraftAvatar.preset, image };
      userProfileCrop = null;
      elements.userProfileCropPanel.hidden = true;
      elements.userProfileAvatarInput.value = "";
      renderUserProfilePresets();
      renderUserProfileAvatar(elements.userProfileAvatarPreview, userProfileDraftAvatar, elements.userProfileDisplayName.value || elements.userProfileName.value);
      pageStatus(elements.userProfileStatus, t("头像已更新，保存资料后生效"));
    } catch (error) {
      pageStatus(elements.userProfileStatus, error.message || t("无法裁剪这张图片"), true);
    }
  }


  // ---- Interactive identity viewer (collapsed header avatar → expanded card → immersive) --------
  const identityDepthKey = "agent-mobile-avatar-depth-v1";
  const identityMotionKey = "agent-mobile-avatar-motion-v1";
  let identityDepth = readStorage(identityDepthKey, true) !== false;
  let identityAnimated = readStorage(identityMotionKey, true) !== false;
  let identityParallaxFrame = 0;
  const identityViewerState = {
    open: false, stage: "collapsed", scale: 1, x: 0, y: 0, timer: 0,
    lastTap: 0, tapTimer: 0, pointers: new Map(), drag: null, pinch: null, lastFocus: null,
  };

  function identityMotionReduced() {
    if (preferences.motion === "off" || preferences.motion === "reduced") return true;
    return window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches === true;
  }

  function applyAvatarDepthOptions() {
    const root = document.documentElement;
    root.classList.toggle("avatar-depth", identityDepth);
    root.classList.toggle("avatar-animated", identityAnimated && !identityMotionReduced());
    const depth = $("avatarDepthToggle");
    if (depth) depth.checked = identityDepth;
    const motion = $("avatarMotionToggle");
    if (motion) motion.checked = identityAnimated;
    root.style.setProperty("--avatar-px", "0");
    root.style.setProperty("--avatar-py", "0");
    root.style.setProperty("--avatar-gx", "0");
    root.style.setProperty("--avatar-gy", "0");
  }

  function setAvatarParallax(px, py) {
    if (!identityDepth || identityMotionReduced() || !identityViewerState.open && !$("btnIdentity")) return;
    if (identityParallaxFrame) return;
    const x = Math.max(-1, Math.min(1, px));
    const y = Math.max(-1, Math.min(1, py));
    identityParallaxFrame = window.requestAnimationFrame(() => {
      identityParallaxFrame = 0;
      const root = document.documentElement;
      root.style.setProperty("--avatar-px", x.toFixed(3));
      root.style.setProperty("--avatar-py", y.toFixed(3));
    });
  }

  function syncIdentityViewer(snapshot = userProfiles) {
    const layer = $("identityViewer");
    if (!layer) return;
    const active = activeUserProfileFrom(snapshot);
    if (!active) return;
    const shownName = active.display_name || active.name;
    const avatar = $("identityViewerAvatar");
    renderUserProfileAvatar(avatar, active.avatar, shownName, { profileId: active.id });
    if (avatar && avatar.dataset) avatar.dataset.profileId = active.id || "";
    const name = $("identityViewerName");
    if (name) name.textContent = shownName;
    const role = $("identityViewerRole");
    if (role) role.textContent = [active.role, active.name !== shownName ? active.name : ""].filter(Boolean).join(t(" · "));
    const presence = active.presence || { state: "auto", message: "" };
    renderPresenceDot($("identityViewerPresenceDot"), presence.state, presence.message);
    const presenceText = $("identityViewerPresenceText");
    if (presenceText) presenceText.textContent = presenceLabel(presence.state, presence.message);
    const button = $("btnIdentity");
    if (button) {
      const label = t("个人资料与状态：{0}（{1}）", shownName, presenceLabel(presence.state, presence.message));
      button.title = label;
      button.setAttribute("aria-label", label);
    }
    const edit = $("btnIdentityEdit");
    if (edit) edit.hidden = typeof setSettingsPage !== "function";
    // The small thumbnail shows at once; the full local asset arrives without blocking.
    const kind = active.avatar?.kind;
    if (kind === "image" && (active.avatar?.asset || active.avatar?.thumb_asset)) {
      const key = active.avatar.asset || active.avatar.thumb_asset;
      if (!fullAvatarCache.has(key) && !fullAvatarLoading.has(active.id)) {
        void fetchFullAvatar(active.id, key).then((url) => {
          if (!url || disposed) return;
          const target = $("identityViewerAvatar");
          if (target && target.isConnected) {
            renderUserProfileAvatar(target, active.avatar, shownName, { profileId: active.id });
            target.dataset.full = "true";
          }
        });
      }
    }
  }

  function applyIdentityViewerTransform() {
    const avatar = $("identityViewerAvatar");
    if (!avatar) return;
    if (identityViewerState.stage !== "immersive") {
      avatar.style.transform = "";
      avatar.style.removeProperty("--identity-drag-y");
      return;
    }
    const reduced = identityMotionReduced();
    avatar.style.transition = reduced ? "none" : "";
    if (reduced) {
      avatar.style.transform = identityViewerState.scale > 1
        ? `translate3d(${identityViewerState.x.toFixed(1)}px, ${identityViewerState.y.toFixed(1)}px, 0) scale(${identityViewerState.scale.toFixed(3)})`
        : "";
    } else {
      avatar.style.transform = `translate3d(${identityViewerState.x.toFixed(1)}px, ${identityViewerState.y.toFixed(1)}px, 0) scale(${identityViewerState.scale.toFixed(3)})`;
    }
    avatar.dataset.zoomed = String(identityViewerState.scale > 1.02);
  }

  function resetIdentityViewerTransform() {
    identityViewerState.scale = 1;
    identityViewerState.x = 0;
    identityViewerState.y = 0;
    applyIdentityViewerTransform();
  }

  function clearIdentityViewerTimer() {
    if (identityViewerState.timer) { clearTimeout(identityViewerState.timer); identityViewerState.timer = 0; }
  }

  function scheduleIdentityAutoCollapse() {
    clearIdentityViewerTimer();
    if (!identityViewerState.open) return;
    const delay = identityViewerState.stage === "immersive" ? 9000 : 12000;
    identityViewerState.timer = window.setTimeout(() => {
      if (!identityViewerState.open || disposed) return;
      if (identityViewerState.stage === "immersive") {
        resetIdentityViewerTransform();
        setIdentityViewerStage("expanded");
      } else closeIdentityViewer();
    }, delay);
  }

  function setIdentityViewerStage(stage) {
    const layer = $("identityViewer");
    const next = stage === "immersive" || stage === "expanded" ? stage : "collapsed";
    if (next === "collapsed") { closeIdentityViewer(); return; }
    if (!layer) return;
    const opening = !identityViewerState.open;
    if (opening) {
      const motion = motionApi();
      if (motion) motion.stop(layer);
      identityViewerState.open = true;
      identityViewerState.lastFocus = document.activeElement;
      elements.appShell.inert = true;
      showLayer(layer);
    }
    identityViewerState.stage = next;
    layer.dataset.state = next;
    document.documentElement.dataset.identityViewer = next;
    const panel = $("identityViewerPanel");
    if (panel) panel.dataset.state = next;
    if (next === "expanded") resetIdentityViewerTransform();
    const hint = $("identityViewerHint");
    if (hint) hint.textContent = next === "immersive"
      ? t("双指缩放、拖动查看；下滑或点按返回，双击复位。")
      : t("点按头像进入沉浸查看；双击放大，下滑关闭。");
    const avatar = $("identityViewerAvatar");
    if (avatar) {
      avatar.setAttribute("aria-label", next === "immersive" ? t("沉浸头像：点按返回") : t("头像：点按放大查看"));
      avatar.setAttribute("aria-pressed", String(next === "immersive"));
    }
    syncIdentityViewer(userProfiles);
    scheduleIdentityAutoCollapse();
    if (opening) {
      const target = $("btnIdentityViewerClose") || avatar;
      window.requestAnimationFrame(() => {
        if (identityViewerState.open && target?.isConnected) target.focus({ preventScroll: true });
      });
    }
  }

  function closeIdentityViewer() {
    const layer = $("identityViewer");
    if (!identityViewerState.open || !layer) return false;
    clearIdentityViewerTimer();
    if (identityViewerState.tapTimer) { clearTimeout(identityViewerState.tapTimer); identityViewerState.tapTimer = 0; }
    identityViewerState.open = false;
    identityViewerState.stage = "collapsed";
    identityViewerState.pointers.clear();
    identityViewerState.drag = null;
    identityViewerState.pinch = null;
    resetIdentityViewerTransform();
    layer.dataset.state = "collapsed";
    delete document.documentElement.dataset.identityViewer;
    elements.appShell.inert = false;
    hideLayer(layer, (motion) => [
      motion.play($("identityViewerPanel"), [{ transform: "none", opacity: 1 }, { transform: "translateY(24px) scale(.94)", opacity: 0 }], { duration: 200, easing: "ease-out", fill: "forwards" }),
      motion.play($("identityViewerBackdrop"), [{ opacity: 1 }, { opacity: 0 }], { duration: 180, easing: "ease-out", fill: "forwards" }),
    ]);
    const restore = identityViewerState.lastFocus;
    identityViewerState.lastFocus = null;
    if (restore?.isConnected) window.setTimeout(() => restore.focus?.({ preventScroll: true }), 0);
    else $("btnIdentity")?.focus?.({ preventScroll: true });
    return true;
  }

  function identityViewerTap() {
    identityViewerState.tapTimer = window.setTimeout(() => {
      identityViewerState.tapTimer = 0;
      if (!identityViewerState.open) return;
      setIdentityViewerStage(identityViewerState.stage === "immersive" ? "expanded" : "immersive");
    }, 220);
  }

  function identityViewerDoubleTap() {
    if (identityViewerState.stage === "immersive") {
      if (identityViewerState.scale > 1.05) resetIdentityViewerTransform();
      else { identityViewerState.scale = 1.75; applyIdentityViewerTransform(); }
      scheduleIdentityAutoCollapse();
      return;
    }
    setIdentityViewerStage("immersive");
  }

  function pointerDistance(a, b) { return Math.hypot(a.x - b.x, a.y - b.y); }

  function bindIdentityViewerGestures() {
    const avatar = $("identityViewerAvatar");
    if (!avatar) return;
    avatar.addEventListener("pointerdown", (event) => {
      if (!identityViewerState.open || (event.pointerType === "mouse" && event.button !== 0)) return;
      avatar.setPointerCapture?.(event.pointerId);
      const point = { x: event.clientX, y: event.clientY };
      identityViewerState.pointers.set(event.pointerId, point);
      clearIdentityViewerTimer();
      if (identityViewerState.pointers.size === 1) {
        identityViewerState.drag = {
          id: event.pointerId, startX: event.clientX, startY: event.clientY,
          baseX: identityViewerState.x, baseY: identityViewerState.y, moved: false, lastY: 0,
        };
      } else if (identityViewerState.pointers.size === 2) {
        identityViewerState.drag = null;
        const [a, b] = [...identityViewerState.pointers.values()];
        identityViewerState.pinch = { distance: Math.max(1, pointerDistance(a, b)), scale: identityViewerState.scale };
      }
    });
    avatar.addEventListener("pointermove", (event) => {
      if (!identityViewerState.open || !identityViewerState.pointers.has(event.pointerId)) return;
      identityViewerState.pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
      if (identityViewerState.pointers.size === 2 && identityViewerState.pinch) {
        const [a, b] = [...identityViewerState.pointers.values()];
        const next = Math.max(1, Math.min(3, identityViewerState.pinch.scale * pointerDistance(a, b) / identityViewerState.pinch.distance));
        identityViewerState.scale = Math.round(next * 1000) / 1000;
        if (identityViewerState.scale <= 1.01) { identityViewerState.x = 0; identityViewerState.y = 0; }
        applyIdentityViewerTransform();
        return;
      }
      const drag = identityViewerState.drag;
      if (!drag || drag.id !== event.pointerId) return;
      const dx = event.clientX - drag.startX;
      const dy = event.clientY - drag.startY;
      if (Math.hypot(dx, dy) > 8) drag.moved = true;
      drag.lastY = dy;
      if (identityViewerState.stage === "immersive") {
        if (identityViewerState.scale > 1.02) {
          const limit = Math.max(40, avatar.clientWidth * (identityViewerState.scale - 1) / 2);
          identityViewerState.x = Math.max(-limit, Math.min(limit, drag.baseX + dx));
          identityViewerState.y = Math.max(-limit, Math.min(limit, drag.baseY + dy));
          applyIdentityViewerTransform();
        } else if (!identityMotionReduced()) {
          avatar.style.setProperty("--identity-drag-y", `${Math.max(-80, Math.min(80, dy))}px`);
        }
      }
    });
    const finish = (event) => {
      if (!identityViewerState.pointers.has(event.pointerId)) return;
      identityViewerState.pointers.delete(event.pointerId);
      const drag = identityViewerState.drag;
      if (identityViewerState.pointers.size < 2) identityViewerState.pinch = null;
      if (identityViewerState.pointers.size !== 0) return;
      identityViewerState.drag = null;
      avatar.style.removeProperty("--identity-drag-y");
      if (!identityViewerState.open) return;
      if (drag?.moved) {
        const dy = drag.lastY || (event.clientY - drag.startY);
        if (identityViewerState.stage === "immersive" && identityViewerState.scale <= 1.02) {
          if (dy > 70) setIdentityViewerStage("expanded");
          else if (dy < -70) setIdentityViewerStage("immersive");
        } else if (identityViewerState.stage === "expanded") {
          if (dy > 70) closeIdentityViewer();
          else if (dy < -70) setIdentityViewerStage("immersive");
        }
        scheduleIdentityAutoCollapse();
        return;
      }
      const now = Date.now();
      if (now - identityViewerState.lastTap < 300) {
        identityViewerState.lastTap = 0;
        if (identityViewerState.tapTimer) { clearTimeout(identityViewerState.tapTimer); identityViewerState.tapTimer = 0; }
        identityViewerDoubleTap();
      } else {
        identityViewerState.lastTap = now;
        identityViewerTap();
      }
    };
    avatar.addEventListener("pointerup", finish);
    avatar.addEventListener("pointercancel", finish);
    avatar.addEventListener("click", (event) => event.preventDefault());
    avatar.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        setIdentityViewerStage(identityViewerState.stage === "immersive" ? "expanded" : "immersive");
      } else if (identityViewerState.stage === "immersive" && (event.key === "+" || event.key === "=")) {
        event.preventDefault();
        identityViewerState.scale = Math.min(3, identityViewerState.scale + 0.25);
        applyIdentityViewerTransform();
        scheduleIdentityAutoCollapse();
      } else if (identityViewerState.stage === "immersive" && event.key === "-") {
        event.preventDefault();
        identityViewerState.scale = Math.max(1, identityViewerState.scale - 0.25);
        if (identityViewerState.scale <= 1) { identityViewerState.x = 0; identityViewerState.y = 0; }
        applyIdentityViewerTransform();
        scheduleIdentityAutoCollapse();
      }
    });
    window.addEventListener("pointermove", (event) => {
      if (!identityDepth || identityMotionReduced()) return;
      if (event.pointerType === "touch") return;
      const x = (event.clientX / Math.max(1, window.innerWidth) - 0.5) * 2;
      const y = (event.clientY / Math.max(1, window.innerHeight) - 0.5) * 2;
      setAvatarParallax(x, y);
    }, { passive: true });
    window.addEventListener("deviceorientation", (event) => {
      if (typeof event.gamma !== "number" || typeof event.beta !== "number") return;
      setAvatarParallax(event.gamma / 35, (event.beta - 45) / 35);
    });
  }

  async function cyclePresenceFromViewer() {
    const active = activeUserProfile();
    if (!active || userProfileBusy) return;
    const order = ["available", "busy", "away", "focus", "offline", "auto"];
    const current = active.presence?.state || "auto";
    const next = order[(order.indexOf(current) + 1) % order.length];
    userProfileBusy = true;
    syncUserProfileControls();
    try {
      const snapshot = await apiJson("/mobile/profiles/presence", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id: active.id, presence: { state: next, message: active.presence?.message || "" } }),
      });
      if (disposed) return;
      renderUserProfile(snapshot, { resetForm: settingsPage === "profile" });
      haptic(12);
    } catch (error) {
      if (!disposed) notice(t("更新状态失败：{0}", error.message));
    } finally {
      userProfileBusy = false;
      if (!disposed) syncUserProfileControls();
    }
  }

  // ---- Studio presence -------------------------------------------------------------------------
  function syncStudioPresence(snapshot = userProfiles) {
    if (!snapshot) return;
    const active = activeUserProfileFrom(snapshot);
    const assistant = snapshot.assistant;
    if (active) {
      const shownName = active.display_name || active.name;
      const userAvatar = $("studioUserAvatar");
      if (userAvatar) renderUserProfileAvatar(userAvatar, active.avatar, shownName, { small: true, profileId: active.id });
      const userName = $("studioUserName");
      if (userName) userName.textContent = shownName;
      const presence = active.presence || { state: "auto", message: "" };
      renderPresenceDot($("studioUserPresenceDot"), presence.state, presence.message);
      const userPresence = $("studioUserPresenceText");
      if (userPresence) userPresence.textContent = presenceLabel(presence.state, presence.message);
      renderPresenceDot($("studioPresenceUserDot"), presence.state, presence.message);
    }
    if (assistant) {
      const name = assistant.name || "Cardinal";
      const avatar = assistant.avatar || {};
      const studioName = $("studioPresenceName");
      if (studioName) studioName.textContent = name;
      const studioRole = $("studioPresenceRole");
      if (studioRole) studioRole.textContent = assistant.role || t("AI 助手");
      const studioAvatar = $("studioPresenceAvatar");
      if (studioAvatar) renderUserProfileAvatar(studioAvatar, avatar, name, { small: true, profileId: "assistant" });
      const presence = assistant.presence || "auto";
      renderPresenceDot($("studioPresenceDot"), presence);
      const state = $("studioPresenceState");
      if (state) state.textContent = presenceLabel(presence);
      const card = $("studioPresenceCard");
      if (card) card.dataset.presence = presence;
    }
  }

  // ---- Assistant identity form ----------------------------------------------------------------
  function renderAssistantPresetOptions() {
    const select = $("assistantAvatarPreset");
    if (!select || select.options.length) return;
    for (const preset of userProfilePresets) {
      const option = document.createElement("option");
      option.value = preset;
      option.textContent = userProfilePresetLabels[preset]();
      select.append(option);
    }
  }

  function adoptAssistantAvatarFile(file) {
    if (!file) return;
    const status = $("assistantProfileStatus");
    if (!/^image\/(png|jpeg|webp)$/.test(file.type || "")) {
      pageStatus(status, t("请选择 PNG、JPEG 或 WebP 图片"), true);
      return;
    }
    if (file.size > 8 * 1024 * 1024) {
      pageStatus(status, t("图片太大，请选择 8 MB 以内的图片"), true);
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      const image = new Image();
      image.onload = () => {
        if (disposed) return;
        try {
          const crop = (size) => {
            const canvas = document.createElement("canvas");
            canvas.width = canvas.height = size;
            const context = canvas.getContext("2d");
            const scale = Math.max(size / image.naturalWidth, size / image.naturalHeight);
            const width = image.naturalWidth * scale;
            const height = image.naturalHeight * scale;
            context.drawImage(image, (size - width) / 2, (size - height) / 2, width, height);
            return canvas.toDataURL("image/jpeg", size >= 256 ? 0.88 : 0.82);
          };
          let full = crop(512);
          if (full.length > 700000) full = crop(384);
          assistantDraftAvatar = {
            kind: "image", preset: assistantDraftAvatar.preset, image: full, thumb: crop(128),
            asset: "", thumb_asset: "", has_image: true,
          };
          renderAssistantAvatarPreview();
          pageStatus(status, t("头像已更新，保存 AI 身份后生效"));
        } catch {
          pageStatus(status, t("无法读取这张图片"), true);
        }
      };
      image.onerror = () => pageStatus(status, t("无法读取这张图片"), true);
      image.src = String(reader.result || "");
    };
    reader.onerror = () => pageStatus(status, t("无法读取这张图片"), true);
    reader.readAsDataURL(file);
  }

  async function saveAssistantIdentity(event) {
    event?.preventDefault();
    if (assistantProfileBusy) return;
    const status = $("assistantProfileStatus");
    const name = $("assistantName")?.value.trim() || "";
    if (!name) { pageStatus(status, t("AI 名称不能为空"), true); return; }
    assistantProfileBusy = true;
    const saveButton = $("btnAssistantSave");
    if (saveButton) saveButton.disabled = true;
    pageStatus(status, t("保存中..."));
    try {
      const snapshot = await apiJson("/mobile/profiles/assistant", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name,
          role: ($("assistantRole")?.value || "").trim(),
          presence: presenceStates.includes($("assistantPresence")?.value) ? $("assistantPresence").value : "auto",
          avatar: assistantDraftAvatar,
        }),
      });
      if (disposed) return;
      renderUserProfile(snapshot, { resetForm: false });
      renderAssistantIdentity(snapshot);
      pageStatus(status, t("已保存 AI 身份"));
      haptic(16);
    } catch (error) {
      if (!disposed) pageStatus(status, t("保存 AI 身份失败：{0}", error.message), true);
    } finally {
      assistantProfileBusy = false;
      if (saveButton && !disposed) saveButton.disabled = assistantProfileBusy;
    }
  }

  renderAssistantPresetOptions();
  applyAvatarDepthOptions();
  bindIdentityViewerGestures();
  document.addEventListener("keydown", (event) => {
    if (!identityViewerState.open) return;
    if (event.key === "Escape") { event.preventDefault(); closeIdentityViewer(); return; }
    if (event.key === "Tab") {
      const layer = $("identityViewer");
      const focusable = [...layer.querySelectorAll("button:not([hidden]):not([disabled]), [tabindex='0']")].filter((node) => node.offsetParent !== null);
      if (!focusable.length) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
    }
  });
  $("btnIdentity")?.addEventListener("click", () => {
    if (identityViewerState.open) closeIdentityViewer();
    else setIdentityViewerStage("expanded");
  });
  $("btnIdentityViewerClose")?.addEventListener("click", () => closeIdentityViewer());
  $("identityViewerBackdrop")?.addEventListener("click", () => closeIdentityViewer());
  $("identityViewerPanel")?.addEventListener("pointerdown", () => scheduleIdentityAutoCollapse());
  $("btnIdentityEdit")?.addEventListener("click", () => {
    closeIdentityViewer();
    if (typeof openMenu === "function") openMenu();
    if (typeof setSettingsPage === "function") setSettingsPage("profile");
    void loadUserProfiles();
  });
  $("btnIdentityPresence")?.addEventListener("click", () => void cyclePresenceFromViewer());
  $("avatarDepthToggle")?.addEventListener("change", () => {
    identityDepth = !!$("avatarDepthToggle").checked;
    writeStorage(identityDepthKey, identityDepth);
    applyAvatarDepthOptions();
    haptic(10);
  });
  $("avatarMotionToggle")?.addEventListener("change", () => {
    identityAnimated = !!$("avatarMotionToggle").checked;
    writeStorage(identityMotionKey, identityAnimated);
    applyAvatarDepthOptions();
    haptic(10);
  });
  $("assistantAvatarPreset")?.addEventListener("change", () => {
    const preset = userProfilePresets.includes($("assistantAvatarPreset").value) ? $("assistantAvatarPreset").value : "teal";
    const keepsImage = assistantDraftAvatar.kind === "image"
      && !!(assistantDraftAvatar.image || assistantDraftAvatar.thumb || assistantDraftAvatar.asset || assistantDraftAvatar.thumb_asset);
    assistantDraftAvatar = { ...assistantDraftAvatar, preset, kind: keepsImage ? "image" : "preset" };
    renderAssistantAvatarPreview();
  });
  $("assistantName")?.addEventListener("input", renderAssistantAvatarPreview);
  $("assistantAvatarInput")?.addEventListener("change", () => {
    adoptAssistantAvatarFile($("assistantAvatarInput").files?.[0]);
    $("assistantAvatarInput").value = "";
  });
  $("btnAssistantAvatarInitials")?.addEventListener("click", () => {
    assistantDraftAvatar = {
      kind: "initials", preset: assistantDraftAvatar.preset,
      image: "", thumb: "", asset: "", thumb_asset: "", has_image: false,
    };
    renderAssistantAvatarPreview();
    pageStatus($("assistantProfileStatus"), t("头像已更新，保存 AI 身份后生效"));
  });
  $("assistantIdentityForm")?.addEventListener("submit", saveAssistantIdentity);
  window.addEventListener("agent-identity-changed", () => syncStudioPresence());
  window.addEventListener("agent-app-paused", () => { if (identityViewerState.open) closeIdentityViewer(); });

  elements.userProfileForm?.addEventListener("submit", saveUserProfile);
  elements.btnUserProfileNew?.addEventListener("click", createUserProfile);
  elements.btnUserProfileDelete?.addEventListener("click", deleteUserProfile);
  elements.btnUserProfileSwitch?.addEventListener("click", () => {
    if (!elements.userProfileSwitcher) return;
    const open = elements.userProfileSwitcher.hidden;
    elements.userProfileSwitcher.hidden = !open;
    if (open) elements.userProfileSwitcher.querySelector("button:not(:disabled)")?.focus({ preventScroll: true });
  });
  elements.userProfileLocalOnly?.addEventListener("change", syncUserProfileControls);
  elements.userProfileName?.addEventListener("input", () => {
    renderUserProfileAvatar(elements.userProfileAvatarPreview, userProfileDraftAvatar, elements.userProfileDisplayName.value || elements.userProfileName.value);
  });
  elements.userProfileDisplayName?.addEventListener("input", () => {
    renderUserProfileAvatar(elements.userProfileAvatarPreview, userProfileDraftAvatar, elements.userProfileDisplayName.value || elements.userProfileName.value);
  });
  elements.btnUserProfileInitials?.addEventListener("click", () => {
    userProfileDraftAvatar = {
      kind: "initials", preset: userProfileDraftAvatar.preset,
      image: "", thumb: "", asset: "", thumb_asset: "", has_image: false,
    };
    if (elements.userProfileCropPanel) elements.userProfileCropPanel.hidden = true;
    if (elements.userProfileAvatarInput) elements.userProfileAvatarInput.value = "";
    userProfileCrop = null;
    renderUserProfilePresets();
    renderUserProfileAvatar(elements.userProfileAvatarPreview, userProfileDraftAvatar, elements.userProfileDisplayName.value || elements.userProfileName.value);
  });
  elements.userProfileAvatarInput?.addEventListener("change", () => {
    beginUserProfileCrop(elements.userProfileAvatarInput.files?.[0]);
  });
  elements.userProfileCropZoom?.addEventListener("input", () => {
    if (!userProfileCrop) return;
    userProfileCrop.zoom = Math.max(1, Math.min(3, Number(elements.userProfileCropZoom.value) || 1));
    if (userProfileCrop.zoom === 1) { userProfileCrop.offsetX = 0; userProfileCrop.offsetY = 0; }
    drawUserProfileCrop();
  });
  elements.btnUserProfileCropApply?.addEventListener("click", applyUserProfileCrop);
  elements.btnUserProfileCropCancel?.addEventListener("click", () => {
    userProfileCrop = null;
    if (elements.userProfileCropPanel) elements.userProfileCropPanel.hidden = true;
    if (elements.userProfileAvatarInput) elements.userProfileAvatarInput.value = "";
    pageStatus(elements.userProfileStatus, "");
  });
  (() => {
    const canvas = elements.userProfileCropCanvas;
    if (!canvas) return;
    let drag = null;
    canvas.addEventListener("pointerdown", (event) => {
      if (!userProfileCrop) return;
      drag = { x: event.clientX, y: event.clientY, offsetX: userProfileCrop.offsetX, offsetY: userProfileCrop.offsetY };
      canvas.setPointerCapture?.(event.pointerId);
    });
    canvas.addEventListener("pointermove", (event) => {
      if (!drag || !userProfileCrop) return;
      const ratio = canvas.width / Math.max(1, canvas.getBoundingClientRect().width || canvas.width);
      userProfileCrop.offsetX = drag.offsetX + (event.clientX - drag.x) * ratio;
      userProfileCrop.offsetY = drag.offsetY + (event.clientY - drag.y) * ratio;
      drawUserProfileCrop();
    });
    const release = () => { drag = null; };
    canvas.addEventListener("pointerup", release);
    canvas.addEventListener("pointercancel", release);
  })();
  elements.btnProfilePage?.addEventListener("click", () => {
    if (setSettingsPage("profile")) void loadUserProfiles();
  });
