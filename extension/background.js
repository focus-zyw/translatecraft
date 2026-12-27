"use strict";

const DEFAULT_SETTINGS = {
  port: 18765,
  direction: "auto", // "auto" | "en2zh" | "zh2en"
  displayMode: "bilingual", // "bilingual" | "target-only"
  stylePreset: "accent", // "accent" | "underline" | "subtle" | "plain"
  autoHosts: [],
};

let cachedSettings = null;
let portRevision = 0;
const activeBatches = new Set();
const portChanged = "工作台端口已更改，请手动重试未完成的段落";

function normalizeSettings(stored) {
  const raw = stored || {};
  const port = Number(raw.port);
  return {
    port: Number.isInteger(port) && port >= 1024 && port <= 65535 ? port : DEFAULT_SETTINGS.port,
    direction: ["auto", "en2zh", "zh2en"].includes(raw.direction)
      ? raw.direction
      : DEFAULT_SETTINGS.direction,
    displayMode: ["bilingual", "target-only"].includes(raw.displayMode)
      ? raw.displayMode
      : DEFAULT_SETTINGS.displayMode,
    stylePreset: ["accent", "underline", "subtle", "plain"].includes(raw.stylePreset)
      ? raw.stylePreset
      : DEFAULT_SETTINGS.stylePreset,
    autoHosts: Array.isArray(raw.autoHosts)
      ? Array.from(
          new Set(raw.autoHosts.map((h) => String(h || "").trim().toLowerCase()).filter(Boolean))
        )
      : [],
  };
}

async function getSettings() {
  if (cachedSettings) return cachedSettings;
  const revision = portRevision;
  const stored = await chrome.storage.local.get(Object.keys(DEFAULT_SETTINGS));
  if (revision !== portRevision) return getSettings();
  cachedSettings = normalizeSettings(stored);
  return cachedSettings;
}

chrome.storage.onChanged.addListener((changes, area) => {
  if (area === "local") {
    cachedSettings = null;
    if (changes.port && normalizeSettings({port: changes.port.oldValue}).port !==
        normalizeSettings({port: changes.port.newValue}).port) {
      portRevision++;
      for (const stop of activeBatches) stop();
    }
  }
});

async function saveSettings(patch) {
  const current = await getSettings();
  const next = normalizeSettings({ ...current, ...(patch || {}) });
  cachedSettings = next;
  await chrome.storage.local.set(next);
  return next;
}

async function prewarmDaemonPool(portOverride) {
  const settings = await getSettings();
  const port = portOverride || settings.port;
  try {
    await daemonFetch(port, "/api/warmup?pool=1", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ pool: true }),
    });
    return { ok: true };
  } catch {
    return { ok: false };
  }
}

async function fetchDaemonStatus(portOverride) {
  const requested = normalizeSettings({ port: portOverride ?? (await getSettings()).port }).port;
  // Only probe the configured port and the workbench's designated fallback.
  for (const port of [requested, requested === 65535 ? requested - 1 : requested + 1]) {
    try {
      const resp = await fetch(`http://127.0.0.1:${port}/api/status`, {
        method: "GET", signal: AbortSignal.timeout(800), cache: "no-store",
        credentials: "omit", redirect: "error",
      });
      if (!resp.ok) continue;
      const status = await resp.json();
      if (status?.protocol === "translatecraft-workbench/1" && status.port === port &&
          (port === requested || status.requested_port === requested)) {
        return { ok: true, port, status };
      }
    } catch { /* Unavailable or incompatible. Never send content on probe failure. */ }
  }
  return { ok: false, port: requested,
    error: `未找到兼容的 TranslateCraft 服务。请启动或更新工作台，并核对扩展端口（当前 ${requested}）。` };
}

