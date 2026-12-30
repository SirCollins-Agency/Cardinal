  // ---- Persistent local outbox (2.5) ---------------------------------------------------------
  // A message is written here before any network request. If the app is closed, the engine is
  // restarting, or the network drops, the same request_id is sent again later, so the server can
  // deduplicate it and no optimistic message is lost. The UI stays responsive while it drains.
  const outboxKey = "agent-mobile-outbox-v1";
  const maxOutboxEntries = 30;

  function readOutbox() {
    const saved = readStorage(outboxKey, []);
    if (!Array.isArray(saved)) return [];
    return saved.filter((entry) => entry && typeof entry.id === "string" && typeof entry.requestId === "string"
      && typeof entry.sessionId === "string" && typeof entry.payload === "object" && entry.payload)
      .filter((entry) => ["queued", "sending", "failed"].includes(entry.state))
      .slice(-maxOutboxEntries)
      .map((entry) => ({ ...entry, state: entry.state === "sending" ? "queued" : entry.state }));
  }

  let outboxEntries = readOutbox();
  let outboxFlushing = false;

  function saveOutbox() {
    outboxEntries = outboxEntries.slice(-maxOutboxEntries);
    return writeStorage(outboxKey, outboxEntries);
  }

  function newOutboxId() {
    return window.crypto?.randomUUID?.() || `outbox-${Date.now()}-${Math.random().toString(16).slice(2)}`;
  }

  function outboxAdd(entry) {
    const record = {
      id: entry.id || newOutboxId(),
      requestId: entry.requestId,
      sessionId: entry.sessionId,
      payload: entry.payload,
      plainText: entry.plainText || entry.inputText || "",
      inputText: entry.inputText || entry.plainText || "",
      imports: Array.isArray(entry.imports) ? entry.imports : [],
      state: entry.state || "queued",
      createdAt: entry.createdAt || Date.now(),
      error: "",
      route: entry.route || {},
      planMode: entry.planMode === true,
      answerMode: entry.answerMode === true,
      onDevice: entry.onDevice === true,
      voiceTurn: entry.voiceTurn === true,
      retryable: entry.retryable === true,
    };
    outboxEntries = outboxEntries.filter((item) => item.id !== record.id && item.requestId !== record.requestId);
    outboxEntries.push(record);
    saveOutbox();
    return record;
  }

  function outboxUpdate(id, patch) {
    const entry = outboxEntries.find((item) => item.id === id);
    if (!entry) return null;
    Object.assign(entry, patch);
    saveOutbox();
    return entry;
  }

  function outboxRemove(id, removeCard = false) {
    const before = outboxEntries.length;
    outboxEntries = outboxEntries.filter((item) => item.id !== id);
    if (outboxEntries.length !== before) saveOutbox();
    if (removeCard) elements.timelineList?.querySelector(`[data-outbox-id="${CSS.escape(id)}"]`)?.remove();
  }

  function outboxRemoveByRequest(requestId) {
    if (!requestId) return;
    const entries = outboxEntries.filter((item) => item.requestId === requestId);
    entries.forEach((entry) => outboxRemove(entry.id));
  }

  function outboxForSession(sessionId = currentSessionId) {
    return outboxEntries.filter((entry) => entry.sessionId === sessionId);
  }

  function outboxEntryFor(id) {
    return outboxEntries.find((entry) => entry.id === id) || null;
  }

  /** Requeue failures caused by transport or a temporary engine problem (never a rejected request). */
  function outboxQueueRetryable(sessionId = currentSessionId) {
    let changed = false;
    for (const entry of outboxEntries) {
      if (entry.sessionId === sessionId && entry.state === "failed" && entry.retryable === true) {
        entry.state = "queued";
        entry.error = "";
        changed = true;
      }
    }
    if (changed) saveOutbox();
    return changed;
  }

  /** Remove outbox entries already admitted into the conversation's event history. */
  function reconcileOutboxFromHistory(events) {
    if (!Array.isArray(events) || !outboxEntries.length) return;
    const admitted = new Set();
    for (const event of events) {
      const data = event?.data || event?.payload || {};
      if ((event?.type === "mobile.task.created" || event?.type === "mobile.task.running") && data.request_id) admitted.add(data.request_id);
    }
    if (!admitted.size) return;
    const before = outboxEntries.length;
    outboxEntries = outboxEntries.filter((entry) => !admitted.has(entry.requestId));
    if (outboxEntries.length !== before) saveOutbox();
  }

  function outboxCard(entry) {
    const existing = entry.id ? elements.timelineList.querySelector(`[data-outbox-id="${CSS.escape(entry.id)}"]`) : null;
    if (existing) return existing;
    const card = appendMessageCard("user", t("您"), entry.plainText || entry.inputText || "");
    card.dataset.outboxId = entry.id;
    card.dataset.messageText = entry.payload?.prompt || entry.plainText || "";
    card.classList.add("outbox-card");
    if (entry.state === "failed") card.classList.add("outbox-failed");
    const state = document.createElement("small");
    state.className = "outbox-state";
    state.setAttribute("role", "status");
    card.appendChild(state);
    paintOutboxCard(card, entry);
    elements.timelineList.appendChild(card);
    return card;
  }

  function paintOutboxCard(card, entry) {
    if (!card) return;
    const failed = entry.state === "failed";
    card.classList.toggle("outbox-failed", failed);
    card.classList.toggle("outbox-sending", entry.state === "sending" || entry.state === "queued");
    card.setAttribute("aria-busy", String(entry.state === "sending"));
    const state = card.querySelector(".outbox-state");
    const actions = card.querySelector(".outbox-actions");
    if (!failed) {
      if (state) state.textContent = "";
      actions?.remove();
      return;
    }
    if (state) state.textContent = t("没有发出，消息已保存在本机");
    if (!actions) {
      const bar = document.createElement("div");
      bar.className = "outbox-actions";
      const retry = document.createElement("button");
      retry.type = "button";
      retry.className = "text-action";
      retry.dataset.outboxAction = "retry";
      retry.textContent = t("重试发送");
      retry.addEventListener("click", () => void retryOutboxEntry(entry.id));
      const discard = document.createElement("button");
      discard.type = "button";
      discard.className = "text-action";
      discard.dataset.outboxAction = "discard";
      discard.textContent = t("丢弃");
      discard.addEventListener("click", () => {
        outboxRemove(entry.id, true);
        notice("");
        syncControls();
      });
      bar.append(retry, discard);
      card.appendChild(bar);
    }
  }

  function restoreOutboxCards(sessionId = currentSessionId) {
    if (!sessionId || activeTask) return;
    for (const entry of outboxForSession(sessionId)) {
      const card = outboxCard(entry);
      if (card && !card.isConnected) continue;
    }
  }

  async function retryOutboxEntry(id) {
    const entry = outboxEntryFor(id);
    if (!entry || entry.state === "sending" || outboxFlushing) return;
    outboxUpdate(id, { state: "queued", error: "" });
    elements.timelineList.querySelector(`[data-outbox-id="${CSS.escape(id)}"]`)?.remove();
    await flushOutbox(entry.sessionId);
  }

  function outboxCanFlush(sessionId = currentSessionId) {
    return !disposed && !outboxFlushing && !activeTask && !isLoadingSession && !isUploading
      && !restartPending && !localDeviceTesting && settingsAvailable && historyReady && !!sessionId
      && entrySessionMatch(sessionId);
  }
  function entrySessionMatch(sessionId) {
    return outboxEntries.some((entry) => entry.sessionId === sessionId && entry.state === "queued");
  }

  /** Drain queued messages for the open conversation, one at a time, in arrival order. */
  async function flushOutbox(sessionId = currentSessionId) {
    if (!outboxCanFlush(sessionId)) return;
    const entry = outboxEntries.find((item) => item.sessionId === sessionId && item.state === "queued");
    if (!entry) return;
    if (typeof resumeOutboxEntry !== "function") return;
    outboxFlushing = true;
    try { await resumeOutboxEntry(entry); }
    finally {
      outboxFlushing = false;
      if (!disposed && !activeTask && outboxEntries.some((item) => item.sessionId === sessionId && item.state === "queued")) {
        window.setTimeout(() => { void flushOutbox(sessionId); }, 0);
      }
    }
  }

  // Restore optimistic cards and drain the outbox once the page has settings and a conversation.
  async function resumeOutbox(sessionId = currentSessionId) {
    if (disposed || !sessionId) return;
    outboxQueueRetryable(sessionId);
    if (sessionId === currentSessionId) {
      restoreOutboxCards(sessionId);
      syncControls();
    }
    await flushOutbox(sessionId);
  }

  /** Transport/temporary failures retry on their own; a rejected request waits for the user. */
  function outboxErrorIsRetryable(error) {
    const status = Number(error?.status) || 0;
    return !status || !!error?.network || status >= 500 || status === 401 || status === 408 || status === 429;
  }
