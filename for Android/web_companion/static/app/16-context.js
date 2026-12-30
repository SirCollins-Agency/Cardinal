  // ---- Context receipt and per-conversation context editor (2.3) --------------------------------
  // A conversation can carry a consent-based Charter, Brief and Outcome. They live in session-meta
  // and are injected only while consent is on. The composer chip shows model, execution mode and
  // context state; its sheet edits them and lists what is in play for this turn.
  let contextSheetSessionId = null;

  function contextEntry(sessionId = currentSessionId) {
    const entry = sessionId ? sessionMeta.context?.[sessionId] : null;
    return entry && typeof entry === "object" ? entry : null;
  }
  function contextFields(entry) {
    return {
      charter: typeof entry?.charter === "string" ? entry.charter : "",
      brief: typeof entry?.brief === "string" ? entry.brief : "",
      outcome: typeof entry?.outcome === "string" ? entry.outcome : "",
    };
  }
  function contextActive(entry) {
    if (!entry || entry.consent !== true) return false;
    const fields = contextFields(entry);
    return Boolean(fields.charter.trim() || fields.brief.trim() || fields.outcome.trim());
  }
  function contextDraftActive() {
    const sheet = $("contextSheet");
    if (!sheet || sheet.hidden || !$("contextConsent").checked) return false;
    return Boolean($("contextCharter").value.trim() || $("contextBrief").value.trim() || $("contextOutcome").value.trim());
  }
  function contextKnowledgeSummary() {
    const stored = $("btnKnowledgeChip")?.dataset.summary;
    if (stored) return stored;
    const label = $("knowledgeChipLabel")?.textContent?.trim();
    return label || t("不用知识库");
  }
  function contextAttachmentsSummary() {
    return attachments.length ? t("{0} 个附件", attachments.length) : t("无附件");
  }
  function contextModeLabel() {
    return typeof executionModeLabel === "function" ? executionModeLabel() : "";
  }
  function contextModelLabel() {
    const model = settings.model || t("未配置模型");
    return typeof isLocalModel === "function" && isLocalModel() ? t("{0}（本机）", model) : model;
  }
  function contextPlanStatus() {
    if (activeTask?.planMode) return t("正在制定计划");
    if (contextModeLabel() === t("计划")) return t("先计划，批准后执行");
    return t("未开启");
  }
  function renderContextReceipt() {
    const chip = $("btnContextReceipt");
    if (!chip) return;
    const active = contextActive(contextEntry()) || contextDraftActive();
    const mode = contextModeLabel();
    const model = contextModelLabel();
    const label = $("contextReceiptLabel");
    if (label) label.textContent = `${mode} · ${model} · ${active ? t("上下文已开") : t("上下文未开")}`;
    chip.dataset.consent = String(active);
    chip.title = t("上下文与执行：{0} · 模型 {1} · {2}", mode, model, active ? t("上下文已开") : t("上下文未开"));
    chip.setAttribute("aria-label", t("上下文与执行摘要：{0}", chip.title));
  }
  function updateContextSheetSummary() {
    const list = $("contextReceiptSummary");
    if (!list) return;
    const sessionId = contextSheetSessionId || currentSessionId;
    const entry = contextEntry(sessionId);
    const session = sessions.find((item) => item.id === sessionId);
    const editing = $("contextSheet") && !$("contextSheet").hidden;
    const consent = editing ? $("contextConsent").checked : entry?.consent === true;
    const filled = editing
      ? [$("contextCharter").value, $("contextBrief").value, $("contextOutcome").value].filter((value) => value.trim()).length
      : Object.values(contextFields(entry)).filter((value) => value.trim()).length;
    const rows = [
      [t("会话"), session?.title || t("未命名会话")],
      [t("模型"), contextModelLabel()],
      [t("执行方式"), `${contextModeLabel()} · ${typeof executionModeSummary === "function" ? executionModeSummary() : ""}`],
      [t("计划状态"), contextPlanStatus()],
      [t("本次对话上下文"), consent ? t("已同意 · {0} 项已填写", filled) : t("未同意 · 不发送")],
      [t("知识库"), contextKnowledgeSummary()],
      [t("附件"), contextAttachmentsSummary()],
    ];
    list.replaceChildren();
    for (const [name, value] of rows) {
      const term = document.createElement("dt");
      term.textContent = name;
      const detail = document.createElement("dd");
      detail.textContent = value;
      list.append(term, detail);
    }
  }
  function fillContextSheet(entry) {
    const fields = contextFields(entry);
    $("contextConsent").checked = entry?.consent === true;
    $("contextCharter").value = fields.charter;
    $("contextBrief").value = fields.brief;
    $("contextOutcome").value = fields.outcome;
  }
  function openContextSheet(sessionId = currentSessionId) {
    if (disposed || !sessionId) return false;
    if (typeof closeAttachMenu === "function") closeAttachMenu();
    if (typeof closeSessionSheet === "function") closeSessionSheet();
    contextSheetSessionId = sessionId;
    const sheet = $("contextSheet");
    fillContextSheet(contextEntry(sessionId));
    pageStatus($("contextSheetStatus"), "");
    updateContextSheetSummary();
    if (typeof renderCapabilityPalette === "function") renderCapabilityPalette();
    if (typeof loadCapabilities === "function") void loadCapabilities();
    if (window.MobileMotion && sheet.hidden) window.MobileMotion.enter(sheet.querySelector(".action-sheet-panel"), { transform: "translateY(24px)" }, { spring: "snappy" });
    sheet.hidden = false;
    return true;
  }
  function closeContextSheet() {
    const sheet = $("contextSheet");
    if (!sheet || sheet.hidden) return false;
    sheet.hidden = true;
    contextSheetSessionId = null;
    // Drop any unsaved draft from the receipt chip so it reflects what is actually saved.
    renderContextReceipt();
    return true;
  }
  async function saveContextSheet() {
    const sessionId = contextSheetSessionId || currentSessionId;
    if (!sessionId) return;
    const consent = $("contextConsent").checked;
    const charter = $("contextCharter").value.trim();
    const brief = $("contextBrief").value.trim();
    const outcome = $("contextOutcome").value.trim();
    if (consent && !(charter || brief || outcome)) {
      pageStatus($("contextSheetStatus"), t("请至少填写一项上下文内容，或关闭使用开关。"), true);
      $("contextCharter").focus();
      return;
    }
    const status = $("contextSheetStatus");
    const button = $("btnSaveContext");
    button.disabled = true;
    pageStatus(status, t("正在保存上下文…"));
    try {
      const value = await apiJson("/mobile/session-meta/context", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: sessionId, context: { consent, charter, brief, outcome } }),
      });
      if (disposed) return;
      setSessionMeta(value);
      if (contextSheetSessionId !== sessionId) return;
      pageStatus(status, consent ? t("上下文已保存；已同意随本对话发送。") : t("上下文已保存；未开启使用，不会发送。"));
      updateContextSheetSummary();
      renderContextReceipt();
    } catch (error) {
      if (!disposed) pageStatus(status, error.message, true);
    } finally { if (!disposed) button.disabled = false; }
  }
  async function clearContextSheet() {
    const sessionId = contextSheetSessionId || currentSessionId;
    if (!sessionId) return;
    const status = $("contextSheetStatus");
    const button = $("btnClearContext");
    button.disabled = true;
    try {
      const value = await apiJson("/mobile/session-meta/context/clear", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: sessionId }),
      });
      if (disposed) return;
      setSessionMeta(value);
      if ($("contextSheet").hidden) { renderContextReceipt(); return; }
      fillContextSheet(null);
      pageStatus(status, t("上下文已清空，不再随本对话发送。"));
      updateContextSheetSummary();
      renderContextReceipt();
    } catch (error) {
      if (!disposed) pageStatus(status, error.message, true);
    } finally { if (!disposed) button.disabled = false; }
  }
  $("btnContextReceipt").addEventListener("click", () => openContextSheet(currentSessionId));
  $("btnContextOpenModel")?.addEventListener("click", () => {
    closeContextSheet();
    if (setupNeeded() && openInlineSetup()) return;
    openModelSheet();
  });
  $("btnContextOpenWorkspace")?.addEventListener("click", () => {
    closeContextSheet();
    openWorkspaceSheet();
  });
  $("btnContextOpenAttach")?.addEventListener("click", () => {
    closeContextSheet();
    if (typeof closeAttachMenu === "function") closeAttachMenu();
    elements.btnAttach?.click();
    elements.btnAttach?.focus?.({ preventScroll: true });
  });
  $("contextSheet").addEventListener("click", (event) => { if (event.target === $("contextSheet")) closeContextSheet(); });
  $("btnSaveContext").addEventListener("click", () => void saveContextSheet());
  $("btnClearContext").addEventListener("click", () => void clearContextSheet());
  for (const id of ["contextConsent", "contextCharter", "contextBrief", "contextOutcome"]) {
    $(id).addEventListener(id === "contextConsent" ? "change" : "input", () => {
      updateContextSheetSummary();
      if (contextSheetSessionId === currentSessionId) renderContextReceipt();
    });
  }
  window.addEventListener("agent-session-changed", () => {
    renderContextReceipt();
    void loadSessionMeta();
  });
  window.addEventListener("agent-knowledge-changed", () => renderContextReceipt());
  window.addEventListener("agent-knowledge-rendered", () => renderContextReceipt());