async function daemonFetch(requested, path, options) {
  const revision = portRevision;
  const result = await fetchDaemonStatus(requested);
  if (revision !== portRevision) throw new Error(portChanged);
  if (!result.ok) throw new Error(result.error);
  if (options.signal?.aborted) throw new Error("请求已取消");
  return fetch(`http://127.0.0.1:${result.port}${path}`, {
    ...options, credentials: "omit", redirect: "error",
  });
}

async function ensureTabInjected(tabId) {
  try {
    await chrome.scripting.insertCSS({ target: { tabId }, files: ["content.css"] });
  } catch {
    /* ignore if already injected or restricted page */
  }
  await chrome.scripting.executeScript({ target: { tabId }, files: ["content.js"] });
}

async function sendToTabWithAutoInject(tabId, message) {
  try {
    const res = await chrome.tabs.sendMessage(tabId, message);
    return { ok: true, result: res };
  } catch {
    try {
      await ensureTabInjected(tabId);
      const res = await chrome.tabs.sendMessage(tabId, message);
      return { ok: true, result: res };
    } catch (err) {
      return {
        ok: false,
        error: "当前页面不支持脚本注入（如 edge://、chrome:// 或扩展商店页），请切换至普通网页后重试。",
        detail: String(err && err.message ? err.message : err),
      };
    }
  }
}

async function sendToActiveTab(message) {
  const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
  const tab = tabs && tabs[0];
  if (!tab || !tab.id) return { ok: false, error: "当前没有活动标签页" };
  return sendToTabWithAutoInject(tab.id, message);
}

async function injectAllOpenWebTabs() {
  try {
    const tabs = await chrome.tabs.query({ url: ["http://*/*", "https://*/*"] });
    for (const tab of tabs) {
      if (tab.id) {
        ensureTabInjected(tab.id).catch(() => {});
      }
    }
  } catch {
    /* ignore */
  }
}

const materialNames = { word: "生词本", sentence: "例句本", expression: "表达库" };

async function collectMaterial(kind, english, chinese = "") {
  if (!Object.hasOwn(materialNames, kind) || typeof english !== "string" || typeof chinese !== "string" ||
      !/[a-z]/i.test(english)) return "请选择英文内容";
  if (english.length > 10000 || chinese.length > 10000) return "选文过长，请分段收藏";
  try {
    const { port } = await getSettings();
    const response = await daemonFetch(port, "/api/materials/collect", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ kind, english, chinese }), signal: AbortSignal.timeout(8000),
    });
    const result = await response.json();
    return response.ok && result.saved ? "已收藏至" + materialNames[kind] : result.error || "收藏失败，请更新桌面服务";
  } catch {
    return "收藏未确认，请检查本机服务后重试";
  }
}

async function sendSelection(text) {
  if (!text?.trim() || text.length > 12000) return "请选取 1 至 12000 个字符";
  try {
    const { port } = await getSettings();
    const response = await daemonFetch(port, "/api/desktop/selection", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text }), signal: AbortSignal.timeout(8000),
    });
    const result = await response.json();
    return response.ok && result.sent ? "已发送至工作台，请确认选文" : result.error || "请更新工作台";
  } catch {
    return "请检查工作台是否启动及扩展端口设置";
  }
}

function registerContextMenus() {
  chrome.contextMenus.removeAll(() => {
    chrome.contextMenus.create({ id: "tc-open-desk", title: "发送选文到互译工作台",
      contexts: ["selection"], documentUrlPatterns: ["http://*/*", "https://*/*"] });
    for (const [kind, name] of Object.entries(materialNames)) {
      chrome.contextMenus.create({ id: "tc-collect-" + kind, title: "收藏选文到" + name,
        contexts: ["selection"], documentUrlPatterns: ["http://*/*", "https://*/*"] });
    }
    chrome.contextMenus.create({
      id: "tc-toggle-page",
      title: "TranslateCraft：双语翻译 / 还原当前网页 (Alt+A)",
      contexts: ["page", "selection"],
    });
    chrome.contextMenus.create({
      id: "tc-toggle-mode",
      title: "TranslateCraft：切换双语对照 / 仅看译文 (Alt+S)",
      contexts: ["page", "selection"],
    });
  });
}

