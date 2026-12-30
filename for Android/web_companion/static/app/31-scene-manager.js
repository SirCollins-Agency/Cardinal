  // ---- Ambient Scene Manager (2.5) -------------------------------------------------------------
  // Appearance, ambient effects, conversation and capabilities are separate concerns. This coordinator
  // picks exactly one active scene and walks a fallback ladder when the phone (or the current
  // moment) cannot carry a richer one:
  //   T0 Calm      static colour field / wallpaper / poster (always available)
  //   T1 Light     low-resolution live colour drift (also for 3.5–4 GB phones)
  //   T2 Ambient   the 3D studio behind the glass, still and dimmed
  //   T3 Interactive the studio in full view (opened by the user)
  // A short circuit breaker remembers a scene that failed or dropped frames, and a captured poster of
  // the live field keeps the backdrop continuous while a heavier layer pauses or recovers.
  const sceneTierNames = ["calm", "light", "ambient", "interactive"];
  const sceneCircuitKey = "agent-mobile-scene-circuit-v1";
  const livingModes = ["auto", "static", "live", "studio"];
  const heavySuspendReasons = new Set();
  let heavyEffectsSuspended = false;
  let sceneMemoryPressure = false;
  let sceneState = { tier: 0, reason: "init", poster: false };
  let sceneSyncing = false;
  let sceneQueuedReason = "";
  let sceneProbeScheduled = false;
  let sceneProbeDone = false;
  let sceneCapabilities = { canvas: false, webgl: false, hardware: false, light: false, memory: "" };
  const sceneCircuit = (() => {
    const saved = readStorage(sceneCircuitKey, {});
    const clean = (value) => value && typeof value === "object"
      ? { failures: Number.isInteger(value.failures) && value.failures >= 0 ? Math.min(value.failures, 3) : 0,
          until: Number.isFinite(value.until) ? value.until : 0 }
      : { failures: 0, until: 0 };
    return { studio: clean(saved?.studio), live: clean(saved?.live) };
  })();

  function persistSceneCircuit() {
    writeStorage(sceneCircuitKey, sceneCircuit);
  }

  function sceneCircuitOpen(kind) {
    const entry = sceneCircuit[kind] || (sceneCircuit[kind] = { failures: 0, until: 0 });
    if (!entry.until) return false;
    if (Date.now() < entry.until) return true;
    // Cooldown finished: try the richer scene once more.
    entry.until = 0;
    entry.failures = 0;
    persistSceneCircuit();
    return false;
  }

  function resetSceneCircuit(kind) {
    if (kind && sceneCircuit[kind]) { sceneCircuit[kind] = { failures: 0, until: 0 }; }
    else for (const key of ["studio", "live"]) sceneCircuit[key] = { failures: 0, until: 0 };
    persistSceneCircuit();
  }

  function sceneMotionAllowed() {
    if (preferences.motion === "off" || preferences.motion === "reduced") return false;
    return preferences.motion === "full" || !window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches;
  }

  /** Light motion needs a modest, not flagship, phone: a small canvas is a few percent of one core. */
  function sceneLightHardware() {
    const memory = typeof navigator.deviceMemory === "number" ? navigator.deviceMemory : 8;
    const cores = navigator.hardwareConcurrency || 4;
    return cores >= 4 && memory >= 2 && !!document.getElementById("liveBackdrop")?.getContext?.("2d")
      && typeof window.requestAnimationFrame === "function";
  }

  function sceneLiveHardware() {
    return (typeof liveHardware === "function" && liveHardware()) || sceneLightHardware();
  }

  function livingMode() {
    const stored = preferences.livingBackground;
    if (livingModes.includes(stored)) return stored;
    // Migrate older installs that only had the two switches.
    const studio = preferences.studioBackdrop !== false;
    const live = preferences.liveBackdrop !== false;
    if (!studio && !live) return "static";
    if (studio && !live) return "studio";
    if (!studio && live) return "live";
    return "auto";
  }

  function scenePreferences() {
    const mode = livingMode();
    return {
      mode,
      wantsStudio: mode === "studio" || (mode === "auto" && preferences.studioBackdrop !== false),
      wantsLive: mode === "live" || (mode === "auto" && preferences.liveBackdrop !== false),
    };
  }

  function sceneDesiredTier() {
    if (disposed || heavyEffectsSuspended || sceneMemoryPressure) return 0;
    if (typeof elderShown === "function" && elderShown()) return 0;
    if (!glassSupported || document.documentElement.dataset.style !== "glass") return 0;
    if (!sceneMotionAllowed()) return 0;
    if (document.visibilityState === "hidden") return 0;
    const root = document.documentElement;
    const { wantsStudio, wantsLive } = scenePreferences();
    if (wantsStudio && typeof liveHardware === "function" && liveHardware()
      && studioBackdropPresets?.has(root.dataset.backdrop) && !backdropFailed
      && !readStorage(studioSlowKey, false) && !sceneCircuitOpen("studio")) {
      return studioViewing ? 3 : 2;
    }
    if (wantsLive && sceneLiveHardware() && liveFieldPresets?.has(root.dataset.backdrop)
      && !readStorage(liveSlowKey, false) && !sceneCircuitOpen("live")) {
      return 1;
    }
    // The user picked a richer mode but this phone only supports a calmer one: fall back rather
    // than pretending the scene is running.
    if (wantsStudio && wantsLive && sceneLiveHardware() && liveFieldPresets?.has(root.dataset.backdrop)
      && !readStorage(liveSlowKey, false) && !sceneCircuitOpen("live")) return 1;
    return 0;
  }

  function sceneTier() { return sceneState.tier; }
  function sceneIsLightTier() {
    const root = document.documentElement;
    if (sceneState.tier === 1) return !(typeof liveHardware === "function" && liveHardware());
    return root.dataset.backdrop === "plain" || root.dataset.backdrop === "custom";
  }
  function sceneAllowsStudio() { return sceneState.tier >= 2; }
  function sceneAllowsLive() { return sceneState.tier === 1; }

  function captureScenePoster(canvas) {
    if (!canvas || !canvas.width || !canvas.height) return false;
    try {
      const poster = canvas.toDataURL("image/jpeg", 0.62);
      if (!poster.startsWith("data:image/")) return false;
      document.documentElement.style.setProperty("--scene-poster", `url("${poster}")`);
      document.documentElement.dataset.scenePoster = "on";
      sceneState.poster = true;
      return true;
    } catch { return false; }
  }

  function clearScenePoster() {
    if (!sceneState.poster) return;
    document.documentElement.style.removeProperty("--scene-poster");
    delete document.documentElement.dataset.scenePoster;
    sceneState.poster = false;
  }

  function renderLivingBackgroundSetting() {
    const select = $("livingBackgroundSelector");
    const hint = $("livingBackgroundHint");
    const mode = livingMode();
    if (select && select.value !== mode) select.value = mode;
    if (hint) {
      const tier = sceneState.tier;
      if (!glassSupported) hint.textContent = t("这台手机的 WebView 不支持液态玻璃，动态背景会保持静止。");
      else if (preferences.style !== "glass") hint.textContent = t("动态背景只在液态玻璃风格下显示。");
      else if (mode === "static") hint.textContent = t("只显示静止的颜色或壁纸。");
      else if (tier === 0 && !sceneMotionAllowed()) hint.textContent = t("动画设为精简或关闭，背景保持静止。");
      else if (tier === 0 && sceneMemoryPressure) hint.textContent = t("手机内存紧张，已暂时换成静止背景。");
      else if (tier === 0 && heavyEffectsSuspended) hint.textContent = t("正在回答时暂时停在静止背景，回答结束后恢复。");
      else if (tier === 0 && mode === "studio") hint.textContent = t("这台手机无法显示 3D 工作室，已换成静止背景。");
      else if (tier === 2) hint.textContent = t("聊天背后是 3D 工作室；聊天时会暂停，回答结束后继续。");
      else if (tier === 3) hint.textContent = t("正在全屏查看可互动的 3D 工作室。");
      else if (tier === 1) hint.textContent = t("颜色缓慢流动，耗电略多；一段时间不操作或聊天时会停下。");
      else hint.textContent = t("自动选择这台手机适合的动态背景，并可在掉帧时自动降级。");
    }
    document.querySelectorAll("[data-scene-option]").forEach((button) => {
      button.setAttribute("aria-checked", String(button.dataset.sceneOption === mode));
    });
  }

  function reportSceneFailure(kind, reason = "fallback") {
    const entry = sceneCircuit[kind] || (sceneCircuit[kind] = { failures: 0, until: 0 });
    entry.failures = Math.min(3, entry.failures + 1);
    entry.until = Date.now() + Math.min(30000 * entry.failures, 180000);
    if (kind === "studio") writeStorage(studioSlowKey, true);
    if (kind === "live") writeStorage(liveSlowKey, true);
    persistSceneCircuit();
    logLifecycle(`scene ${kind} fallback: ${reason}`);
    syncSceneManager(`${kind}:${reason}`);
  }

  /** Suspend the heavy backdrop while a reply streams or the system reports memory pressure. */
  function setHeavyEffectsSuspended(suspended, reason = "manual") {
    const key = String(reason || "manual");
    if (suspended) heavySuspendReasons.add(key);
    else heavySuspendReasons.delete(key);
    const next = heavySuspendReasons.size > 0;
    if (next === heavyEffectsSuspended) return;
    heavyEffectsSuspended = next;
    syncSceneManager(next ? `suspended:${key}` : `resumed:${key}`);
  }

  function setSceneMemoryPressure(low) {
    const next = low === true;
    if (next === sceneMemoryPressure) return;
    sceneMemoryPressure = next;
    if (next) heavySuspendReasons.add("memory");
    else heavySuspendReasons.delete("memory");
    heavyEffectsSuspended = heavySuspendReasons.size > 0;
    syncSceneManager(next ? "memory-low" : "memory-ok");
  }

  function syncSceneManager(reason = "sync") {
    if (disposed) return;
    if (sceneSyncing) { sceneQueuedReason = reason; return; }
    sceneSyncing = true;
    try {
      const tier = sceneDesiredTier();
      sceneState.tier = tier;
      sceneState.reason = reason;
      if (typeof syncStudioBackdrop === "function") syncStudioBackdrop();
      if (typeof syncLiveBackdrop === "function") syncLiveBackdrop();
      const root = document.documentElement;
      root.dataset.sceneTier = String(tier);
      root.dataset.scene = sceneTierNames[tier] || "calm";
      root.dataset.sceneReason = reason;
      renderLivingBackgroundSetting();
    } finally {
      sceneSyncing = false;
    }
    if (sceneQueuedReason) {
      const queued = sceneQueuedReason;
      sceneQueuedReason = "";
      window.setTimeout(() => syncSceneManager(queued), 0);
    }
  }

  function setLivingBackgroundMode(mode) {
    if (!livingModes.includes(mode)) return;
    preferences.livingBackground = mode;
    // Keep the older two flags consistent for callers that still read them.
    if (mode === "static") { preferences.liveBackdrop = false; preferences.studioBackdrop = false; }
    else if (mode === "live") { preferences.liveBackdrop = true; preferences.studioBackdrop = false; }
    else if (mode === "studio") { preferences.liveBackdrop = false; preferences.studioBackdrop = true; }
    if (mode !== "static") {
      writeStorage(liveSlowKey, false);
      writeStorage(studioSlowKey, false);
      resetSceneCircuit();
    }
    writeStorage(settingsKey, preferences);
    if (mode === "live" || mode === "studio") clearScenePoster();
    if (typeof liveProbed !== "undefined") { /* probes are per page; a manual change re-enables immediately */ }
    syncSceneManager(`living:${mode}`);
    haptic(10);
  }

  // ---- Idle, bounded capability probe -----------------------------------------------------------
  // Runs once, while the page is idle and nothing is streaming: tries the cheapest capability first
  // and never allocates a real scene. Its result only feeds the tier decision and diagnostics.
  function scheduleSceneProbe() {
    if (sceneProbeScheduled || sceneProbeDone || disposed) return;
    sceneProbeScheduled = true;
    const run = () => {
      sceneProbeScheduled = false;
      runSceneCapabilityProbe();
    };
    if (typeof window.requestIdleCallback === "function") window.requestIdleCallback(run, { timeout: 2600 });
    else window.setTimeout(run, 1800);
  }

  function runSceneCapabilityProbe() {
    if (disposed) return;
    if (document.visibilityState === "hidden" || heavyEffectsSuspended) { scheduleSceneProbe(); return; }
    sceneProbeDone = true;
    const started = performance.now();
    let canvas = false;
    let webgl = false;
    try {
      const probe = document.createElement("canvas");
      probe.width = 1;
      probe.height = 1;
      canvas = !!probe.getContext?.("2d");
      const gl = probe.getContext?.("webgl") || probe.getContext?.("experimental-webgl");
      webgl = !!gl;
      gl?.getExtension?.("WEBGL_lose_context")?.loseContext?.();
    } catch { /* capability checks never break the page */ }
    sceneCapabilities = {
      canvas,
      webgl,
      hardware: typeof liveHardware === "function" ? !!liveHardware() : false,
      light: sceneLightHardware(),
      memory: typeof navigator.deviceMemory === "number" ? `${navigator.deviceMemory}GB` : "unknown",
      probeMs: Math.round((performance.now() - started) * 10) / 10,
    };
    document.documentElement.dataset.sceneCapability = canvas ? (webgl ? "webgl" : "canvas") : "static";
    logLifecycle(`capability probe ${sceneCapabilities.probeMs}ms`);
    syncSceneManager("capability-probe");
  }

  function logLifecycle(event) {
    // Small bounded ring in local storage, shown in device diagnostics and read by tests.
    const key = "agent-mobile-lifecycle-log-v1";
    const log = readStorage(key, []);
    const entries = Array.isArray(log) ? log : [];
    entries.push({ at: Date.now(), event: String(event).slice(0, 160) });
    writeStorage(key, entries.slice(-40));
  }

  // Lifecycle signals from the Android host and the page itself.
  window.addEventListener("agent-app-resumed", () => {
    logLifecycle("resume");
    if (!sceneProbeDone) scheduleSceneProbe();
    syncSceneManager("app-resumed");
    if (typeof resumeOutbox === "function") void resumeOutbox();
    if (typeof refreshCurrentSessionTask === "function") void refreshCurrentSessionTask();
  });
  window.addEventListener("agent-memory-pressure", (event) => {
    const low = event?.detail?.low !== false && Number(event?.detail?.level ?? 10) >= 10;
    logLifecycle(`memory-pressure:${low ? "low" : "ok"}`);
    setSceneMemoryPressure(low);
  });
  window.addEventListener("agent-app-paused", () => logLifecycle("pause"));
  window.addEventListener("agent-configuration-changed", (event) => {
    const detail = event?.detail || {};
    logLifecycle(`config:${detail.orientation ?? ""}:${detail.fontScale ?? ""}:${detail.dark ? "dark" : "light"}`);
    syncSceneManager("configuration");
  });
  window.addEventListener("agent-page-finished", () => logLifecycle("page-finished"));
  window.addEventListener("agent-renderer-recovered", (event) => {
    logLifecycle(`renderer-recovered:${event?.detail?.crashed ? "crash" : "reclaim"}`);
    syncSceneManager("renderer-recovered");
  });
  document.addEventListener("visibilitychange", () => {
    logLifecycle(document.visibilityState === "hidden" ? "hidden" : "visible");
    if (document.visibilityState === "visible") syncSceneManager("visible");
    else syncSceneManager("hidden");
  });
  window.addEventListener("pagehide", () => logLifecycle("pagehide"));
  window.addEventListener("pageshow", (event) => {
    if (event.persisted) { logLifecycle("pageshow-restore"); syncSceneManager("restored"); }
  });
  $("livingBackgroundSelector")?.addEventListener("change", () => {
    setLivingBackgroundMode($("livingBackgroundSelector").value);
  });
  document.querySelectorAll("[data-scene-option]").forEach((button) => {
    button.addEventListener("click", () => setLivingBackgroundMode(button.dataset.sceneOption));
  });
  // Exposed for the Android host and diagnostics only; never used by untrusted content.
  window.__cardinalScene = {
    tier: () => sceneState.tier,
    mode: () => livingMode(),
    capabilities: () => ({ ...sceneCapabilities }),
    setMemoryPressure: setSceneMemoryPressure,
    sync: (reason) => syncSceneManager(reason || "diagnostic"),
    lifecycle: () => readStorage("agent-mobile-lifecycle-log-v1", []),
  };
  window.__cardinalSetMemoryPressure = setSceneMemoryPressure;
  window.__cardinalLifecycle = logLifecycle;
