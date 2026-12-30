  // ---- Start-up: the last part, so every part above is defined; it closes the page script. ----
  applyAppearance();
  try { bridge?.setUiLanguage?.(preferences.language); } catch { /* Older APKs keep native text in Chinese. */ }
  syncWidgetQuickTasks();
  resizeVisibleViewport();
  syncControls();
  if (typeof scheduleSceneProbe === "function") scheduleSceneProbe();
  (async () => {
    await loadSettings();
    if (!disposed && typeof loadCapabilities === "function") void loadCapabilities();
    if (!disposed && typeof loadUserProfiles === "function") void loadUserProfiles();
    // What first-use setup left for this start (a provider to trust, a model to prepare), or the sheet.
    if (!disposed) void resumeSetup();
    if (!disposed) await loadWorkspaces();
    if (!disposed) await loadSessions(selectedSessionId);
    if (!disposed && typeof resumeOutbox === "function") void resumeOutbox();
    if (!disposed) void showStartNotices();
    if (!disposed) refreshShareInbox();
    // 长辈模式 opens straight on its own screen.
    if (!disposed) await loadElder();
  })();
})();
