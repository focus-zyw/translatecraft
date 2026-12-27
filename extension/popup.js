(() => {
  "use strict";

  const els = {
    daemonDot: document.getElementById("daemon-dot"),
    daemonText: document.getElementById("daemon-text"),
    togglePageBtn: document.getElementById("toggle-page-btn"),
    togglePageLabel: document.getElementById("toggle-page-label"),
    pageProgress: document.getElementById("page-progress"),
    errorBox: document.getElementById("error-box"),
    modeButtons: Array.from(document.querySelectorAll("[data-mode]")),
    dirButtons: Array.from(document.querySelectorAll("[data-dir]")),
    styleSelect: document.getElementById("style-select"),
    autoHostRow: document.getElementById("auto-host-row"),
    autoHostCheckbox: document.getElementById("auto-host-checkbox"),
    autoHostLabel: document.getElementById("auto-host-label"),
    portDetails: document.getElementById("port-details"),
    portBadge: document.getElementById("port-badge"),
    portInput: document.getElementById("port-input"),
    savePortBtn: document.getElementById("save-port-btn"),
    openWorkbenchBtn: document.getElementById("open-workbench-btn"),
  };

  const state = {
    settings: {
      port: 18765,
      direction: "auto",
      displayMode: "bilingual",
      stylePreset: "accent",
      autoHosts: [],
    },
    tabId: null,
    host: "",
    pageActive: false,
  };

  const hasChromeRuntime =
    typeof chrome !== "undefined" && chrome.runtime && typeof chrome.runtime.sendMessage === "function";

  function showError(msg) {
    if (!msg) {
      els.errorBox.hidden = true;
      els.errorBox.textContent = "";
      return;
    }
    els.errorBox.textContent = msg;
    els.errorBox.hidden = false;
  }

  function renderSettingsUI() {
    els.modeButtons.forEach((btn) => {
      const active = btn.dataset.mode === state.settings.displayMode;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-pressed", String(active));
    });
    els.dirButtons.forEach((btn) => {
      const active = btn.dataset.dir === state.settings.direction;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-pressed", String(active));
    });
    els.styleSelect.value = state.settings.stylePreset || "accent";
    const resolvedPort = state.settings.port || 18765;
    els.portInput.value = String(resolvedPort);
    if (els.portBadge) {
      els.portBadge.textContent = `127.0.0.1:${resolvedPort}`;
    }

    if (els.autoHostRow) {
      els.autoHostRow.classList.toggle("is-disabled", !state.host);
    }
    if (state.host) {
      els.autoHostCheckbox.disabled = false;
      els.autoHostCheckbox.checked = state.settings.autoHosts.includes(state.host);
      els.autoHostLabel.textContent = `访问 ${state.host} 时自动双语翻译`;
    } else {
      els.autoHostCheckbox.disabled = true;
      els.autoHostCheckbox.checked = false;
      els.autoHostLabel.textContent = "当前页面不支持按域名自动翻译";
    }
  }

  function renderPageStats(stats) {
    if (!stats) return;
    state.pageActive = Boolean(stats.active);
    els.togglePageBtn.classList.toggle("is-active", state.pageActive);
    els.togglePageLabel.textContent = state.pageActive ? "还原当前网页原文" : "开始双语翻译此页";

    if (stats.lastError) {
      showError(stats.lastError);
    }
    if (state.pageActive) {
      const modeName = stats.displayMode === "target-only" ? "仅译文" : "双语对照";
      els.pageProgress.textContent =
        stats.loading > 0
          ? `${modeName} · 正在流式翻译 (${stats.done}/${stats.total} 段)`
          : `${modeName} · 已完成 ${stats.done} 段`;
    } else {
      els.pageProgress.textContent = "悬停任意段落按 Alt+T 可单段即译";
    }
  }

  async function savePatch(patch) {
    if (!hasChromeRuntime) {
      state.settings = { ...state.settings, ...patch };
      renderSettingsUI();
      return;
    }
    const resp = await chrome.runtime.sendMessage({ type: "TC_SAVE_SETTINGS", patch });
    if (resp && resp.ok && resp.settings) {
      state.settings = resp.settings;
      renderSettingsUI();
    }
  }

  async function refreshDaemonStatus(portOverride) {
    if (!hasChromeRuntime) {
      els.daemonDot.className = "status-dot is-ready";
      els.daemonText.textContent = "预览模式";
      return;
    }
    const resp = await chrome.runtime.sendMessage({ type: "TC_GET_STATUS", port: portOverride });
    if (resp && resp.ok && resp.status) {
      const st = resp.status;
      if (els.portBadge) els.portBadge.textContent = `127.0.0.1:${resp.port}`;
      const clsMap = { ready: "is-ready", warming: "is-warming", error: "is-error" };
      els.daemonDot.className = `status-dot ${clsMap[st.state] || "is-warming"}`;
      els.daemonText.textContent = st.detail || "已连接";
      showError("");
    } else {
      els.daemonDot.className = "status-dot is-error";
      els.daemonText.textContent = "守护进程离线";
      if (els.portDetails) {
        els.portDetails.open = true;
      }
      showError(
        (resp && resp.error) ||
          "未检测到本机 TranslateCraft 守护进程，请双击 TranslateCraft.lnk（或运行 translatecraft-gui）启动。"
      );
    }
  }

  async function sendToTab(message) {
    if (!hasChromeRuntime || !state.tabId) return null;
    try {
      const resp = await chrome.runtime.sendMessage({
        type: "TC_TAB_ACTION",
        tabId: state.tabId,
        payload: message,
      });
      if (resp && resp.ok) {
        return resp.result;
      }
      showError(
        (resp && resp.error) ||
          "当前标签页不支持网页注入（如浏览器设置页/扩展商店），请切换至普通网页后再试。"
      );
      return null;
    } catch {
      showError("当前标签页不支持网页注入（如浏览器设置页/扩展商店），请切换至普通网页后再试。");
      return null;
    }
  }

  // Event bindings
  els.togglePageBtn.addEventListener("click", async () => {
    const stats = await sendToTab({ type: "TC_TOGGLE_PAGE" });
    if (stats) renderPageStats(stats);
  });

  els.modeButtons.forEach((btn) => {
    btn.addEventListener("click", async () => {
      const mode = btn.dataset.mode;
      await savePatch({ displayMode: mode });
      const stats = await sendToTab({ type: "TC_GET_PAGE_STATE" });
      if (stats) renderPageStats(stats);
    });
  });

  els.dirButtons.forEach((btn) => {
    btn.addEventListener("click", async () => {
      const dir = btn.dataset.dir;
      await savePatch({ direction: dir });
    });
  });

  els.styleSelect.addEventListener("change", () => {
    savePatch({ stylePreset: els.styleSelect.value });
  });

  els.autoHostCheckbox.addEventListener("change", () => {
    if (!state.host) return;
    const set = new Set(state.settings.autoHosts || []);
    if (els.autoHostCheckbox.checked) set.add(state.host);
    else set.delete(state.host);
    savePatch({ autoHosts: Array.from(set) });
  });

  els.savePortBtn.addEventListener("click", async () => {
    const port = Number(els.portInput.value);
    if (!Number.isInteger(port) || port < 1024 || port > 65535) {
      showError("端口号需为 1024–65535 之间的整数");
      return;
    }
    await savePatch({ port });
    els.savePortBtn.textContent = "已保存";
    setTimeout(() => {
      els.savePortBtn.textContent = "保存";
    }, 1200);
    await refreshDaemonStatus(port);
  });

  async function openWorkbench(materials) {
    if (!hasChromeRuntime) return;
    const result = await chrome.runtime.sendMessage({ type: "TC_OPEN_WORKBENCH", materials });
    if (!result?.ok) showError(result?.error || "请检查工作台端口");
  }
  els.openWorkbenchBtn.addEventListener("click", () => openWorkbench(false));
  document.getElementById("open-materials-btn").addEventListener("click", () => openWorkbench(true));

  async function boot() {
    if (!hasChromeRuntime) {
      renderSettingsUI();
      refreshDaemonStatus();
      return;
    }

    const setResp = await chrome.runtime.sendMessage({ type: "TC_GET_SETTINGS" });
    if (setResp && setResp.ok && setResp.settings) {
      state.settings = setResp.settings;
    }

    const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
    const tab = tabs && tabs[0];
    if (tab && tab.id) {
      state.tabId = tab.id;
      try {
        const u = new URL(tab.url || "");
        if (u.protocol === "http:" || u.protocol === "https:") {
          state.host = u.hostname.toLowerCase();
        }
      } catch {
        state.host = "";
      }
    }

    renderSettingsUI();
    chrome.runtime.sendMessage({ type: "TC_PREWARM_POOL" }).catch(() => {});
    await refreshDaemonStatus();

    if (state.host && state.tabId) {
      const stats = await sendToTab({ type: "TC_GET_PAGE_STATE" });
      if (stats) renderPageStats(stats);
    } else if (state.tabId) {
      els.togglePageBtn.disabled = true;
      els.pageProgress.textContent = "请在普通 HTTP/HTTPS 网页中使用整页双语翻译";
    }
  }

  boot();
})();
