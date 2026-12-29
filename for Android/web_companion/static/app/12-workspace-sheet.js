  // ---- Workspace sheet: switch or create a workspace from the composer ------------------------
  // A conversation belongs to one workspace; the chip next to the model chip lists workspaces and
  // lets the user attach or create one mid-chat without opening settings. All state stays in the
  // existing catalog endpoints and workspace switching code (10-workspaces.js).
  let workspaceSheetBusy = false;
  let workspaceSheetPicking = false;

  function renderWorkspaceSheetChip() {
    const current = workspaces.find(item => item.id === currentWorkspaceId);
    if (elements.workspaceBarLabel) elements.workspaceBarLabel.textContent = current?.name || t("默认工作区");
    if (elements.workspaceBar) elements.workspaceBar.title = current?.path ? t("工作区：{0}", current.path) : t("切换或新建工作区");
  }

  function syncWorkspaceSheetControls() {
    const busy = workspaceSheetBusy || workspaceSaving || workspacePicking || restartPending;
    const sheet = elements.workspaceSheet;
    if (!sheet) return;
    const name = elements.workspaceSheetName?.value.trim() || "";
    const folder = elements.workspaceSheetFolder?.value.trim() || "";
    if (elements.btnWorkspaceSheetCreate) {
      elements.btnWorkspaceSheetCreate.disabled = busy || !name || !folder || isLoadingSession || isUploading || isPreparingSubmission || localDeviceTesting || (!!activeTask && !activeTask.id);
    }
    for (const input of [elements.workspaceSheetName, elements.workspaceSheetFolder]) if (input) input.disabled = busy;
    if (elements.workspaceSheetCreateDirectory) elements.workspaceSheetCreateDirectory.disabled = busy;
    if (elements.btnWorkspaceSheetPick) {
      elements.btnWorkspaceSheetPick.hidden = typeof bridge?.pickWorkspaceFolder !== "function";
      elements.btnWorkspaceSheetPick.disabled = busy;
    }
    if (elements.btnWorkspaceSheetSuggest) {
      elements.btnWorkspaceSheetSuggest.hidden = typeof bridge?.recommendedWorkspaceFolder !== "function";
      elements.btnWorkspaceSheetSuggest.disabled = busy;
    }
    if (elements.workspaceSheetList) {
      elements.workspaceSheetList.querySelectorAll("button[data-workspace-id]").forEach((button) => {
        button.disabled = busy || isLoadingSession || isUploading || isPreparingSubmission || restartPending || localDeviceTesting || (!!activeTask && !activeTask.id);
      });
    }
  }

  function renderWorkspaceSheet() {
    if (!elements.workspaceSheetList) return;
    elements.workspaceSheetList.replaceChildren();
    for (const workspace of workspaces) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "workspace-sheet-row";
      button.dataset.workspaceId = workspace.id;
      button.setAttribute("role", "radio");
      button.setAttribute("aria-checked", String(workspace.id === currentWorkspaceId));
      const text = document.createElement("span");
      const name = document.createElement("strong");
      const folder = document.createElement("small");
      name.textContent = workspace.name || workspace.path;
      folder.textContent = workspace.path;
      text.append(name, folder);
      const check = document.createElement("span");
      check.innerHTML = icon(workspace.id === currentWorkspaceId ? "check" : "chevron-right");
      button.append(text, check);
      button.addEventListener("click", async () => {
        if (workspaceSheetBusy) return;
        if (workspace.id === currentWorkspaceId) { closeWorkspaceSheet(); return; }
        workspaceSheetBusy = true;
        syncWorkspaceSheetControls();
        try {
          if (await switchWorkspace(workspace.id)) closeWorkspaceSheet();
        } finally {
          workspaceSheetBusy = false;
          if (!disposed) syncWorkspaceSheetControls();
        }
      });
      elements.workspaceSheetList.appendChild(button);
    }
    if (!workspaces.length) {
      const empty = document.createElement("p");
      empty.className = "setting-hint";
      empty.textContent = t("还没有工作区，在下面新建一个。");
      elements.workspaceSheetList.appendChild(empty);
    }
    syncWorkspaceSheetControls();
  }

  function openWorkspaceSheet() {
    if (disposed || layerOpen(elements.workspaceSheet)) return;
    if (layerOpen(elements.settingsOverlay)) closeMenu();
    if (typeof closeModelSheet === "function") closeModelSheet({ instant: true, keepFocus: true });
    if (typeof closeContextSheet === "function") closeContextSheet();
    pageStatus(elements.workspaceSheetStatus, "");
    renderWorkspaceSheet();
    showLayer(elements.workspaceSheet);
    elements.workspaceBar.setAttribute("aria-expanded", "true");
    haptic();
  }

  function closeWorkspaceSheet(options = {}) {
    if (!layerOpen(elements.workspaceSheet)) return false;
    elements.workspaceBar.setAttribute("aria-expanded", "false");
    if (options.instant) {
      motionApi()?.stop(elements.workspaceSheet);
      elements.workspaceSheet.hidden = true;
      delete elements.workspaceSheet.dataset.leaving;
    } else {
      hideLayer(elements.workspaceSheet, (motion) => [
        motion.play(elements.workspaceSheetPanel, [{ transform: "none" }, { transform: "translateY(102%)" }], { duration: 230, easing: "cubic-bezier(.4, 0, .9, .55)", fill: "forwards" }),
        motion.play(elements.workspaceSheetBackdrop, [{ opacity: 1 }, { opacity: 0 }], { duration: 200, easing: "ease-out", fill: "forwards" }),
      ]);
    }
    elements.workspaceBar.focus({ preventScroll: true });
    return true;
  }

  async function createWorkspaceFromSheet(event) {
    event?.preventDefault();
    if (workspaceSheetBusy || elements.btnWorkspaceSheetCreate.disabled) return;
    const payload = {
      name: elements.workspaceSheetName.value.trim(),
      path: elements.workspaceSheetFolder.value.trim(),
      create: elements.workspaceSheetCreateDirectory.checked,
    };
    workspaceSheetBusy = true;
    syncWorkspaceSheetControls();
    pageStatus(elements.workspaceSheetStatus, t("创建中..."));
    try {
      const data = await apiJson("/mobile/workspaces", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
      const workspace = data.workspace || data;
      if (!workspace?.id || typeof workspace.path !== "string") throw new Error(t("服务未返回工作区"));
      workspaces = [...workspaces.filter(item => item.id !== workspace.id), workspace];
      elements.workspaceSheetName.value = "";
      elements.workspaceSheetFolder.value = "";
      elements.workspaceSheetCreateDirectory.checked = false;
      workspaceSheetBusy = false;
      const switched = await switchWorkspace(workspace.id);
      renderWorkspaceNavigation();
      try { bridge?.refreshWorkspaceDocuments?.(); } catch { /* The app file page remains available. */ }
      if (switched) {
        closeWorkspaceSheet();
        notice(t("已切换到工作区「{0}」", workspace.name || workspace.path), "info");
      } else {
        pageStatus(elements.workspaceSheetStatus, t("已创建工作区，但切换失败；请先在设置里检查"), true);
      }
    } catch (error) {
      if (!disposed) pageStatus(elements.workspaceSheetStatus, t("创建工作区失败: {0}", error.message), true);
    } finally {
      workspaceSheetBusy = false;
      if (!disposed) { renderWorkspaceSheet(); syncWorkspaceSheetControls(); }
    }
  }

  elements.workspaceBar?.addEventListener("click", openWorkspaceSheet);
  elements.workspaceSheetBackdrop?.addEventListener("click", () => closeWorkspaceSheet());
  elements.btnWorkspaceSheetClose?.addEventListener("click", () => closeWorkspaceSheet());
  elements.workspaceSheetForm?.addEventListener("submit", createWorkspaceFromSheet);
  for (const input of [elements.workspaceSheetName, elements.workspaceSheetFolder]) {
    input?.addEventListener("input", syncWorkspaceSheetControls);
  }
  elements.btnWorkspaceSheetManage?.addEventListener("click", () => {
    closeWorkspaceSheet({ instant: true });
    openMenu();
    setSettingsPage("workspaces");
  });
  elements.btnWorkspaceSheetSuggest?.addEventListener("click", () => {
    if (!elements.btnWorkspaceSheetSuggest || elements.btnWorkspaceSheetSuggest.disabled) return;
    try {
      const result = JSON.parse(bridge.recommendedWorkspaceFolder(elements.workspaceSheetName.value.trim()));
      if (!result.ok || typeof result.path !== "string" || !result.path) throw new Error(localizeError(result.error) || t("无法读取公共文档目录"));
      elements.workspaceSheetFolder.value = result.path;
      elements.workspaceSheetCreateDirectory.checked = true;
      pageStatus(elements.workspaceSheetStatus, t("已填入公共目录建议；点击创建工作区后保存"));
    } catch (error) {
      pageStatus(elements.workspaceSheetStatus, error.message, true);
    }
    syncWorkspaceSheetControls();
  });
  elements.btnWorkspaceSheetPick?.addEventListener("click", () => {
    if (!elements.btnWorkspaceSheetPick || elements.btnWorkspaceSheetPick.disabled) return;
    try {
      const result = JSON.parse(bridge.pickWorkspaceFolder());
      if (!result.ok) throw new Error(localizeError(result.error) || t("无法选择文件夹"));
      workspaceSheetPicking = true;
      syncWorkspaceSheetControls();
    } catch (error) {
      pageStatus(elements.workspaceSheetStatus, error.message, true);
    }
  });
  window.addEventListener("agent-workspace-folder-selected", (event) => {
    if (!workspaceSheetPicking) return;
    workspaceSheetPicking = false;
    const result = event.detail;
    if (result?.path) elements.workspaceSheetFolder.value = result.path;
    pageStatus(elements.workspaceSheetStatus, localizeError(result?.error) || "", !!result?.error);
    syncWorkspaceSheetControls();
  });
  elements.workspaceBar?.addEventListener("keydown", (event) => {
    if (event.key === "Escape") closeWorkspaceSheet();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && layerOpen(elements.workspaceSheet)) closeWorkspaceSheet();
  });
