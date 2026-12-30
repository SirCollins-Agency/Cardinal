  // ---- Background side threads (2.5) ------------------------------------------------------------
  // Delegating a message or a new request runs it in its own conversation and task, without
  // switching the open thread. It is tracked by the existing backgroundTasks/watchTask machinery,
  // appears in the drawer while running, and reports completion through the normal notice.
  let sideThreadBusy = false;

  function openSideThreadSheet(text = "") {
    const sheet = $("sideThreadSheet");
    if (!sheet || disposed) return false;
    if (layerOpen(sheet)) { if (text) $("sideThreadPrompt").value = text.slice(0, 4000); return true; }
    if (typeof closeContextSheet === "function") closeContextSheet();
    if (typeof closeModelSheet === "function") closeModelSheet({ instant: true, keepFocus: true });
    if (typeof closeAttachMenu === "function") closeAttachMenu();
    $("sideThreadPrompt").value = String(text || "").trim().slice(0, 4000);
    pageStatus($("sideThreadStatus"), "");
    if (window.MobileMotion) window.MobileMotion.enter(sheet.querySelector(".action-sheet-panel"), { transform: "translateY(24px)" }, { spring: "snappy" });
    sheet.hidden = false;
    elements.appShell.inert = true;
    $("sideThreadPrompt").focus({ preventScroll: true });
    haptic(8);
    return true;
  }

  function closeSideThreadSheet() {
    const sheet = $("sideThreadSheet");
    if (!sheet || sheet.hidden) return false;
    sheet.hidden = true;
    elements.appShell.inert = false;
    pageStatus($("sideThreadStatus"), "");
    $("btnStartSideThread").disabled = false;
    sideThreadBusy = false;
    return true;
  }

  function startSideThread(text = "") {
    if (disposed) return false;
    if (setupNeeded()) {
      notice(t("先连接一个模型，再交给后台线程。"), "info");
      openInlineSetup("send");
      return false;
    }
    if (restartPending || !settingsAvailable) { notice(t("引擎正在准备，稍后再试。"), "info"); return false; }
    return openSideThreadSheet(text);
  }

  async function submitSideThread() {
    const sheet = $("sideThreadSheet");
    const status = $("sideThreadStatus");
    const button = $("btnStartSideThread");
    const prompt = $("sideThreadPrompt").value.trim();
    if (sideThreadBusy || !sheet || sheet.hidden) return;
    if (!prompt) { pageStatus(status, t("先写下要处理什么。"), true); $("sideThreadPrompt").focus(); return; }
    if (setupNeeded()) {
      closeSideThreadSheet();
      openInlineSetup("send");
      return;
    }
    if (restartPending || !settingsAvailable) { pageStatus(status, t("引擎正在准备，稍后再试。"), true); return; }
    sideThreadBusy = true;
    button.disabled = true;
    pageStatus(status, t("正在创建后台线程…"));
    try {
      const shortPrompt = prompt.replace(/\s+/g, " ").slice(0, 24);
      const title = t("后台线程：{0}", shortPrompt).slice(0, 120);
      const created = await apiJson("/sessions", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title, ...(currentWorkspaceId ? { workspace_id: currentWorkspaceId } : {}) }),
      });
      if (disposed) return;
      if (!created?.id) throw new Error(t("服务未返回有效会话 ID"));
      if (!sessions.some((item) => item.id === created.id)) {
        sessions.push({
          ...created,
          ...(currentWorkspaceId && !created.workspace_id ? { workspace_id: currentWorkspaceId } : {}),
          updated_at: created.updated_at || new Date().toISOString(),
        });
      }
      pageStatus(status, t("正在提交后台任务…"));
      const payload = {
        session_id: created.id, prompt, model: settings.model, reasoning_effort: settings.reasoning_effort,
        ...(planMode ? { plan_mode: true } : {}), ...(answerMode ? { answer_mode: true } : {}),
      };
      const result = await submitAfterEngineRecovery("/mobile/tasks", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const taskId = result.task?.task_id;
      if (!taskId) throw new Error(t("服务未返回有效任务 ID"));
      const task = makeTask({
        task_id: taskId, session_id: created.id, state: result.task?.state || "queued",
        model: settings.model, reasoning_effort: settings.reasoning_effort,
        plan_mode: planMode === true, answer_mode: answerMode === true,
      }, prompt);
      task.background = true;
      task.title = title;
      task.prompt = prompt;
      task.inputText = prompt;
      backgroundTasks.set(created.id, task);
      closeSideThreadSheet();
      $("sideThreadPrompt").value = "";
      renderSessionNavigation();
      syncControls();
      notice(t("已交给后台线程：{0}", title), "info");
      haptic(16);
      void watchTask(task);
    } catch (error) {
      if (!disposed) pageStatus(status, t("创建后台线程失败：{0}", error.message), true);
    } finally {
      sideThreadBusy = false;
      if (!disposed) button.disabled = false;
    }
  }

  $("sideThreadSheet")?.addEventListener("click", (event) => { if (event.target === $("sideThreadSheet")) closeSideThreadSheet(); });
  $("btnCloseSideThread")?.addEventListener("click", () => closeSideThreadSheet());
  $("btnStartSideThread")?.addEventListener("click", () => void submitSideThread());
  $("sideThreadPrompt")?.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) { event.preventDefault(); void submitSideThread(); }
  });