chrome.runtime.onInstalled.addListener(() => {
  registerContextMenus();
  injectAllOpenWebTabs();
});
chrome.runtime.onStartup.addListener(registerContextMenus);

function handleContextMenu(info, tab) {
  if (!tab || !tab.id) return;
  const desk = info.menuItemId === "tc-open-desk";
  if (desk || String(info.menuItemId).startsWith("tc-collect-")) {
    const kind = info.menuItemId.slice("tc-collect-".length);
    return (desk ? sendSelection(info.selectionText) : collectMaterial(kind, info.selectionText)).then(async message => {
      const reply = await sendToTabWithAutoInject(tab.id, { type: "TC_COLLECTION_STATUS", message });
      if (!reply.ok) {
        chrome.action.setTitle({ tabId: tab.id, title: message });
        chrome.action.setBadgeText({ tabId: tab.id, text: message.startsWith("已") ? "✓" : "!" });
      }
    });
  }
  if (info.menuItemId === "tc-toggle-page") {
    sendToTabWithAutoInject(tab.id, { type: "TC_TOGGLE_PAGE" });
  } else if (info.menuItemId === "tc-toggle-mode") {
    sendToTabWithAutoInject(tab.id, { type: "TC_TOGGLE_MODE" });
  }
}
chrome.contextMenus.onClicked.addListener(handleContextMenu);

chrome.commands.onCommand.addListener((command) => {
  if (command === "toggle-page-translate") {
    sendToActiveTab({ type: "TC_TOGGLE_PAGE" });
  } else if (command === "toggle-display-mode") {
    sendToActiveTab({ type: "TC_TOGGLE_MODE" });
  }
});

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (!msg || typeof msg.type !== "string") return false;

  if (msg.type === "TC_COLLECT" && _sender.tab) {
    collectMaterial(msg.kind, msg.english, msg.chinese).then(sendResponse);
    return true;
  }

  if (msg.type === "TC_TAB_ACTION" && typeof msg.tabId === "number" && msg.payload) {
    sendToTabWithAutoInject(msg.tabId, msg.payload).then(sendResponse);
    return true;
  }

  if (msg.type === "TC_GET_STATUS") {
    fetchDaemonStatus(msg.port).then(sendResponse);
    return true;
  }

  if (msg.type === "TC_PREWARM_POOL") {
    prewarmDaemonPool(msg.port).then(sendResponse);
    return true;
  }

  if (msg.type === "TC_PRACTICE_KEY") {
    const bytes = new TextEncoder().encode(JSON.stringify(msg.material));
    crypto.subtle.digest("SHA-256", bytes).then(buffer =>
      sendResponse(Array.from(new Uint8Array(buffer), n => n.toString(16).padStart(2, "0")).join(""))
    ).catch(() => sendResponse(null));
    return true;
  }

  if (msg.type === "TC_PRACTICE") {
    getSettings().then(async ({ port }) => {
      const response = await daemonFetch(port, "/api/practice", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(msg.body), signal: AbortSignal.timeout(3000),
      });
      if (response.status === 409) return { conflict: true };
      return response.ok ? response.json() : null;
    }).then(sendResponse).catch(() => sendResponse(null));
    return true;
  }

  if (msg.type === "TC_SPEECH_RATE") {
    getSettings().then(async ({ port }) => {
      const write = msg.rate !== undefined;
      if (write && ![0.5, 0.75, 0.9, 1, 1.25, 1.5].includes(msg.rate)) return null;
      const response = await daemonFetch(port, "/api/speech/rate", {
        method: write ? "POST" : "GET",
        headers: { "Content-Type": "application/json" },
        body: write ? JSON.stringify({ rate: msg.rate }) : undefined,
        signal: AbortSignal.timeout(2500),
      });
      if (!response.ok) return null;
      return response.json();
    }).then(sendResponse).catch(() => sendResponse(null));
    return true;
  }

  if (msg.type === "TC_GET_SETTINGS") {
    getSettings().then((settings) => sendResponse({ ok: true, settings }));
    return true;
  }

  if (msg.type === "TC_SAVE_SETTINGS") {
    saveSettings(msg.patch).then(async (settings) => {
      const tabs = await chrome.tabs.query({});
      for (const tab of tabs) {
        if (tab.id) {
          chrome.tabs.sendMessage(tab.id, { type: "TC_SETTINGS_UPDATED", settings }).catch(() => {});
        }
      }
      sendResponse({ ok: true, settings });
    });
    return true;
  }

  if (msg.type === "TC_OPEN_WORKBENCH") {
    fetchDaemonStatus().then((settings) => {
      if (!settings.ok) return sendResponse(settings);
      chrome.tabs.create({ url: `http://127.0.0.1:${settings.port}/${msg.materials ? "#materials" : ""}` });
      sendResponse({ ok: true });
    });
    return true;
  }

  return false;
});

