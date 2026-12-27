const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");

test("right click sends only the selected text to the configured desktop port", async () => {
  const menus = [], requests = [], messages = [];
  const event = () => ({ addListener(handler) { this.handler = handler; } });
  const chrome = {
    contextMenus: { removeAll: f => f(), create: m => menus.push(m), onClicked: event() },
    storage: { local: { get: async () => ({ port: 19188 }) }, onChanged: event() },
    runtime: { onInstalled: event(), onStartup: event(), onMessage: event(), onConnect: event() },
    commands: { onCommand: event() },
    tabs: { sendMessage: async (_, msg) => messages.push(msg) },
  };
  const fetch = async (url, options) => {
    assert.equal(options.redirect, "error");
    if (url.endsWith("/api/status")) return { ok: true,
      json: async () => ({ protocol: "translatecraft-workbench/1", port: 19188 }) };
    requests.push([url, options.method, JSON.parse(options.body)]);
    return { ok: true, json: async () => ({ sent: true }) };
  };
  vm.runInNewContext(fs.readFileSync(require.resolve("../extension/background.js"), "utf8"),
    { chrome, fetch, AbortSignal });
  chrome.runtime.onStartup.handler();
  assert.ok(menus.find(m => m.id === "tc-open-desk"));
  const info = { menuItemId: "tc-open-desk", selectionText: "Test phrase.", pageUrl: "private" };
  await chrome.contextMenus.onClicked.handler(info, { id: 7 });
  await chrome.contextMenus.onClicked.handler({ ...info, selectionText: " " }, { id: 7 });
  assert.deepEqual(requests, [["http://127.0.0.1:19188/api/desktop/selection", "POST", { text: "Test phrase." }]]);
  assert.match(messages[0].message, /已发送/);
  assert.match(messages[1].message, /请选取/);
});
