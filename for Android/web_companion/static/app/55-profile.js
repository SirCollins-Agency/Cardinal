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
  let userProfileDraftAvatar = { kind: "initials", preset: "teal", image: "" };
  let userProfileCrop = null;
  let userProfileBusy = false;

  function userProfileInitials(name) {
    const text = String(name || "").trim();
    if (!text) return "?";
    const parts = text.split(/\s+/).filter(Boolean);
    if (parts.length > 1) return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
    const letters = /^[A-Za-z0-9]/.test(text) ? text.slice(0, 2).toUpperCase() : text.slice(0, 1);
    return letters || "?";
  }

  function userProfileAdoptAvatar(avatar) {
    const value = avatar && typeof avatar === "object" ? avatar : {};
    const kind = ["initials", "preset", "image"].includes(value.kind) ? value.kind : "initials";
    const preset = userProfilePresets.includes(value.preset) ? value.preset : "teal";
    const image = typeof value.image === "string" && value.image.startsWith("data:image/") ? value.image : "";
    userProfileDraftAvatar = { kind: kind === "image" && !image ? "initials" : kind, preset, image };
  }

  function renderUserProfileAvatar(node, avatar, name) {
    if (!node) return;
    const value = avatar || userProfileDraftAvatar;
    const preset = userProfilePresets.includes(value.preset) ? value.preset : "teal";
    node.dataset.preset = preset;
    node.style.background = userProfilePresetColors[preset] || userProfilePresetColors.teal;
    node.replaceChildren();
    if (value.kind === "image" && typeof value.image === "string" && value.image.startsWith("data:image/")) {
      const image = document.createElement("img");
      image.src = value.image;
      image.alt = "";
      node.appendChild(image);
    } else {
      const span = document.createElement("span");
      span.textContent = userProfileInitials(name);
      node.appendChild(span);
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
        const image = userProfileDraftAvatar.kind === "image" ? userProfileDraftAvatar.image : "";
        userProfileDraftAvatar = { kind: image ? "image" : "preset", preset, image };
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
      renderUserProfileAvatar(avatar, profile.avatar, profile.display_name || profile.name);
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

  function renderUserProfile(snapshot, { resetForm = true } = {}) {
    userProfiles = snapshot;
    const active = activeUserProfile();
    if (!active) return;
    if (resetForm) userProfileAdoptAvatar(active.avatar);
    const shownName = active.display_name || active.name;
    if (elements.userProfileActiveName) elements.userProfileActiveName.textContent = shownName;
    if (elements.userProfileActiveMeta) {
      const privacy = active.privacy || {};
      const privacyLabel = privacy.include_in_prompts && !privacy.local_only ? t("会随对话发送") : t("仅保存在本机");
      elements.userProfileActiveMeta.textContent = [active.role, privacyLabel].filter(Boolean).join(t(" · "));
    }
    if (elements.menuProfileSummary) elements.menuProfileSummary.textContent = shownName;
    renderUserProfileSwitcher(snapshot);
    renderUserProfilePresets();
    if (resetForm) {
      elements.userProfileName.value = active.name || "";
      elements.userProfileDisplayName.value = active.display_name || "";
      elements.userProfileRole.value = active.role || "";
      elements.userProfileBio.value = active.bio || "";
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
    renderUserProfileAvatar(elements.userProfileAvatarPreview, userProfileDraftAvatar, shownName);
    syncUserProfileControls();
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
    userProfileDraftAvatar = { kind: "initials", preset: userProfileDraftAvatar.preset, image: "" };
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
