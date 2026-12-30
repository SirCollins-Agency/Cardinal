  // ---- Capability registry (2.5) ----------------------------------------------------------------
  // One lazy, cached read of GET /mobile/capabilities drives natural-language prompts, slash
  // commands, the composer's capability chips, the context sheet's action palette and Android share.
  // When the engine cannot be read the static catalogue still offers the common actions, and each
  // chip says which tool is unavailable instead of failing silently.
  const capabilityDefinitions = [
    { id: "screen", tool: "android_observe", glyph: "eye", label: () => t("看屏幕"), detail: () => t("查看当前手机屏幕"), prompt: () => t("帮我看看现在手机屏幕上是什么，并说明接下来可以怎么操作。") },
    { id: "screenshot", tool: "android_screenshot", glyph: "monitor-smartphone", label: () => t("截图"), detail: () => t("截取当前屏幕并分析"), prompt: () => t("截一张当前手机屏幕，告诉我上面有什么。") },
    { id: "phone", tool: "android_action", glyph: "zap", label: () => t("操作手机"), detail: () => t("点按、输入或滑动手机界面"), prompt: () => t("帮我操作手机：先看看当前界面，再按我说的做。") },
    { id: "browser", tool: "browser", glyph: "globe", label: () => t("浏览网页"), detail: () => t("打开网页并读取内容"), prompt: () => t("帮我看看这个网页：") },
    { id: "knowledge", tool: "knowledge_search", glyph: "book-open", label: () => t("查知识库"), detail: () => t("搜索已保存的知识库"), prompt: () => t("在我的知识库里查一下：") },
    { id: "terminal", tool: "run_terminal", glyph: "terminal", label: () => t("运行命令"), detail: () => t("在工作区运行终端命令"), prompt: () => t("帮我运行一个终端命令：") },
    { id: "pdf", tool: "create_pdf", glyph: "file-text", label: () => t("生成 PDF"), detail: () => t("把内容整理成 PDF 文件"), prompt: () => t("把下面的内容整理成一份 PDF：") },
    { id: "docx", tool: "create_docx", glyph: "file-text", label: () => t("生成 Word"), detail: () => t("生成 Word 文档"), prompt: () => t("帮我生成一份 Word 文档：") },
    { id: "xlsx", tool: "create_xlsx", glyph: "chart-no-axes-column", label: () => t("生成表格"), detail: () => t("生成 Excel 表格"), prompt: () => t("根据下面的数据生成一张表格：") },
    { id: "speak", tool: "speak_text", glyph: "play", label: () => t("朗读"), detail: () => t("用手机语音读出来"), prompt: () => t("请用语音读下面这段内容：") },
    { id: "alarm", tool: "set_alarm", glyph: "clock", label: () => t("设闹钟"), detail: () => t("在手机上设置闹钟或计时"), prompt: () => t("帮我设一个闹钟：") },
    { id: "calendar", tool: "add_calendar_event", glyph: "calendar", label: () => t("加日程"), detail: () => t("把事项加到手机日历"), prompt: () => t("帮我添加一个日程：") },
    { id: "share", tool: "__share", glyph: "share-2", label: () => t("分享当前草稿"), detail: () => t("通过 Android 分享发送文字"), prompt: () => "" },
  ];
  const capabilityState = { data: null, loadedAt: 0, loading: null, error: "" };
  let sharedCapabilityText = "";

  async function loadCapabilities(force = false) {
    if (!force && capabilityState.data && Date.now() - capabilityState.loadedAt < 60000) return capabilityState.data;
    if (!force && capabilityState.loading) return capabilityState.loading;
    const request = apiJson("/mobile/capabilities")
      .then((data) => {
        if (capabilityState.loading === request) capabilityState.loading = null;
        capabilityState.data = data && typeof data === "object" ? data : null;
        capabilityState.loadedAt = Date.now();
        capabilityState.error = "";
        renderCapabilityPalette();
        renderCapabilitySuggestions();
        return capabilityState.data;
      })
      .catch((error) => {
        if (capabilityState.loading === request) capabilityState.loading = null;
        capabilityState.error = error?.message || t("读取能力失败");
        renderCapabilityPalette();
        renderCapabilitySuggestions();
        return null;
      });
    capabilityState.loading = request;
    return request;
  }

  function capabilityToolRow(tool) {
    const rows = Array.isArray(capabilityState.data?.tools) ? capabilityState.data.tools : [];
    return rows.find((row) => row && row.name === tool) || null;
  }

  function capabilityEntries() {
    return capabilityDefinitions.map((definition) => {
      const row = definition.tool === "__share" ? { available: true, registered: true, reason: null } : capabilityToolRow(definition.tool);
      const available = definition.tool === "__share" ? true : capabilityState.data ? row?.available === true : true;
      const reason = row?.reason || (capabilityState.data && !row ? t("此运行时没有这个工具") : "");
      return {
        ...definition,
        available,
        reason: typeof reason === "string" ? reason : "",
        label: definition.label(),
        detail: definition.detail(),
        prompt: definition.prompt(),
      };
    });
  }

  function capabilityContent() {
    const draft = elements.promptInput?.value.trim() || "";
    const lastReply = [...elements.timelineList.querySelectorAll(".message-card.assistant")].reverse()
      .map((card) => card.dataset.messageText || card.querySelector(".message-body")?.innerText?.trim() || "")
      .find(Boolean) || "";
    return { draft, lastReply };
  }

  function shareCurrentCapability() {
    const { draft, lastReply } = capabilityContent();
    if (!draft && !lastReply) { notice(t("还没有可分享的内容"), "info"); return false; }
    if (typeof shareText === "function") {
      shareText(draft ? t("Cardinal 草稿") : t("Agent 回复"), (draft || lastReply).slice(0, 12000));
      return true;
    }
    $("btnAttachShare")?.click();
    return true;
  }

  function insertCapabilityPrompt(entry) {
    if (!entry) return;
    if (entry.id === "share") { shareCurrentCapability(); return; }
    if (!entry.available) { notice(entry.reason || t("这个能力现在不可用"), "info"); return; }
    if (typeof closeContextSheet === "function") closeContextSheet();
    if (typeof closeMentions === "function") closeMentions();
    const input = elements.promptInput;
    if (!input) return;
    const existing = input.value.trim();
    input.value = existing ? `${existing}\n\n${entry.prompt}` : entry.prompt;
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.focus();
    haptic(10);
  }

  function renderCapabilityPalette() {
    const box = $("capabilityPalette");
    const status = $("capabilityPaletteStatus");
    if (!box) return;
    const entries = capabilityEntries();
    box.replaceChildren(...entries.map((entry) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "capability-chip";
      button.dataset.capability = entry.id;
      button.dataset.tool = entry.tool;
      button.disabled = !entry.available;
      button.title = entry.available ? `${entry.label} · ${entry.detail}` : (entry.reason || t("这个能力现在不可用"));
      button.setAttribute("aria-label", entry.available ? `${entry.label}：${entry.detail}` : `${entry.label}：${entry.reason || t("不可用")}`);
      const glyph = document.createElement("span");
      glyph.className = "capability-glyph";
      glyph.innerHTML = icon(entry.glyph);
      const text = document.createElement("span");
      text.className = "capability-text";
      const name = document.createElement("strong");
      name.textContent = entry.label;
      const detail = document.createElement("small");
      detail.textContent = entry.available ? entry.detail : (entry.reason || t("不可用"));
      text.append(name, detail);
      button.append(glyph, text);
      button.addEventListener("click", () => insertCapabilityPrompt(entry));
      return button;
    }));
    if (!status) return;
    if (capabilityState.error) {
      status.textContent = t("读取能力失败：{0}（仍可直接描述要做的事）", capabilityState.error);
    } else if (capabilityState.data) {
      const available = entries.filter((entry) => entry.available).length;
      status.textContent = t("可用 {0} / {1} 项能力", available, entries.length);
    } else {
      status.textContent = t("正在读取可用能力…");
    }
  }

  function capabilitySharedMatches() {
    const text = sharedCapabilityText.trim();
    if (!text) return [];
    const matches = [];
    const url = text.match(/https?:\/\/[^\s<>"']+/i)?.[0] || "";
    if (url) {
      const browser = capabilityEntries().find((entry) => entry.id === "browser");
      if (browser?.available) matches.push({ ...browser, label: t("读取这个网页"), prompt: t("帮我看看这个网页：{0}", url), shared: true });
      const knowledge = capabilityEntries().find((entry) => entry.id === "knowledge");
      if (knowledge?.available) matches.push({ ...knowledge, label: t("存入知识库"), prompt: t("把下面这个链接的内容存入知识库，并告诉我要点：{0}", url), shared: true });
    }
    if (matches.length) matches.push({ ...capabilityEntries().find((entry) => entry.id === "share"), shared: true });
    return matches;
  }

  function showCapabilityChips(box, entries, className) {
    box.replaceChildren(...entries.map((entry) => {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = `chip capability-suggestion ${className || ""}`.trim();
      chip.dataset.capability = entry.id;
      chip.innerHTML = icon(entry.glyph);
      const label = document.createElement("span");
      label.textContent = entry.label;
      chip.append(label);
      chip.title = entry.detail || entry.label;
      chip.setAttribute("aria-label", entry.detail ? `${entry.label}：${entry.detail}` : entry.label);
      chip.addEventListener("click", () => insertCapabilityPrompt(entry));
      return chip;
    }));
  }

  function renderCapabilitySuggestions() {
    const box = $("capabilitySuggestions");
    if (!box) return;
    if (disposed || (typeof elderOn === "function" && elderOn()) || activeTask || isLoadingSession) {
      box.hidden = true;
      box.replaceChildren();
      return;
    }
    const shared = capabilitySharedMatches();
    if (shared.length) {
      showCapabilityChips(box, shared, "shared-suggestion");
      box.hidden = false;
      return;
    }
    if (elements.promptInput?.value.trim() || attachments.length) {
      box.hidden = true;
      box.replaceChildren();
      return;
    }
    const priority = ["screen", "browser", "knowledge", "pdf"];
    const entries = capabilityEntries().filter((entry) => entry.available && priority.includes(entry.id));
    if (!entries.length) { box.hidden = true; box.replaceChildren(); return; }
    showCapabilityChips(box, entries.slice(0, 3));
    box.hidden = false;
  }

  function localDateKey() {
    const now = new Date();
    return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
  }

  function activeLocalProfile() {
    const snapshot = typeof userProfiles !== "undefined" ? userProfiles : null;
    if (!snapshot) return null;
    return snapshot.active || (snapshot.profiles || []).find((item) => item.id === snapshot.active_id) || (snapshot.profiles || [])[0] || null;
  }

  function personalSuggestionEntries() {
    const profile = activeLocalProfile();
    const name = profile?.display_name || profile?.name || "";
    const role = profile?.role || "";
    const hour = new Date().getHours();
    const entries = [];
    if (hour < 12) entries.push({ id: "morning", glyph: "sparkles", label: t("安排今天"), detail: t("本地建议"), prompt: t("帮我安排今天的重点事项，列出 3 件最重要的事。") });
    else if (hour < 18) entries.push({ id: "afternoon", glyph: "sparkles", label: t("整理今天"), detail: t("本地建议"), prompt: t("帮我把今天做过的事整理成简短记录。") });
    else entries.push({ id: "evening", glyph: "sparkles", label: t("回顾今天"), detail: t("本地建议"), prompt: t("帮我回顾今天，并列出明天可以继续的事项。") });
    if (role) entries.push({ id: "role", glyph: "star", label: t("按「{0}」来帮我", role.slice(0, 12)), detail: t("来自本地资料"), prompt: t("请按「{0}」这个角色的习惯来帮我，先给出最重要的建议。", role.slice(0, 80)) });
    else if (profile?.preferences?.response_style === "concise") entries.push({ id: "concise", glyph: "zap", label: t("简洁回答"), detail: t("来自本地资料"), prompt: t("请用简洁的方式回答，先给结论。") });
    else if (name && typeof settings !== "undefined" && settings.model && typeof isLocalModel === "function" && isLocalModel()) entries.push({ id: "local", glyph: "cpu", label: t("本机整理"), detail: t("只在本机处理"), prompt: t("用本机模型帮我归纳一下当前对话的要点。") });
    return entries;
  }

  function personalSuggestionsDismissed(profileId) {
    const dismissed = readStorage("agent-mobile-personal-suggestions-dismissed-v1", null);
    return dismissed?.date === localDateKey() && dismissed?.profileId === (profileId || "default");
  }

  function renderPersonalSuggestions() {
    const box = $("personalSuggestions");
    if (!box) return;
    if (disposed || (typeof elderOn === "function" && elderOn()) || activeTask || isLoadingSession || attachments.length || elements.promptInput?.value.trim() || !historyReady) {
      box.hidden = true;
      box.replaceChildren();
      return;
    }
    const profile = activeLocalProfile();
    if (!profile || personalSuggestionsDismissed(profile.id)) { box.hidden = true; box.replaceChildren(); return; }
    const entries = personalSuggestionEntries().slice(0, 2);
    if (!entries.length) { box.hidden = true; box.replaceChildren(); return; }
    const chips = entries.map((entry) => {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "chip personal-suggestion";
      chip.dataset.suggestion = entry.id;
      chip.title = entry.detail;
      chip.innerHTML = icon(entry.glyph);
      const label = document.createElement("span");
      label.textContent = entry.label;
      chip.append(label);
      chip.addEventListener("click", () => {
        const input = elements.promptInput;
        input.value = entry.prompt;
        input.dispatchEvent(new Event("input", { bubbles: true }));
        input.focus();
        haptic(10);
      });
      return chip;
    });
    const dismiss = document.createElement("button");
    dismiss.type = "button";
    dismiss.className = "icon-button personal-suggestions-dismiss";
    dismiss.title = t("暂时隐藏本地建议");
    dismiss.setAttribute("aria-label", t("暂时隐藏本地建议"));
    dismiss.innerHTML = icon("x");
    dismiss.addEventListener("click", () => {
      writeStorage("agent-mobile-personal-suggestions-dismissed-v1", { date: localDateKey(), profileId: profile.id || "default" });
      renderPersonalSuggestions();
    });
    box.replaceChildren(...chips, dismiss);
    box.hidden = false;
  }

  function refreshComposerSuggestions() {
    renderPersonalSuggestions();
    renderCapabilitySuggestions();
  }

  elements.promptInput?.addEventListener("input", refreshComposerSuggestions);
  window.addEventListener("agent-session-changed", refreshComposerSuggestions);
  window.addEventListener("agent-identity-changed", () => { renderPersonalSuggestions(); });
  window.addEventListener("agent-shared-text", (event) => {
    sharedCapabilityText = typeof event?.detail === "string" ? event.detail : "";
    renderCapabilitySuggestions();
    window.setTimeout(() => { if (sharedCapabilityText === (event?.detail || "")) { sharedCapabilityText = ""; renderCapabilitySuggestions(); } }, 120000);
  });
  window.addEventListener("agent-app-resumed", () => {
    if (!capabilityState.data && !capabilityState.loading) void loadCapabilities();
    refreshComposerSuggestions();
  });

  // Diagnostics and the Android host may inspect the same lazy capability snapshot.
  window.__cardinalCapabilities = {
    snapshot: () => capabilityState.data,
    catalogue: () => capabilityEntries(),
    refresh: () => loadCapabilities(true),
    insert: (id) => insertCapabilityPrompt(capabilityEntries().find((entry) => entry.id === id)),
    shareCurrent: shareCurrentCapability,
    open: () => { if (typeof openContextSheet === "function") return openContextSheet(currentSessionId); return false; },
  };
