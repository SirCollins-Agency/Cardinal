  // Put back what a task made or changed: first ask the engine what would happen, then confirm. A file
  // changed again since (by a later task or by hand) is left alone.
  async function undoTaskFiles(taskId, paths, button, status, panel) {
    button.disabled = true;
    const ask = (apply, chosen) => apiJson("/mobile/task-files/undo", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ task_id: taskId, paths: chosen, apply }) });
    try {
      const preview = (await ask(false, paths)).files || [];
      const doable = preview.filter((item) => !item.reason);
      const kept = preview.length - doable.length;
      if (!doable.length) {
        status.textContent = kept ? t("没法撤销：这些文件在这次任务之后又被改过，或者没有留下改动前的版本") : t("这次任务没有可以撤销的文件改动");
        return;
      }
      const lines = doable.map((item) => (item.action === "remove" ? t("删掉新建的 {0}", item.path) : t("把 {0} 恢复成任务前的样子", item.path)));
      if (!window.confirm(t("撤销这些改动？\n{0}\n现在的内容会先另存一份。", lines.join("\n")))) return;
      const done = ((await ask(true, doable.map((item) => item.path))).files || []).filter((item) => !item.reason);
      for (const item of done) panel.querySelector(`.artifact-row[data-artifact-path="${CSS.escape(item.path)}"]`)?.classList.add("undone");
      status.textContent = t("已撤销 {0} 个文件", done.length) + (kept ? t("；{0} 个文件之后又被改过，没有动", kept) : "");
      haptic(16);
    } catch (error) {
      status.textContent = t("撤销失败：{0}", error.message);
    } finally { button.disabled = false; }
  }

  function renderTaskArtifacts(container, payload, taskId = "") {
    const files = taskArtifacts(payload.artifacts);
    const existing = [...container.querySelectorAll(".task-artifacts")].find(panel => panel.dataset.artifactTask === taskId);
    if (!files.length && !payload.artifacts_error && !payload.artifacts_truncated) { existing?.remove(); return; }
    const panel = existing || document.createElement("section");
    panel.className = "task-artifacts";
    panel.dataset.artifactTask = taskId;
    panel.setAttribute("aria-label", t("生成文件"));
    panel.replaceChildren();
    const heading = document.createElement("h3");
    heading.textContent = t("生成文件{0}", files.length ? ` · ${files.length}` : "");
    panel.appendChild(heading);
    const workspaceId = payload.workspaceId || workspaceOfSession(payload.session_id || currentSessionId) || currentWorkspaceId;
    // Long lists collapse after the first few files so a big task does not bury the conversation.
    const collapsedAfter = files.length > 4 ? 3 : files.length;
    const expanded = panel.dataset.expanded === "true";
    files.forEach((artifact, index) => {
      const file = { ...artifact, workspaceId };
      const row = document.createElement("div");
      row.className = "artifact-row";
      row.dataset.artifactPath = file.path;
      if (index >= collapsedAfter) row.classList.add("artifact-extra");
      const open = document.createElement("button");
      open.type = "button";
      open.className = "artifact-link";
      open.dataset.fileAction = "open";
      open.title = t("打开 {0}", file.path);
      open.innerHTML = icon("file-text");
      const label = document.createElement("span");
      const name = document.createElement("strong");
      name.textContent = typeof file.name === "string" && file.name ? file.name : file.path.split("/").pop();
      const metadata = document.createElement("small");
      metadata.textContent = `${file.path} · ${formatBytes(file.size)}${file.state === "modified" ? t(" · 已修改") : ""}`;
      label.append(name, metadata);
      open.appendChild(label);
      const status = document.createElement("p");
      status.className = "page-status artifact-status";
      status.setAttribute("role", "status");
      open.addEventListener("click", () => artifactAction(file, "open", open, status));
      row.appendChild(open);
      const actions = [["share", "share-2", t("分享文件")], ["save", "download", t("另存文件")]];
      if (inlineEditable.test(file.path) || /text\/|application\/(json|xml|yaml|javascript)/i.test(file.mime_type || file.mime || "")) {
        actions.push(["edit", "pencil", t("直接编辑")]);
      }
      // A page the agent made can live on the home screen as a small tool (41-home-tools.js).
      if (/\.html?$/i.test(file.path) && canMakeHomeTools()) {
        actions.push(["home_tool", "app-window", t("添加到桌面")]);
        row.classList.add("with-home-tool");
      }
      // What the task made or changed can be put back as it was before (mobile_task_undo).
      if (taskId) actions.push(["undo", "rotate-ccw", file.state === "modified" ? t("撤销对这个文件的修改") : t("撤销：删掉这个新建的文件")]);
      row.style.setProperty("--artifact-actions", String(actions.length));
      for (const [action, glyph, title] of actions) {
        const button = actionButton(glyph, title, "data-file-action", action);
        button.addEventListener("click", () => (action === "undo" ? undoTaskFiles(taskId, [file.path], button, status, panel)
          : action === "edit" ? void openInlineArtifactEditor(row, file, status)
          : artifactAction(file, action, button, status)));
        row.appendChild(button);
      }
      row.appendChild(status);
      panel.appendChild(row);
    });
    panel.classList.toggle("collapsed", collapsedAfter < files.length && !expanded);
    if (collapsedAfter < files.length) {
      const toggle = document.createElement("button");
      toggle.type = "button";
      toggle.className = "text-action artifact-toggle";
      const label = () => panel.classList.contains("collapsed") ? t("显示全部 {0} 个文件", files.length) : t("收起");
      toggle.textContent = label();
      toggle.setAttribute("aria-expanded", String(!panel.classList.contains("collapsed")));
      toggle.addEventListener("click", () => {
        const collapse = !panel.classList.contains("collapsed");
        panel.classList.toggle("collapsed", collapse);
        panel.dataset.expanded = String(!collapse);
        toggle.textContent = label();
        toggle.setAttribute("aria-expanded", String(!collapse));
      });
      panel.appendChild(toggle);
    }
    if (taskId && files.length > 1) {
      const undoAll = document.createElement("button");
      undoAll.type = "button";
      undoAll.className = "text-action artifact-undo-all";
      undoAll.textContent = t("撤销这次的全部改动");
      const status = document.createElement("p");
      status.className = "page-status artifact-status";
      status.setAttribute("role", "status");
      undoAll.addEventListener("click", () => undoTaskFiles(taskId, null, undoAll, status, panel));
      panel.append(undoAll, status);
    }
    if (payload.artifacts_error || payload.artifacts_truncated) {
      const warning = document.createElement("p");
      warning.className = "page-status error";
      // The engine's reason is an English diagnostic; the user is told what it means for them.
      warning.textContent = payload.artifacts_error ? t("有些输出文件没能自动列出，请到工作区查看") : t("文件较多，部分文件可在工作区查看");
      if (payload.artifacts_error) warning.title = String(payload.artifacts_error);
      panel.appendChild(warning);
    }
    if (!existing) container.insertBefore(panel, container.querySelector(".card-action-bar"));
  }

  // ```mermaid blocks become diagrams once a reply is complete. The renderer is a large separate file,
  // fetched the first time a diagram appears; results are cached so later re-renders cost nothing.
  const diagramCache = new Map();
  let diagramLoader = null;
  function loadDiagramRenderer() {
    if (window.MobileMermaid) return Promise.resolve(window.MobileMermaid);
    if (!diagramLoader) diagramLoader = new Promise((resolve, reject) => {
      const script = document.createElement("script");
      let settled = false;
      const fail = (message) => {
        if (settled) return;
        settled = true;
        window.clearTimeout(timer);
        script.remove();
        diagramLoader = null;
        reject(new Error(message));
      };
      const timer = window.setTimeout(() => fail("diagram renderer timed out"), 15000);
      script.src = `/static/mobile-mermaid.js?token=${encodeURIComponent(token)}`;
      script.onload = () => {
        if (settled) return;
        if (!window.MobileMermaid) { fail("diagram renderer missing"); return; }
        settled = true;
        window.clearTimeout(timer);
        resolve(window.MobileMermaid);
      };
      script.onerror = () => fail("diagram renderer unavailable");
      document.head.appendChild(script);
    });
    return diagramLoader;
  }

  // The drawing as a picture of its own. A model's diagram is untrusted and this page holds the
  // AndroidBridge: as an image the SVG cannot run anything or load anything, whatever slips past the
  // renderer's sanitizer. Null when it has no usable size.
  function diagramImage(svg) {
    // HTML labels are not XML (<br>): such a drawing goes through the HTML parser instead.
    const parser = new DOMParser();
    const xml = parser.parseFromString(svg, "image/svg+xml");
    const element = xml.querySelector("parsererror") ? parser.parseFromString(svg, "text/html").querySelector("svg") : xml.documentElement;
    const box = (element?.getAttribute("viewBox") || "").split(/[\s,]+/).map(Number);
    if (!element || box.length !== 4 || box.some((value) => !Number.isFinite(value)) || box[2] <= 0 || box[3] <= 0) return null;
    // "100%" gives an image no size of its own.
    const width = Math.ceil(box[2]);
    const height = Math.ceil(box[3]);
    element.setAttribute("width", String(width));
    element.setAttribute("height", String(height));
    element.removeAttribute("style");
    return { src: `data:image/svg+xml;charset=utf-8,${encodeURIComponent(new XMLSerializer().serializeToString(element))}`, width, height };
  }

  function renderDiagram(wrapper, source) {
    const dark = preferences.theme === "dark" || (preferences.theme === "system" && darkSchemeQuery?.matches === true);
    const key = `${dark ? "dark" : "light"}\n${source}`;
    const show = (image) => {
      if (!wrapper.isConnected || !image) return;
      const diagram = document.createElement("div");
      diagram.className = "diagram";
      const picture = document.createElement("img");
      picture.src = image.src;
      picture.width = image.width;
      picture.height = image.height;
      picture.alt = t("图表");
      diagram.append(picture);
      wrapper.classList.add("has-diagram");
      wrapper.insertBefore(diagram, wrapper.querySelector("pre"));
    };
    if (diagramCache.has(key)) { show(diagramCache.get(key)); return; }
    loadDiagramRenderer()
      .then((renderer) => renderer.render(source, dark))
      .then((svg) => { const image = diagramImage(svg); diagramCache.set(key, image); show(image); })
      // A diagram the renderer rejects or cannot load stays visible as its source code.
      .catch(() => { wrapper.dataset.diagramFallback = "source"; diagramCache.set(key, ""); });
  }

  function decorateMarkdown(body, final = true) {
    body.querySelectorAll("pre > code").forEach((code) => {
      const pre = code.parentElement;
      // ```card blocks become interactive cards once the reply is complete (63-cards.js).
      const tag = [...code.classList].find((name) => name.startsWith("language-"));
      if (tag === "language-card" || (final && (!tag || tag === "language-json") && isCardJson(code.textContent))) {
        const card = final ? renderAgentCard(code.textContent) : null;
        if (card) { pre.replaceWith(card); return; }
        if (!final) { pre.classList.add("card-pending"); return; }
      }
      const wrapper = document.createElement("div");
      wrapper.className = "code-wrap";
      const toolbar = document.createElement("div");
      toolbar.className = "code-toolbar";
      const language = document.createElement("span");
      language.textContent = [...code.classList].find((name) => name.startsWith("language-"))?.slice(9) || t("代码");
      const copy = document.createElement("button");
      copy.type = "button";
      copy.className = "icon-button btn-code-copy";
      copy.title = t("复制代码");
      copy.setAttribute("aria-label", t("复制代码"));
      copy.innerHTML = icon("copy");
      copy.addEventListener("click", () => copyText(code.textContent));
      toolbar.append(language, copy);
      pre.replaceWith(wrapper);
      wrapper.append(toolbar, pre);
      if (final && code.classList.contains("language-mermaid")) renderDiagram(wrapper, code.textContent);
    });
    body.querySelectorAll("table").forEach((table) => {
      const scroll = document.createElement("div");
      scroll.className = "table-scroll";
      table.replaceWith(scroll);
      scroll.appendChild(table);
    });
    body.querySelectorAll("a[href]").forEach((link) => {
      try {
        const url = new URL(link.href, window.location.href);
        if (!["https:", "http:"].includes(url.protocol)) { link.removeAttribute("href"); return; }
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        link.addEventListener("click", (event) => {
          if (typeof bridge?.openExternal !== "function") return;
          event.preventDefault();
          bridge.openExternal(url.href);
        });
      } catch { link.removeAttribute("href"); }
    });
  }

  function setMarkdown(body, value, final = true) {
    body.innerHTML = window.MobileUi?.renderMarkdown(value) || "";
    decorateMarkdown(body, final);
  }

  function appendMessageCard(role, label, text, reasoning = "") {
    const card = document.createElement("article");
    card.className = `message-card ${role}`;
    card.dataset.messageText = text || "";
    card.dataset.displayText = text || "";
    const badge = document.createElement("div");
    badge.className = "role-badge";
    if (role === "assistant") badge.innerHTML = icon("bot");
    badge.append(label);
    card.appendChild(badge);
    if (reasoning) appendReasoning(card, reasoning);
    const body = document.createElement("div");
    body.className = "message-body";
    setMarkdown(body, text);
    card.appendChild(body);
    if (role === "assistant" || role === "user") {
      if (role === "user") resetTurnProcess();
      const actions = document.createElement("div");
      actions.className = "card-action-bar";
      const buttons = role === "assistant" ? [
        ["btn-copy", "copy", t("复制回复"), () => copyText(card.dataset.messageText)],
        ["btn-share", "share-2", t("分享回复"), () => shareText(t("Agent 回复"), card.dataset.messageText)],
        ["btn-export", "download", t("导出这条回复（Word、PDF、长图）"), () => openAnswerExport(card)],
        ["btn-regenerate", "rotate-ccw", t("重新生成"), () => regenerateReply(card)],
        ["btn-fork", "git-branch", t("从这里分叉成新对话"), () => void forkFrom(card, true)],
        ["btn-compare", "cpu", t("换个模型对比"), () => void compareWithModel(card)],
        ["btn-repeat", "calendar-clock", t("以后都这样做（设为定时任务）"), () => openRepeatSheet(card)],
        ["btn-film", "clapperboard", t("任务回放（可存成视频）"), () => openTaskFilm(card)],
        ["btn-read", "play", t("朗读"), () => void readAloud(card)],
        ["btn-delegate", "git-branch-plus", t("在后台线程处理这条"), () => startSideThread(card.dataset.messageText || card.dataset.displayText || "")],
      ] : [
        ["btn-copy", "copy", t("复制"), () => copyText(card.dataset.displayText || card.dataset.messageText)],
        ["btn-edit", "pencil", t("编辑后重新发送"), () => editMessage(card)],
        ["btn-fork", "git-branch", t("改写这条，分叉成新对话"), () => void forkFrom(card, false)],
        ["btn-delegate", "git-branch-plus", t("在后台线程处理这条"), () => startSideThread(card.dataset.displayText || card.dataset.messageText || "")],
      ];
      const primary = buttons.slice(0, 2);
      const extra = buttons.slice(2);
      const createButton = ([name, iconName, title, action]) => {
        const button = document.createElement("button");
        button.type = "button";
        button.className = `icon-button btn-card-action ${name}`;
        button.title = title;
        button.setAttribute("aria-label", title);
        button.innerHTML = icon(iconName);
        button.addEventListener("click", action);
        if (name === "btn-film") button.hidden = !turnTookSteps();
        return button;
      };
      for (const entry of primary) actions.appendChild(createButton(entry));
      if (extra.length) {
        const overflow = document.createElement("div");
        overflow.className = "card-overflow";
        const more = document.createElement("button");
        more.type = "button";
        more.className = "icon-button btn-card-action btn-overflow";
        more.title = t("更多操作");
        more.setAttribute("aria-label", t("更多操作"));
        more.setAttribute("aria-haspopup", "menu");
        more.setAttribute("aria-expanded", "false");
        more.innerHTML = icon("ellipsis");
        const menu = document.createElement("div");
        menu.className = "card-overflow-menu";
        menu.setAttribute("role", "menu");
        menu.hidden = true;
        for (const [name, iconName, title, action] of extra) {
          const entry = createButton([name, iconName, title, action]);
          entry.classList.add("card-overflow-item");
          entry.setAttribute("role", "menuitem");
          entry.addEventListener("click", () => {
            menu.hidden = true;
            more.setAttribute("aria-expanded", "false");
          });
          const label = document.createElement("span");
          label.textContent = title;
          entry.append(label);
          menu.appendChild(entry);
        }
        more.addEventListener("click", (event) => {
          event.stopPropagation();
          const open = menu.hidden;
          document.querySelectorAll(".card-overflow-menu").forEach((node) => { if (node !== menu) node.hidden = true; });
          document.querySelectorAll(".btn-overflow").forEach((node) => { if (node !== more) node.setAttribute("aria-expanded", "false"); });
          menu.hidden = !open;
          more.setAttribute("aria-expanded", String(open));
          if (open) menu.querySelector("button:not([hidden])")?.focus({ preventScroll: true });
        });
        menu.addEventListener("click", (event) => event.stopPropagation());
        document.addEventListener("click", () => { if (!menu.hidden) { menu.hidden = true; more.setAttribute("aria-expanded", "false"); } });
        overflow.append(more, menu);
        actions.appendChild(overflow);
      }
      card.appendChild(actions);
    }
    elements.timelineList.appendChild(card);
    return card;
  }

  /** Whether the turn so far, back to the user's message, has a tool step. */
  function turnTookSteps() {
    for (let item = elements.timelineList.lastElementChild; item; item = item.previousElementSibling) {
      if (item.classList.contains("user") && !item.hidden) return false;
      if (item.classList.contains("tool")) return true;
    }
    return false;
  }

  function appendReasoning(card, text) {
    let details = card.querySelector(".reasoning-box");
    if (!details) {
      details = document.createElement("details");
      details.className = "reasoning-box";
      details.append(document.createElement("summary"), document.createElement("pre"));
      card.insertBefore(details, card.querySelector(".message-body"));
    }
    details.querySelector("summary").textContent = t("思考过程 · {0} 字", text.length);
    details.querySelector("pre").textContent = text;
  }

  function toolCardId(data) { return `tool-${data.tool_call_id || data.attempt_id || data.name || data.tool_name || "unknown"}`; }

  const toolStates = {
    running: t("执行中"), done: t("已完成"), failed: t("失败"), cancelled: t("已取消"), rejected: t("已拒绝"), unknown: t("结果未知"), stale: t("未完成"),
  };
  const toolOutcomeEvents = { "tool.settled": "done", "tool.failed": "failed", "tool.cancelled": "cancelled", "tool.rejected": "rejected", "tool.unknown": "unknown" };

  function setToolState(card, state) {
    card.dataset.state = state;
    card.querySelector(".tool-state").textContent = toolStates[state] || toolStates.done;
    if (typeof updateProcessSummary === "function") updateProcessSummary();
  }

  const toolTitles = {
    memory_write: t("更新记忆"), memory_search: t("查找记忆"), app_note: t("记下应用经验"), run_terminal: t("运行命令"),
    knowledge_search: t("查阅知识库"), knowledge_add: t("添加到知识库"), knowledge_use: t("选择知识库"),
    append_file: t("追加到文件"),
    set_alarm: t("设置闹钟"), set_timer: t("设置计时"), list_calendar_events: t("查看日程"), add_calendar_event: t("添加日程"),
    transcribe_audio: t("转写录音"),
    start_service: t("启动后台服务"), stop_service: t("停止后台服务"), list_services: t("查看后台服务"), service_logs: t("查看服务输出"),
    browser: t("浏览器"), browser_view: t("查看网页"), check_page: t("检查网页效果"),
    android_observe: t("查看屏幕"), android_screenshot: t("截图看屏幕"), android_verify: t("核对屏幕"),
    android_notify: t("发送通知"), android_clipboard: t("使用剪贴板"), android_battery: t("查看电量"),
    read_file: t("读取文件"), write_file: t("写入文件"), list_files: t("查看文件"), delete_path: t("删除文件"),
    web_search: t("联网搜索"), web_fetch: t("读取网页"), read_document: t("读取文档"), render_pdf: t("查看 PDF 页面"),
    create_pdf: t("生成 PDF"), create_docx: t("生成 Word 文档"), create_xlsx: t("生成表格"),
    use_skill: t("使用技能"), save_skill: t("保存技能"),
    run_subagents: t("分给子任务"), ask_computer: t("交给电脑做"), app_settings: t("本应用设置"),
    paper_search: t("检索论文"), paper_lookup: t("查找论文信息"), read_paper: t("阅读论文"), reference_library: t("管理参考文献"),
    export_references: t("导出参考文献"), check_references: t("核对参考文献"),
    office_read: t("读取办公文档"), word_document: t("修改 Word 文档"), spreadsheet: t("制作 Excel 表格"), pdf_tools: t("处理 PDF"),
    slides_from_template: t("制作幻灯片"), office_template: t("按模板生成文档"),
    active_notifications: t("查看通知"), notification_reply: t("回复通知"), notification_open: t("打开通知"),
    // Not a tool: the notification a notification rule started the task from (task.untrusted_content).
    notification: t("通知"),
    app_audit: t("应用体检"), manage_app: t("处理应用"),
    compose_sms: t("写好短信"), system_settings: t("调整手机设置"), system_status: t("查看手机状态"),
    find_contacts: t("查找联系人"), current_location: t("查看位置"),
    // Tools that ask for approval: the shelf names them in words too.
    android_action: t("操作手机"), speak_text: t("朗读"), copy_file: t("复制文件"), move_path: t("移动文件"),
    apply_patch: t("修改文件"), download_file: t("下载文件"), http_request: t("发送网络请求"), run_process: t("运行程序"),
  };
  // What each tool call was asked to do (from its proposal), for a step label in plain words.
  const toolArguments = new Map();
  function rememberToolArguments(data) {
    if (data?.tool_call_id && data.arguments && typeof data.arguments === "object") toolArguments.set(data.tool_call_id, data.arguments);
    if (toolArguments.size > 400) toolArguments.delete(toolArguments.keys().next().value);
  }
  function toolLabel(name, args) {
    const short = (value, length = 24) => { const text = String(value ?? "").replace(/\s+/g, " ").trim(); return text.length > length ? `${text.slice(0, length)}…` : text; };
    const file = (value) => short(String(value || "").split("/").pop(), 32);
    if (name === "android_action" && args) {
      const steps = { tap_text: () => t("点「{0}」", short(args.text)), scroll_to_text: () => t("找到「{0}」", short(args.text)),
        launch_app: () => t("打开 {0}", short(args.app_name || args.package_name)), back: () => t("返回"), home: () => t("回到桌面"),
        recents: () => t("打开最近任务"), notifications: () => t("拉下通知栏"), scroll: () => t("滑动屏幕"), swipe: () => t("滑动屏幕"),
        type_text: () => t("输入文字"), enter: () => t("按确认键"), ref: () => t("点按"), tap: () => t("点按"), long_press: () => t("长按"),
        open_page: () => t("打开系统页面"), batch: () => t("连续操作 {0} 步", Array.isArray(args.steps) ? args.steps.length : 0),
        repeat: () => t("定时重复操作"), stop_repeat: () => t("停止重复") };
      return (steps[args.action] || (() => t("操作手机")))();
    }
    if (name === "android_action") return t("操作手机");
    if (args && name === "use_skill" && args.skill) return t("使用技能「{0}」", short(args.skill));
    if (args && name === "web_search" && args.query) return t("搜索「{0}」", short(args.query));
    if (args && name === "run_subagents" && Array.isArray(args.tasks)) return teamToolLabel(args) || t("分给 {0} 个子任务", args.tasks.length);
    if (args && name === "ask_computer" && args.task) return t("让电脑做：{0}", short(args.task, 40));
    if (args && name === "notification_reply" && args.to) return t("回复「{0}」", short(args.to));
    if (args && name === "manage_app" && args.page) return `${appCheckActionName(args.page)} · ${short(args.package_name)}`;
    if (args && ["read_file", "write_file", "append_file", "read_document", "create_pdf", "create_docx", "create_xlsx"].includes(name) && args.path) {
      return `${toolTitles[name]} · ${file(args.path)}`;
    }
    return toolTitles[name] || name || t("工具");
  }
  // Tools whose output the engine streams while they run (long installs and builds).
  const liveOutputTools = new Set(["run_terminal"]);

  // While helpers work (run_subagents), the step lists what each of them is doing now.
  const helperSteps = new WeakMap();
  function showSubagentStep(payload) {
    const cards = [...elements.timelineList.querySelectorAll('.message-card.tool[data-tool="run_subagents"]')];
    const card = cards.reverse().find((item) => item.dataset.state === "running");
    if (!card || !payload?.session_id) return;
    const steps = helperSteps.get(card) || new Map();
    helperSteps.set(card, steps);
    // An expert who has just started has no step yet (expert team): they are thinking.
    steps.set(payload.session_id, payload.tool ? toolTitles[payload.tool] || payload.tool : steps.get(payload.session_id) || "");
    let live = card.querySelector(".tool-live");
    if (!live) {
      live = document.createElement("pre");
      live.className = "tool-live";
      card.appendChild(live);
    }
    live.textContent = [...steps.entries()]
      .map(([sessionId, step], index) => expertStepLine(sessionId, step) || t("子任务 {0}：{1}", index + 1, step || t("思考中")))
      .join("\n");
    if (expertStepLine(payload.session_id, "")) offerStudio(card);
  }

  function endToolOutput(card) {
    delete card.dataset.following;
    card.querySelector(".tool-live")?.remove();
    if (card.dataset.liveOpened) { delete card.dataset.liveOpened; card.open = false; }
  }

  function followToolOutput(card, attemptId) {
    if (card.dataset.following) return;
    card.dataset.following = "1";
    let misses = 0;
    const poll = async () => {
      if (disposed || !card.isConnected || card.dataset.state !== "running") { endToolOutput(card); return; }
      try {
        const value = await apiJson(`/mobile/live-output?attempt_id=${encodeURIComponent(attemptId)}`);
        if (card.dataset.state !== "running") { endToolOutput(card); return; }
        const text = String(value.text || "").trimEnd();
        if (text) {
          let live = card.querySelector(".tool-live");
          if (!live) {
            live = document.createElement("pre");
            live.className = "tool-live";
            card.appendChild(live);
            if (!card.open) { card.open = true; card.dataset.liveOpened = "1"; }
          }
          live.textContent = text.split("\n").slice(-12).join("\n");
          live.scrollTop = live.scrollHeight;
          scrollToBottom();
        }
        // A replayed start from history has no live output on the engine.
        misses = !value.active && !value.bytes ? misses + 1 : 0;
      } catch { misses += 1; }
      if (misses > 5) { delete card.dataset.following; return; }
      void pollPause(1000).then(poll);
    };
    window.setTimeout(poll, 700);
  }


  // ---- Collapsed process summary (2.5): tool steps stay one quiet line until opened ------------
  let turnProcessSummary = null;

  function processStepsFor(summary) {
    const steps = [];
    for (let node = summary?.nextElementSibling; node && node.classList.contains("tool"); node = node.nextElementSibling) {
      steps.push(node);
    }
    return steps;
  }

  function updateProcessSummary() {
    const summary = turnProcessSummary;
    if (!summary?.isConnected) return;
    const steps = processStepsFor(summary);
    if (!steps.length) { summary.remove(); turnProcessSummary = null; return; }
    const running = steps.some((step) => step.dataset.state === "running");
    const failed = steps.some((step) => ["failed", "rejected", "unknown"].includes(step.dataset.state));
    summary.dataset.state = running ? "running" : failed ? "failed" : "done";
    const open = summary.dataset.open === "true";
    const toggle = summary.querySelector(".process-summary-toggle");
    const label = summary.querySelector(".process-summary-label");
    const state = summary.querySelector(".process-summary-state");
    if (label) label.textContent = t("执行过程 · {0} 步", steps.length);
    if (state) state.textContent = running ? t("进行中") : failed ? t("有步骤失败") : t("已完成");
    if (toggle) toggle.setAttribute("aria-expanded", String(open));
    const last = steps[steps.length - 1];
    const name = last?.querySelector(".tool-name")?.textContent || "";
    summary.title = name ? t("最近一步：{0}", name) : "";
  }

  function ensureProcessSummary() {
    if (turnProcessSummary?.isConnected) return turnProcessSummary;
    const summary = document.createElement("div");
    summary.className = "process-summary";
    summary.dataset.open = "false";
    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.className = "process-summary-toggle";
    toggle.setAttribute("aria-expanded", "false");
    toggle.innerHTML = icon("list-checks");
    const label = document.createElement("span");
    label.className = "process-summary-label";
    label.textContent = t("执行过程");
    const state = document.createElement("span");
    state.className = "process-summary-state";
    const chevron = document.createElement("span");
    chevron.className = "process-summary-chevron";
    chevron.innerHTML = icon("chevron-right");
    toggle.append(label, state, chevron);
    toggle.addEventListener("click", () => {
      const opening = summary.dataset.open !== "true";
      summary.dataset.open = String(opening);
      toggle.setAttribute("aria-expanded", String(opening));
      for (const step of processStepsFor(summary)) step.hidden = !opening;
    });
    summary.appendChild(toggle);
    elements.timelineList.appendChild(summary);
    turnProcessSummary = summary;
    return summary;
  }

  function resetTurnProcess() {
    turnProcessSummary = null;
    currentTurnSources = [];
  }

  // ---- Real sources disclosure: only links that an actual tool result returned ----------------
  let currentTurnSources = [];

  function extractToolSources(value, depth = 0, found = []) {
    if (!value || depth > 4 || found.length >= 8) return found;
    if (typeof value === "string") {
      const trimmed = value.trim();
      if (/^[[{]/.test(trimmed)) {
        try { extractToolSources(JSON.parse(trimmed), depth + 1, found); } catch { /* plain text, no sources */ }
      }
      return found;
    }
    if (Array.isArray(value)) {
      for (const item of value.slice(0, 20)) extractToolSources(item, depth + 1, found);
      return found;
    }
    if (typeof value !== "object") return found;
    for (const key of ["results", "sources", "citations", "items"]) {
      if (Array.isArray(value[key])) extractToolSources(value[key], depth + 1, found);
    }
    const url = typeof value.url === "string" ? value.url
      : typeof value.link === "string" ? value.link : typeof value.href === "string" ? value.href : "";
    if (/^https?:\/\//i.test(url)) {
      const title = String(value.title || value.name || value.site || url).trim().slice(0, 160);
      if (!found.some((item) => item.url === url)) found.push({ url, title });
    }
    return found;
  }

  function hostLabel(url) {
    try { return new URL(url).hostname.replace(/^www\./, ""); } catch { return ""; }
  }

  function renderToolSources(anchor, toolName, result) {
    const sources = extractToolSources(result);
    if (!sources.length) return;
    for (const source of sources) {
      if (!currentTurnSources.some((item) => item.url === source.url)) currentTurnSources.push(source);
    }
    const host = historyAssistantCard?.isConnected ? historyAssistantCard : activeTask?.card?.isConnected ? activeTask.card : anchor;
    if (!host?.parentNode) return;
    let details = host.querySelector?.(".sources-disclosure") || host.nextElementSibling?.classList?.contains("sources-disclosure") ? (host.querySelector?.(".sources-disclosure") || host.nextElementSibling) : null;
    if (!details) {
      details = document.createElement("details");
      details.className = "sources-disclosure";
      details.open = false;
      const summary = document.createElement("summary");
      details.appendChild(summary);
      const list = document.createElement("ul");
      list.className = "sources-list";
      details.appendChild(list);
      if (host === anchor) anchor.after(details);
      else host.insertBefore(details, host.querySelector(".card-action-bar") || null);
    }
    const list = details.querySelector(".sources-list");
    list.replaceChildren();
    for (const source of currentTurnSources.slice(0, 8)) {
      const item = document.createElement("li");
      const link = document.createElement("a");
      link.href = source.url;
      link.rel = "noopener noreferrer";
      link.textContent = source.title || source.url;
      const meta = document.createElement("small");
      meta.textContent = hostLabel(source.url);
      link.addEventListener("click", (event) => {
        if (typeof bridge?.openExternal === "function") {
          event.preventDefault();
          bridge.openExternal(source.url);
        }
      });
      item.append(link, meta);
      list.appendChild(item);
    }
    details.querySelector("summary").textContent = t("来源 · {0}", currentTurnSources.slice(0, 8).length);
  }

  // ---- Inline artifact editing: quick text edits without leaving the conversation --------------
  const inlineEditable = /\.(md|markdown|txt|json|jsonl|csv|tsv|html?|css|js|mjs|cjs|py|ya?ml|toml|xml|log|ini|conf)$/i;

  async function openInlineArtifactEditor(row, file, status) {
    const existing = row.querySelector(".artifact-inline-editor");
    if (existing) { existing.remove(); status.textContent = ""; return; }
    status.textContent = t("读取中...");
    try {
      const data = await apiJson(scopedUrl(`/mobile/workspace/file?path=${encodeURIComponent(file.path)}`, file.workspaceId));
      if (disposed) return;
      if (data.is_binary || data.truncated || typeof data.content !== "string") {
        status.textContent = t("这个文件不能直接在这里编辑");
        return;
      }
      let sha = typeof data.sha256 === "string" ? data.sha256 : "";
      const original = data.content;
      const editor = document.createElement("div");
      editor.className = "artifact-inline-editor";
      const area = document.createElement("textarea");
      area.rows = Math.min(14, Math.max(4, original.split("\n").length));
      area.value = original;
      area.spellcheck = false;
      area.setAttribute("aria-label", t("编辑 {0}", file.path));
      const actions = document.createElement("div");
      actions.className = "page-toolbar";
      const save = document.createElement("button");
      save.type = "button"; save.className = "button-primary"; save.textContent = t("保存修改");
      const undo = document.createElement("button");
      undo.type = "button"; undo.className = "button-secondary"; undo.textContent = t("撤销");
      undo.hidden = true;
      const cancel = document.createElement("button");
      cancel.type = "button"; cancel.className = "button-secondary"; cancel.textContent = t("收起");
      let savedOnce = false;
      const saveContent = async (content, expected) => {
        const result = await apiJson("/mobile/workspace/file", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ path: file.path, content, expected_sha256: expected,
            ...(file.workspaceId ? { workspace_id: file.workspaceId } : {}) }),
        });
        return typeof result.sha256 === "string" ? result.sha256 : expected;
      };
      save.addEventListener("click", async () => {
        if (save.disabled) return;
        save.disabled = true;
        status.textContent = t("保存中...");
        try {
          sha = await saveContent(area.value, sha);
          savedOnce = savedOnce || area.value !== original;
          undo.hidden = !savedOnce;
          status.textContent = t("已保存");
          haptic(16);
        } catch (error) {
          status.textContent = error.status === 409 ? t("文件已在其他地方修改过，请重新打开后再编辑") : t("保存失败：{0}", error.message);
        } finally { save.disabled = false; }
      });
      undo.addEventListener("click", async () => {
        if (undo.disabled) return;
        undo.disabled = true;
        try {
          sha = await saveContent(original, sha);
          area.value = original;
          savedOnce = false;
          undo.hidden = true;
          status.textContent = t("已撤销到任务后的版本");
          haptic(12);
        } catch (error) {
          status.textContent = t("撤销失败：{0}", error.message);
        } finally { undo.disabled = false; }
      });
      cancel.addEventListener("click", () => { editor.remove(); status.textContent = ""; });
      actions.append(save, undo, cancel);
      editor.append(area, actions);
      row.appendChild(editor);
      status.textContent = t("在下方直接修改，保存前不会影响文件");
      area.focus({ preventScroll: true });
    } catch (error) {
      status.textContent = t("读取文件失败：{0}", error.message);
    }
  }

  function renderTool(data, outcome = null) {
    const id = toolCardId(data);
    const toolName = data.name || data.tool_name;
    let card = [...elements.timelineList.querySelectorAll(".message-card.tool")].find((item) => item.dataset.toolId === id);
    if (!card) {
      card = document.createElement("details");
      card.className = "message-card tool";
      card.dataset.toolId = id;
      const title = document.createElement("summary");
      const name = document.createElement("span");
      name.className = "tool-name";
      name.textContent = toolLabel(toolName, toolArguments.get(data.tool_call_id));
      card.dataset.tool = toolName || "";
      const state = document.createElement("span");
      state.className = "tool-state";
      title.append(name, state);
      card.appendChild(title);
      const summary = ensureProcessSummary();
      elements.timelineList.appendChild(card);
      card.hidden = summary.dataset.open !== "true";
      updateProcessSummary();
    }
    if (!outcome) {
      // A replayed start must not undo a result that already arrived.
      if (!card.dataset.state || card.dataset.state === "stale") setToolState(card, "running");
      if (card.dataset.state === "running" && liveOutputTools.has(toolName) && data.attempt_id) followToolOutput(card, data.attempt_id);
      return;
    }
    setToolState(card, outcome);
    updateProcessSummary();
    if (outcome === "done" && data.result !== undefined) renderToolSources(card, toolName, data.result);
    endToolOutput(card);
    // Its sub-agents are done: in the studio they go out by the door.
    if (toolName === "run_subagents") endHelpers();
    // The agent proposed a settings change or a page to open: the user applies it from here.
    if (outcome === "done" && toolName === "app_settings") showAppSettingsStep(card, toolArguments.get(data.tool_call_id));
    // An expert team's step lists each expert's part and report instead of the raw result.
    if (outcome === "done" && toolName === "run_subagents" && showTeamResult(card, data.result)) return;
    const detail = outcome === "done" ? data.result : (data.error ?? data.reason ?? data.result);
    if (detail === undefined || detail === null || detail === "") return;
    const view = toolDetailView(detail);
    let result = card.querySelector("pre");
    if (!result) { result = document.createElement("pre"); card.appendChild(result); }
    result.textContent = view.text;
    result.classList.toggle("tool-text", view.prose);
    let meta = card.querySelector(".tool-meta");
    if (view.meta) {
      if (!meta) { meta = document.createElement("small"); meta.className = "tool-meta"; card.appendChild(meta); }
      meta.textContent = view.meta;
    } else meta?.remove();
  }

  // Tools answer in JSON. A result that carries one main text (a transcript, a file, command output)
  // shows that text with its other short fields on one line; anything else stays formatted JSON.
  const toolTextFields = ["text", "transcript", "content", "output", "stdout", "message"];
  function toolDetailView(detail) {
    let value = detail;
    if (typeof value === "string") {
      const trimmed = value.trim();
      if (!/^[[{]/.test(trimmed)) return { text: detail, prose: false };
      try { value = JSON.parse(trimmed); } catch { return { text: detail, prose: false }; }
    }
    if (!value || typeof value !== "object" || Array.isArray(value)) return { text: JSON.stringify(value, null, 2), prose: false };
    const key = toolTextFields.find(name => typeof value[name] === "string" && value[name].trim());
    if (!key) return { text: JSON.stringify(value, null, 2), prose: false };
    const meta = Object.entries(value)
      .filter(([name, item]) => name !== key && ["string", "number", "boolean"].includes(typeof item) && String(item).length <= 80)
      .map(([name, item]) => `${name}: ${item}`)
      .join(" · ");
    return { text: value[key], prose: key === "text" || key === "transcript" || key === "message", meta };
  }

  function settleUnfinishedTools() {
    elements.timelineList.querySelectorAll('.message-card.tool[data-state="running"]').forEach((card) => setToolState(card, "stale"));
  }

  function renderHistoryEvent(event) {
    const payload = event.data || event.payload || {};
    if (event.type === "mobile.task.running") {
      historyAssistantCard = null;
    } else if (event.type === "message.user" || (event.type === "message.created" && payload.role === "user")) {
      historyAssistantCard = null;
      const card = appendMessageCard("user", t("您"), payload.text || payload.content || "");
      if (event.id) { eventCards.set(event.id, card); card.dataset.eventId = event.id; }
    } else if (event.type === "message.assistant" || (event.type === "message.created" && payload.role === "assistant")) {
      // A step that only called tools has neither; its tool cards follow, as in the live view.
      if (!(payload.text || payload.content) && !payload.reasoning) return;
      const card = appendMessageCard("assistant", "Agent", payload.text || payload.content || "", payload.reasoning);
      historyAssistantCard = card;
      if (event.id) eventCards.set(event.id, card);
    } else if (event.type === "tool.proposed") rememberToolArguments(payload);
    else if (event.type === "tool.started") renderTool(payload);
    else if (toolOutcomeEvents[event.type]) renderTool(payload, toolOutcomeEvents[event.type]);
    else if (event.type === "turn.completed" && payload.budget_exhausted === true) markBudgetExhausted(historyAssistantCard);
    else if (event.type === "task.completed" || (event.type === "mobile.event" && payload.event_type === "task.completed")) {
      const completion = event.type === "mobile.event" ? payload.payload || {} : payload;
      if (!taskArtifacts(completion.artifacts).length && !completion.artifacts_error && !completion.artifacts_truncated) return;
      const card = historyAssistantCard || appendMessageCard("assistant", "Agent", completion.text || t("执行完成"));
      renderTaskArtifacts(card, completion, payload.task_id || event.task_id || "");
      historyAssistantCard = null;
    }
  }

  function scrollToBottom(force = false) {
    if (disposed) return;
    if (!force && !stickToBottom) return;
    elements.timelineContainer.scrollTop = elements.timelineContainer.scrollHeight;
    stickToBottom = true;
    elements.btnJumpLatest.hidden = true;
  }

  // A new conversation opens on a greeting for the time of day, now and then naming the day of the
  // week. The pick follows the conversation's id, so redrawing the same conversation keeps it.
  function greeting(now = new Date(), seed = 0) {
    const hour = now.getHours();
    const day = now.getDay();
    const weekend = day === 0 || day === 6;
    const options = hour < 5 || hour >= 23 ? [t("夜深了")]
      : hour < 11 ? [t("早上好"), day === 1 ? t("周一早上好") : weekend ? t("周末早上好") : t("早上好")]
      : hour < 13 ? [t("中午好")]
      : hour < 18 ? [t("下午好")]
      : [t("晚上好"), day === 5 ? t("周五晚上好") : weekend ? t("周末晚上好") : t("晚上好")];
    return options[seed % options.length];
  }

  function emptyState() {
    const empty = document.createElement("div");
    empty.className = "empty-state";
    const title = document.createElement("strong");
    const seed = [...String(currentSessionId || "")].reduce((sum, char) => (sum * 31 + char.charCodeAt(0)) >>> 0, 0);
    title.textContent = greeting(new Date(), seed);
    empty.append(title);
    const workspace = workspaces.find(item => item.id === currentWorkspaceId);
    if (workspace?.name) {
      const hint = document.createElement("span");
      hint.textContent = t("工作区：{0}", workspace.name);
      empty.append(hint);
    }
    return empty;
  }

  function showTaskError(error, reason = "") {
    const message = document.createElement("div");
    message.className = "task-error";
    message.setAttribute("role", "alert");
    message.textContent = error;
    // The engine's reason is often the provider's own English; say what it means and what fixes it.
    const help = failureHelp(reason || error);
    if (help) {
      const detail = document.createElement("p");
      detail.className = "task-error-help";
      detail.textContent = help.text;
      message.append(detail);
      if (help.action) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "button-secondary";
        button.textContent = help.label;
        button.addEventListener("click", () => {
          if (help.action === "setup") { if (!openSetup()) openModelSettings(); }
          else if (help.action === "model") openModelSheet();
          else if (help.action === "local") openSettingsPage("localModels");
        });
        message.append(button);
      }
    }
    elements.timelineList.appendChild(message);
  }

  /** What a failed reply means for the user and the one step that fixes it (null when unknown). */
  function failureHelp(reason) {
    const text = String(reason || "");
    const status = Number((text.match(/\(status=(\d{3})\)/) || [])[1]) || 0;
    if (status === 401 || status === 403) {
      return { text: t("服务商没有接受 API 密钥：可能没填、填错了或已经失效。"), action: "setup", label: t("设置模型") };
    }
    // The escaped words are a Chinese provider's "insufficient balance".
    if (status === 402 || /insufficient[_ ]balance|\u4f59\u989d\u4e0d\u8db3|billing|quota/i.test(text)) {
      return { text: t("服务商账户的余额或额度用完了，充值后再试。"), action: null };
    }
    if (status === 404 && /model/i.test(text)) {
      return { text: t("服务商那里没有这个模型名称，换一个模型再试。"), action: "model", label: t("换模型") };
    }
    if (status === 429) return { text: t("请求太频繁，或这段时间的额度用完了，稍等一会儿再试。"), action: null };
    if (/provider request (failed|timed out)/.test(text)) {
      if (navigator.onLine === false) return { text: t("手机现在没有网络。"), action: null };
      return { text: t("连不上 {0}。请检查网络；国内网络访问不了的服务商，可以换成 DeepSeek 这类国内服务商。", hostOf(settings.base_url) || t("服务商")),
        action: "setup", label: t("换服务商") };
    }
    if (isLocalModel() && /not installed|download and verify/i.test(text)) {
      return { text: t("本机模型还没下载好。"), action: "local", label: t("打开本地模型") };
    }
    if (isLocalModel() && /memory|\u5185\u5b58/i.test(text)) {
      return { text: t("手机可用内存不够运行这个本机模型。关掉一些应用，或换一个小一点的模型。"), action: "local", label: t("打开本地模型") };
    }
    return null;
  }

  // Edit-and-resend and regenerate keep the replaced turns in the store (context.rewound marks
  // where the conversation restarted); history shows the conversation as it now stands.
  // A reply cut off midway that went on later: its finished message holds all of it.
  function visibleHistory(events) {
    const shown = [];
    const finished = new Set(events.flatMap((event) => (event.data || event.payload || {}).superseded_model_request_ids || []));
    for (const event of events) {
      const data = event.data || event.payload || {};
      if (event.type === "context.rewound") {
        const from = shown.findIndex((item) => item.id === data.from_event_id);
        if (from >= 0) shown.length = from;
        continue;
      }
      if (event.type === "message.created" && isInterruptedReply(data) && finished.has(data.model_request_id)) continue;
      shown.push(event);
    }
    return shown;
  }

  function isInterruptedReply(data) {
    return data.provider_metadata?.["agent_workspace.stream_interrupted"] === true;
  }

  // ---- Cached conversations (stale-while-revalidate) -------------------------------------------
  // The last few conversations are kept on the phone so switching back paints immediately; the
  // network answer replaces them quietly a moment later.
  const timelineCacheKey = "agent-mobile-timeline-cache-v1";
  const timelineCacheLimit = 6;
  const timelineCacheMaxChars = 320_000;
  let timelineGeneration = 0;

  function readTimelineCache(sessionId) {
    const all = readStorage(timelineCacheKey, {});
    const entry = all && typeof all === "object" ? all[sessionId] : null;
    return entry && Array.isArray(entry.events) ? entry : null;
  }

  function writeTimelineCache(sessionId, events) {
    if (!sessionId || !Array.isArray(events)) return;
    const all = readStorage(timelineCacheKey, {});
    const next = all && typeof all === "object" && !Array.isArray(all) ? { ...all } : {};
    next[sessionId] = { savedAt: Date.now(), events: events.slice(-400) };
    let encoded = "";
    try { encoded = JSON.stringify(next); } catch { return; }
    if (encoded.length > timelineCacheMaxChars * 1.5) {
      // Keep the newest few conversations and trim the oldest ones until it fits.
      const order = Object.entries(next).sort((a, b) => (b[1]?.savedAt || 0) - (a[1]?.savedAt || 0));
      for (const [key] of order.slice(timelineCacheLimit)) delete next[key];
      try { encoded = JSON.stringify(next); } catch { return; }
    }
    if (encoded.length > timelineCacheMaxChars) {
      const order = Object.entries(next).sort((a, b) => (b[1]?.savedAt || 0) - (a[1]?.savedAt || 0));
      while (order.length > 1 && JSON.stringify(next).length > timelineCacheMaxChars) {
        const [key] = order.pop();
        delete next[key];
      }
    }
    writeStorage(timelineCacheKey, next);
  }

  function clearTimelineCache(sessionId) {
    const all = readStorage(timelineCacheKey, {});
    if (!all || typeof all !== "object" || !(sessionId in all)) return;
    delete all[sessionId];
    writeStorage(timelineCacheKey, all);
  }

  // Remember where the reader was in each conversation (Android renderer recovery reloads the page).
  const timelineScrollKey = "agent-mobile-timeline-scroll-v1";
  let timelineScrollRestoringUntil = 0;
  let timelineScrollTimer = 0;
  function saveTimelineScroll(sessionId = currentSessionId) {
    if (!sessionId || disposed || !elements.timelineContainer) return;
    if (Date.now() < timelineScrollRestoringUntil) return;
    const all = readStorage(timelineScrollKey, {});
    const next = all && typeof all === "object" && !Array.isArray(all) ? { ...all } : {};
    next[sessionId] = {
      top: Math.max(0, Math.round(elements.timelineContainer.scrollTop || 0)),
      atBottom: stickToBottom === true,
      savedAt: Date.now(),
    };
    const order = Object.entries(next).sort((a, b) => (b[1]?.savedAt || 0) - (a[1]?.savedAt || 0));
    for (const [key] of order.slice(20)) delete next[key];
    writeStorage(timelineScrollKey, next);
  }
  function scheduleSaveTimelineScroll() {
    clearTimeout(timelineScrollTimer);
    timelineScrollTimer = window.setTimeout(() => saveTimelineScroll(), 220);
  }
  function restoreTimelineScroll(sessionId) {
    if (!sessionId) return false;
    const all = readStorage(timelineScrollKey, {});
    const entry = all && typeof all === "object" ? all[sessionId] : null;
    if (!entry || typeof entry !== "object") return false;
    if (entry.atBottom) { scrollToBottom(true); return true; }
    timelineScrollRestoringUntil = Date.now() + 320;
    const top = Math.max(0, Number(entry.top) || 0);
    elements.timelineContainer.scrollTop = top;
    stickToBottom = false;
    elements.btnJumpLatest.hidden = false;
    return true;
  }

  function resetTimelineView() {
    elements.timelineList.replaceChildren();
    eventCards.clear();
    historyAssistantCard = null;
    historyEvents = [];
    historyReady = false;
    resetTurnProcess();
  }

  function renderTimelineEvents(sessionId, events, generation, { onDone = null } = {}) {
    resetTimelineView();
    if (pendingRewind) cancelRewind();
    historyEvents = visibleHistory(events);
    reconcilePendingRequest(sessionId);
    reconcileOutboxFromHistory(events);
    // Long histories paint in animation-frame slices so the first screen stays responsive.
    let index = 0;
    const batch = 90;
    const step = () => {
      if (disposed || generation !== timelineGeneration || sessionId !== currentSessionId) return;
      const end = Math.min(historyEvents.length, index + batch);
      for (; index < end; index += 1) renderHistoryEvent(historyEvents[index]);
      if (index < historyEvents.length) {
        if (typeof window.requestAnimationFrame === "function") window.requestAnimationFrame(step);
        else window.setTimeout(step, 0);
        return;
      }
      settleUnfinishedTools();
      if (!elements.timelineList.childElementCount) elements.timelineList.appendChild(emptyState());
      restoreOutboxCards(sessionId);
      historyReady = true;
      onDone?.();
      if (typeof resumeOutbox === "function") void resumeOutbox(sessionId);
    };
    step();
  }

  async function revalidateTimeline(sessionId, generation) {
    try {
      const data = await apiJson(`/sessions/${encodeURIComponent(sessionId)}/events`);
      if (disposed || generation !== timelineGeneration || sessionId !== currentSessionId) return;
      const events = Array.isArray(data.events) ? data.events : [];
      writeTimelineCache(sessionId, events);
      unavailableSessions.delete(sessionId);
      setConnection(true);
      // Keep a live task card (and its streaming state) if one is already running here.
      if (activeTask && activeTask.sessionId === sessionId) {
        reconcileOutboxFromHistory(events);
        return;
      }
      const atBottom = stickToBottom;
      const previousTop = elements.timelineContainer.scrollTop;
      renderTimelineEvents(sessionId, events, generation, {
        onDone: () => {
          if (atBottom) scrollToBottom(true);
          else {
            timelineScrollRestoringUntil = Date.now() + 320;
            elements.timelineContainer.scrollTop = previousTop;
            stickToBottom = false;
          }
        },
      });
    } catch (error) {
      if (disposed || generation !== timelineGeneration || sessionId !== currentSessionId) return;
      if (error.status === 404) { unavailableSessions.add(sessionId); clearTimelineCache(sessionId); }
      // A cached conversation stays readable; only the connection state says it is stale.
      setConnection(false);
    }
  }

  async function loadTimeline(sessionId) {
    if (!sessionId) return;
    const generation = ++timelineGeneration;
    const cached = readTimelineCache(sessionId);
    if (cached && Array.isArray(cached.events)) {
      renderTimelineEvents(sessionId, cached.events, generation, {
        onDone: () => {
          if (disposed || generation !== timelineGeneration || sessionId !== currentSessionId) return;
          setConnection(true);
          if (!restoreTimelineScroll(sessionId)) scrollToBottom(true);
          if (typeof recoverSessionTask === "function") void recoverSessionTask(sessionId);
        },
      });
      // Paint first, revalidate in the background: switching threads never waits on the network.
      void revalidateTimeline(sessionId, generation);
      return;
    }
    resetTimelineView();
    isLoadingSession = true;
    syncControls();
    try {
      const data = await apiJson(`/sessions/${encodeURIComponent(sessionId)}/events`);
      if (disposed || generation !== timelineGeneration || sessionId !== currentSessionId) return;
      const events = Array.isArray(data.events) ? data.events : [];
      writeTimelineCache(sessionId, events);
      unavailableSessions.delete(sessionId);
      renderTimelineEvents(sessionId, events, generation, {
        onDone: () => {
          setConnection(true);
          if (!restoreTimelineScroll(sessionId)) scrollToBottom(true);
        },
      });
    } catch (error) {
      if (disposed || generation !== timelineGeneration || sessionId !== currentSessionId) return;
      if (error.status === 404) unavailableSessions.add(sessionId);
      historyEvents = [];
      setConnection(false);
      const state = document.createElement("div");
      state.className = "history-error";
      const message = document.createElement("p");
      message.textContent = t("加载会话失败: {0}", error.message);
      const retry = document.createElement("button");
      retry.id = "btnRetryHistory";
      retry.className = "button-secondary";
      retry.type = "button";
      retry.textContent = t("重试");
      retry.addEventListener("click", async () => {
        clearTimelineCache(sessionId);
        isLoadingSession = true;
        try { await loadTimeline(sessionId); if (historyReady) await recoverSessionTask(sessionId); }
        finally { isLoadingSession = false; syncControls(); }
      });
      state.append(message, retry);
      elements.timelineList.replaceChildren(state);
    } finally { syncControls(); }
  }

  // After a failed recovery the page does not know whether a task runs here, so sending stays off.
  // It keeps asking: one failed request must not leave the conversation stuck.
  let recoveryRetry = null;
  let recoveryRetrySession = null;
  let recoveryFailures = 0;
  function retryRecovery(sessionId, shown) {
    window.clearTimeout(recoveryRetry);
    if (recoveryRetrySession !== sessionId) { recoveryRetrySession = sessionId; recoveryFailures = 0; }
    const delay = [2000, 5000, 10000, 20000][recoveryFailures++] ?? 30000;
    recoveryRetry = window.setTimeout(async () => {
      if (disposed || sessionId !== currentSessionId || historyReady) return;
      if (isLoadingSession) { retryRecovery(sessionId, shown); return; }
      isLoadingSession = true;
      syncControls();
      try {
        if (await recoverSessionTask(sessionId) && sessionId === currentSessionId) {
          recoveryFailures = 0;
          historyReady = true;
          setConnection(true);
          if (elements.noticeText.textContent === shown) notice("");
        }
      } finally { isLoadingSession = false; syncControls(); }
    }, delay);
  }

  let recoveryInFlight = null;
  function recoverSessionTask(sessionId) {
    if (activeTask) return Promise.resolve(true);
    if (recoveryInFlight?.sessionId === sessionId) return recoveryInFlight.promise;
    const record = { sessionId, promise: null };
    record.promise = recoverSessionTaskOnce(sessionId).finally(() => {
      if (recoveryInFlight === record) recoveryInFlight = null;
    });
    recoveryInFlight = record;
    return record.promise;
  }

  async function recoverSessionTaskOnce(sessionId) {
    const adoptionGeneration = taskAdoptionGeneration;
    try {
      const data = await apiJson(`/mobile/tasks?session_id=${encodeURIComponent(sessionId)}`);
      if (sessionId !== currentSessionId || activeTask || adoptionGeneration !== taskAdoptionGeneration) return;
      const tasks = Array.isArray(data.tasks) ? data.tasks : [];
      const ordered = [...tasks].sort((first, second) => String(second.created_at || second.updated_at || "").localeCompare(String(first.created_at || first.updated_at || "")));
      const live = ordered.find((task) => runningStates.has(task.state));
      interruptedTask = null;
      retryTask = null;
      updateTaskStatus("");
      if (live) {
        activeTask = makeTask(live);
        backgroundTasks.set(sessionId, activeTask);
        updateTaskStatus("");
        syncControls();
        void watchTask(activeTask);
        return true;
      }
      const latest = ordered[0];
      const historySequence = historyEvents.reduce((sequence, event) => Math.max(sequence, Number(event.sequence) || 0), 0);
      if (latest?.state === "succeeded" && latest.last_sequence > historySequence) {
        activeTask = makeTask(latest);
        backgroundTasks.set(sessionId, activeTask);
        updateTaskStatus("");
        syncControls();
        void watchTask(activeTask);
      } else if (latest?.state === "interrupted" && latest.resume_available) {
        interruptedTask = latest;
        updateTaskStatus(t("任务已中断"), { resume: true });
      } else if (latest?.state === "failed") {
        const canRetry = !!submissions[latest.task_id]?.prompt;
        if (canRetry) retryTask = makeTask(latest);
        // Say why the last task failed instead of a bare "failed".
        const reason = typeof latest.reason === "string" ? String(localizeError(latest.reason.trim())).slice(0, 300) : "";
        updateTaskStatus(reason ? t("任务失败：{0}", reason) : t("任务失败"), { retry: canRetry, idle: true });
      }
      return true;
    } catch (error) {
      if (disposed || adoptionGeneration !== taskAdoptionGeneration) return false;
      if (sessionId === currentSessionId) {
        historyReady = false;
        const shown = t("恢复任务状态失败: {0}", error.message);
        notice(shown);
        setConnection(false);
        // A 4xx answer (the conversation is gone) will not change by asking again.
        if (!error.status || error.status >= 500) retryRecovery(sessionId, shown);
      }
      return false;
    }
  }

  async function refreshCurrentSessionTask() {
    if (activeTask || isLoadingSession || !historyReady || !currentSessionId) return;
    isLoadingSession = true;
    syncControls();
    try { await recoverSessionTask(currentSessionId); }
    finally { isLoadingSession = false; syncControls(); }
  }

  async function loadSessions(preferredId = selectedSessionId) {
    isLoadingSession = true;
    historyReady = false;
    syncControls();
    try {
      const data = await apiJson("/sessions");
      sessions = Array.isArray(data.sessions) ? data.sessions : [];
      const preferred = sessions.find(item => item.id === preferredId);
      if (preferred?.workspace_id) currentWorkspaceId = preferred.workspace_id;
      const inWorkspace = sessions.filter(session => !currentWorkspaceId || workspaceOfSession(session.id) === currentWorkspaceId);
      // An explicitly requested conversation opens even when archived; otherwise prefer unarchived ones.
      let visible = inWorkspace.filter(session => session.archived !== true);
      if (!visible.length && !inWorkspace.some(session => session.id === preferredId)) {
        const created = await apiJson("/sessions", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ title: t("新会话"), ...(currentWorkspaceId ? { workspace_id: currentWorkspaceId } : {}) }) });
        sessions.push(created);
        visible = [created];
      }
      currentSessionId = inWorkspace.some((session) => session.id === preferredId) ? preferredId : visible[0].id;
      currentWorkspaceId = workspaceOfSession(currentSessionId) || currentWorkspaceId;
      renderWorkspaceNavigation();
      renderSessionNavigation();
      selectedSessionId = currentSessionId;
      writeStorage(sessionKey, currentSessionId);
      restoreDraft(currentSessionId);
      await loadTimeline(currentSessionId);
      if (historyReady) await recoverSessionTask(currentSessionId);
      return historyReady;
    } catch (error) {
      if (disposed) return false;
      historyReady = false;
      setConnection(false);
      notice(t("加载会话失败: {0}", error.message));
      return false;
    } finally {
      isLoadingSession = false;
      syncControls();
      refreshShareInbox();
    }
  }

  async function switchSession(sessionId, title = "") {
    if ((activeTask && !activeTask.id) || isLoadingSession || isUploading || isPreparingSubmission || restartPending || !sessionId) return false;
    if (!canLeaveFileEditor()) return false;
    const previousSessionId = currentSessionId;
    const previousWorkspaceId = currentWorkspaceId;
    const blank = blankSessionId();
    saveDraft();
    if (!sessions.some((session) => session.id === sessionId)) {
      isLoadingSession = true;
      syncControls();
      try {
        const listing = await apiJson("/sessions");
        const target = Array.isArray(listing.sessions) && listing.sessions.find(item => item.id === sessionId);
        if (target) {
          if (target.workspace_id && !workspaces.some(item => item.id === target.workspace_id)) await loadWorkspaces();
          sessions.push(target);
        } else if (workspaces.length) {
          unavailableSessions.add(sessionId);
          notice(t("目标会话不存在或已删除"));
          return false;
        } else sessions.push({ id: sessionId, title });
      } catch (error) {
        notice(t("加载会话失败: {0}", error.message));
        return false;
      } finally { isLoadingSession = false; syncControls(); }
    }
    detachSessionTask();
    currentSessionId = sessionId;
    const targetWorkspace = workspaceOfSession(sessionId);
    if (targetWorkspace && targetWorkspace !== currentWorkspaceId) {
      currentWorkspaceId = targetWorkspace;
      writeStorage(workspaceKey, targetWorkspace);
      renderWorkspaceNavigation();
    }
    renderSessionNavigation();
    selectedSessionId = sessionId;
    writeStorage(sessionKey, sessionId);
    resetFilePreview();
    fileEditor = null;
    workspacePath = "";
    workspaceParent = null;
    filesGeneration += 1;
    attachments = [];
    interruptedTask = null;
    retryTask = null;
    renderAttachments();
    updateTaskStatus("");
    notice("");
    isLoadingSession = true;
    restoreDraft(sessionId);
    syncControls();
    try {
      await loadTimeline(sessionId);
      if (historyReady) await recoverSessionTask(sessionId);
      if (unavailableSessions.has(sessionId) && previousSessionId && previousSessionId !== sessionId) {
        sessions = sessions.filter((session) => session.id !== sessionId);
        currentSessionId = previousSessionId;
        currentWorkspaceId = previousWorkspaceId;
        selectedSessionId = previousSessionId;
        writeStorage(workspaceKey, previousWorkspaceId);
        writeStorage(sessionKey, previousSessionId);
        renderWorkspaceNavigation();
        renderSessionNavigation();
        restoreDraft(previousSessionId);
        await loadTimeline(previousSessionId);
        if (historyReady) await recoverSessionTask(previousSessionId);
        notice(t("目标会话不存在或已删除"));
      }
    } finally {
      isLoadingSession = false;
      syncControls();
      refreshShareInbox();
    }
    const switched = historyReady && currentSessionId === sessionId;
    if (switched) discardBlankSession(blank);
    return switched;
  }

  function makeTask(snapshot, prompt = "") {
    const saved = submissions[snapshot.task_id];
    return {
      id: snapshot.task_id, sessionId: snapshot.session_id || currentSessionId,
      workspaceId: workspaceOfSession(snapshot.session_id || currentSessionId) || currentWorkspaceId,
      prompt: saved?.prompt || prompt, inputText: saved?.inputText || prompt,
      attachments: saved?.attachments || [], model: saved?.model || snapshot.model || settings.model,
      effort: saved?.reasoning_effort || snapshot.reasoning_effort || settings.reasoning_effort,
      sequence: 0, state: snapshot.state || "queued",
      text: "", reasoning: "", card: null, done: false, error: null,
      artifacts: taskArtifacts(snapshot.artifacts), artifacts_truncated: snapshot.artifacts_truncated === true,
      artifacts_error: snapshot.artifacts_error || null,
      resolvedApprovals: new Set(), stopping: false, watching: false, messageFinal: false,
      planMode: snapshot.plan_mode === true, answerMode: snapshot.answer_mode === true,
    };
  }

  function adoptTask(snapshot) {
    if (disposed || !snapshot || typeof snapshot.task_id !== "string" || !snapshot.task_id.trim()
      || !currentSessionId || !historyReady || (snapshot.session_id && snapshot.session_id !== currentSessionId)) return false;
    if (activeTask) {
      if (activeTask.id !== snapshot.task_id) return false;
      void watchTask(activeTask);
      return true;
    }
    activeTask = makeTask(snapshot);
    backgroundTasks.set(activeTask.sessionId, activeTask);
    taskAdoptionGeneration += 1;
    interruptedTask = null;
    retryTask = null;
    showApproval(null);
    elements.timelineList.querySelector(".empty-state")?.remove();
    updateTaskStatus("");
    updateAssistantCard(activeTask);
    syncControls();
    scrollToBottom();
    void watchTask(activeTask);
    return true;
  }

  // Streaming chunks arrive many times a second: paint at most once per frame so a fast model
  // cannot queue dozens of markdown parses between two displayed frames.
  function scheduleAssistantCard(task, immediate = false) {
    if (!task) return;
    if (immediate || task.done || task.messageFinal || typeof window.requestAnimationFrame !== "function") {
      if (task.renderFrame) { window.cancelAnimationFrame(task.renderFrame); task.renderFrame = 0; }
      updateAssistantCard(task, immediate);
      return;
    }
    if (task.renderFrame) return;
    task.renderFrame = window.requestAnimationFrame(() => {
      task.renderFrame = 0;
      if (!disposed && activeTask === task) updateAssistantCard(task, true);
    });
  }

  function setStreamingVisualState(on) {
    document.documentElement.dataset.streaming = on ? "true" : "false";
    if (typeof setHeavyEffectsSuspended === "function") setHeavyEffectsSuspended(on, "streaming");
  }

  function updateAssistantCard(task, immediate = false) {
    if (task.sessionId !== currentSessionId || activeTask !== task) return;
    if (!task.card) {
      task.card = appendMessageCard("assistant", "Agent", t("正在执行..."));
      if (task.onDevice) markOnDevice(task.card);
      task.renderedText = "";
    }
    markTaskMode(task.card, task);
    const body = task.card.querySelector(".message-body");
    const final = task.done || !!task.messageFinal;
    const text = task.text || (task.done ? t("执行完成") : t("正在执行..."));
    setStreamingVisualState(!final && !!task.text);
    // Diagrams are drawn once the reply is complete, not on every streamed chunk.
    const plain = !final && !task.reasoning && !/[#*`>\[\]|_\n]/.test(task.text);
    if (plain && typeof task.renderedText === "string" && task.text.startsWith(task.renderedText)) {
      // Incremental path: append only the new suffix instead of reparsing markdown.
      if (task.renderedText === "") body.textContent = "";
      const delta = task.text.slice(task.renderedText.length);
      if (delta) body.appendChild(document.createTextNode(delta));
      task.renderedText = task.text;
    } else {
      setMarkdown(body, text, final);
      task.renderedText = task.text;
    }
    task.card.dataset.messageText = task.text;
    task.card.classList.toggle("pending", !task.done && !task.text);
    task.card.classList.toggle("streaming", !task.done && !!task.text && !task.messageFinal);
    if (task.reasoning) appendReasoning(task.card, task.reasoning);
    if (task.budgetExhausted) markBudgetExhausted(task.card);
    if (task.state === "succeeded") renderTaskArtifacts(task.card, task, task.id);
    if (task.liveHtml) task.card.dataset.hasHtml = "true";
  }

  // A quiet line under a complete reply whose turn ended there because its token or cost budget
  // ran out (turn.completed budget_exhausted): nothing failed, and nothing is left to do.
  function markBudgetExhausted(card) {
    if (!card || card.querySelector(".budget-note")) return;
    const note = document.createElement("p");
    note.className = "budget-note";
    note.textContent = t("已达到本轮预算上限");
    card.querySelector(".message-body")?.after(note);
  }

