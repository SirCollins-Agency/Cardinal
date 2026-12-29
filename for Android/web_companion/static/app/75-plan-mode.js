
  // ---- Optional execution constraints: read-only / plan-first (2.4) ----------------------------
  // The normal surface is one general assistant: Act is the neutral default and works under the
  // current permission. Read-only (answer) and plan-first remain optional constraints in the
  // context sheet; they send the plan_mode / answer_mode flags so the engine gives only read-only
  // tools, and a finished plan offers one tap to carry it out. The booleans stay for compatibility.
  let executionMode = "act";
  let planMode = false;
  let answerMode = false;
  function executionModeLabel(mode = executionMode) {
    return mode === "answer" ? t("回答") : mode === "plan" ? t("计划") : t("执行");
  }
  function executionModeSummary(mode = executionMode) {
    return mode === "answer" ? t("只查看和回答，不改动任何内容")
      : mode === "plan" ? t("只查看、不改动，先给出计划，批准后再执行")
      : t("按当前权限直接执行");
  }

  function syncPlanChip() {
    for (const [id, mode] of [["btnExecAnswer", "answer"], ["btnPlanChip", "plan"], ["btnExecAct", "act"]]) {
      const button = $(id);
      if (!button) continue;
      button.setAttribute("aria-pressed", String(executionMode === mode));
      button.classList.toggle("active", executionMode === mode);
      button.dataset.mode = mode;
      button.disabled = !!activeTask || restartPending;
    }
    if (typeof renderContextReceipt === "function") renderContextReceipt();
    if (typeof updateContextSheetSummary === "function") updateContextSheetSummary();
  }

  function setExecutionMode(mode, { silent = false } = {}) {
    if (!["answer", "plan", "act"].includes(mode)) mode = "act";
    const changed = mode !== executionMode;
    executionMode = mode;
    planMode = mode === "plan";
    answerMode = mode === "answer";
    syncPlanChip();
    if (!silent && changed) {
      haptic(14);
      if (mode === "plan") notice(t("计划模式：AI 只查看、不改动，先给出计划，你批准后再执行"), "info");
      else if (mode === "answer") notice(t("回答模式：AI 只查看和回答，不改动任何内容"), "info");
      else notice(t("执行模式：按当前权限直接执行"), "info");
    }
    return changed;
  }

  function selectExecutionMode(mode) {
    if (activeTask || restartPending) return;
    setExecutionMode(executionMode === mode && mode !== "act" ? "act" : mode);
  }

  // Under a finished plan: one button that carries it out (plan mode then turns off).
  function offerPlanExecution(task) {
    if (!task?.planMode || task.answerMode || !task.card || task.card.querySelector(".plan-approve")) return;
    const button = document.createElement("button");
    button.type = "button";
    button.className = "button-primary plan-approve";
    button.innerHTML = icon("check");
    button.append(t("按计划执行"));
    button.addEventListener("click", () => {
      setExecutionMode("act", { silent: true });
      button.disabled = true;
      void sendPrompt(t("按上面的计划执行。"));
    });
    task.card.appendChild(button);
  }

  $("btnExecAnswer").addEventListener("click", () => selectExecutionMode("answer"));
  $("btnPlanChip").addEventListener("click", () => selectExecutionMode("plan"));
  $("btnExecAct").addEventListener("click", () => selectExecutionMode("act"));
  syncPlanChip();

  // ---- Gateway headers and backup keys for the current provider (2.0) ----------------------
  async function loadProviderExtras() {
    try {
      const value = await apiJson("/mobile/provider/extras");
      if (disposed) return;
      const parts = [];
      if (value.header_names?.length) parts.push(t("请求头：{0}", value.header_names.join(" / ")));
      if (value.backup_keys) parts.push(t("备用 Key {0} 个", value.backup_keys));
      $("providerExtrasState").textContent = parts.length ? t("已设置 · {0}", parts.join(" · ")) : t("还没有设置");
    } catch { if (!disposed) $("providerExtrasState").textContent = ""; }
  }
  $("btnSaveProviderExtras").addEventListener("click", async () => {
    const status = $("providerExtrasStatus");
    const headers = {};
    for (const line of $("providerHeaders").value.split("\n").map((item) => item.trim()).filter(Boolean)) {
      const split = line.indexOf(":");
      if (split < 1) { status.textContent = t("请求头要写成「名称: 值」：{0}", line); return; }
      headers[line.slice(0, split).trim()] = line.slice(split + 1).trim();
    }
    const keys = $("providerKeys").value.split("\n").map((item) => item.trim()).filter(Boolean);
    try {
      await apiJson("/mobile/provider/extras", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ headers, keys }) });
      $("providerHeaders").value = "";
      $("providerKeys").value = "";
      status.textContent = t("已保存，重启引擎后生效");
      void loadProviderExtras();
    } catch (error) { status.textContent = t("保存失败：{0}", error.message); }
  });
  new MutationObserver(() => { if (!disposed && !elements.settingsModel.hidden) void loadProviderExtras(); })
    .observe(elements.settingsModel, { attributes: true, attributeFilter: ["hidden"] });