chrome.runtime.onConnect.addListener((port) => {
  if (port.name !== "tc-batch-stream") return;

  const controller = new AbortController();
  let started = false;
  let closed = false;

  const stop = () => forward({ type: "error", error: portChanged });
  function close() {
    activeBatches.delete(stop);
    closed = true;
    controller.abort();
  }
  port.onDisconnect.addListener(close);

  function forward(ev) {
    if (closed) return;
    try {
      port.postMessage(ev);
    } catch {
      close();
      return;
    }
    if (ev.type === "done" || ev.type === "error") close();
  }

  port.onMessage.addListener(async (req) => {
    if (closed || started) return;
    started = true;
    if (!req || !Array.isArray(req.items) || !req.items.length) {
      forward({ type: "done", total: 0 });
      return;
    }

    activeBatches.add(stop);
    let apiPort;
    try {
      const settings = cachedSettings || (await getSettings());
      if (closed) return;
      apiPort = settings.port;
      if (req.requestedPort !== undefined && req.requestedPort !== apiPort) throw new Error(portChanged);
      const resp = await daemonFetch(apiPort, "/api/translate/batch", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          items: req.items,
          direction: req.direction || settings.direction || "auto",
          bypass_cache: Boolean(req.bypassCache),
        }),
        signal: controller.signal,
      });

      if (!resp.ok || !resp.body) {
        const errData = await resp.json().catch(() => ({}));
        throw new Error(errData.error || `HTTP ${resp.status}`);
      }

      const reader = resp.body.getReader();
      const decoder = new TextDecoder("utf-8");
      let buffer = "";

      function consume(line) {
        if (!line.trim()) return;
        let ev;
        try {
          ev = JSON.parse(line);
        } catch {
          return; // Keep later complete items, even after a damaged line.
        }
        if (typeof ev?.type === "string") forward(ev);
      }

      while (!closed) {
        const { done, value } = await reader.read();
        if (closed) return;
        if (done) {
          consume(buffer + decoder.decode());
          if (!closed) forward({ type: "error", error: "翻译连接中断，请手动重试未完成的段落" });
          return;
        }
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n");
        buffer = lines.pop() || "";
        for (const line of lines) {
          consume(line);
          if (closed) return;
        }
      }
    } catch (err) {
      if (closed) return;
      const rawMsg = String(err?.message || err);
      const friendly = !apiPort ? "扩展设置暂不可用，请手动重试" :
        rawMsg.includes("Failed to fetch")
          ? `未连接到本机 TranslateCraft 守护进程 (127.0.0.1:${apiPort})，请先启动桌面托盘。`
          : rawMsg;
      forward({ type: "error", error: friendly });
    }
  });
});
