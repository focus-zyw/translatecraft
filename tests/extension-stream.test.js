const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const background = fs.readFileSync(require.resolve("../extension/background.js"), "utf8");
const event = () => ({ addListener(fn) { this.fire = fn; } });
const request = { items: [{ id: "one", text: "Synthetic example" }] };

function broker({ settings = async () => ({}), chunks = [], onProbe, onRead } = {}) {
  const messages = [], calls = [];
  const port = { name: "tc-batch-stream", onMessage: event(), onDisconnect: event(),
    postMessage(message) { messages.push(message); } };
  const chrome = {
    contextMenus: { onClicked: event() },
    storage: { local: { get: settings }, onChanged: event() },
    runtime: { onInstalled: event(), onStartup: event(), onMessage: event(), onConnect: event() },
    commands: { onCommand: event() },
  };
  vm.runInNewContext(background, { chrome, AbortController, AbortSignal, TextDecoder,
    async fetch(url, opts) {
      assert.equal(opts.redirect, "error");
      const changePort = (newValue = 19188, oldValue = 18765) =>
        chrome.storage.onChanged.fire({ port: { oldValue, newValue } }, "local");
      if (url.endsWith("/api/status")) {
        onProbe?.(changePort);
        return { ok: true,
          json: async () => ({ protocol: "translatecraft-workbench/1", port: 18765 }) };
      }
      calls.push({ url, opts });
      return { ok: true, body: { getReader: () => ({
        read: async () => {
          onRead?.(changePort);
          return chunks.length ? { value: Buffer.from(chunks.shift()) } : { done: true };
        },
      }) } };
    },
  });
  chrome.runtime.onConnect.fire(port);
  return { port, messages, calls };
}

for (const phase of ["onProbe", "onRead"]) {
  test("port change stops old batch without replay during " + phase, async () => {
    const { port, messages, calls } = broker({
      [phase]: change => change(),
      chunks: ['{"type":"item","item":{"id":"one","translation":"old"}}\n{"type":"done"}\n'],
    });
    await port.onMessage.fire(request);
    assert.equal(calls.length, phase === "onProbe" ? 0 : 1);
    assert.deepEqual(messages.map(m => m.type), ["error"]);
    assert.match(messages[0].error, /端口/);
  });
}

test("disconnect while loading settings never posts translation text", async () => {
  let resolve;
  const { port, messages, calls } = broker({ settings: () => new Promise(r => { resolve = r; }) });
  const started = port.onMessage.fire(request);
  port.onDisconnect.fire();
  resolve({});
  await started;
  assert.equal(calls.length, 0);
  assert.equal(messages.length, 0);
});

test("premature EOF preserves streamed items and reports interruption without retry", async () => {
  const { port, messages, calls } = broker({ chunks: [
    '{"type":"item","item":{"id":"one","translation":"示例"}}\n{"type":"part',
    'ial","partial":{"id":"two","text":"未完"}}\n{"type":"do',
  ] });
  await port.onMessage.fire(request);
  assert.deepEqual(messages.map(e => e.type), ["item", "partial", "error"]);
  assert.equal(calls.length, 1);
});

test("one terminal event and one request per extension port", async () => {
  const { port, messages, calls } = broker({ chunks: ['{"type":"done","total":1}\n{"type":"error"}\n'] });
  await Promise.all([port.onMessage.fire(request), port.onMessage.fire(request)]);
  assert.deepEqual(messages.map(e => e.type), ["done"]);
  assert.equal(calls.length, 1);
});

test("a final event without a newline is delivered once", async () => {
  const { port, messages } = broker({ chunks: ['{"type":"do', 'ne","total":1}'] });
  await port.onMessage.fire(request);
  assert.deepEqual(messages.map(e => e.type), ["done"]);
});

const content = fs.readFileSync(require.resolve("../extension/content.js"), "utf8");
function page({ fail = "", beforeFlush } = {}) {
  const records = ["Alpha", "Beta", "Alpha"].map((text, i) => ({
    text, id: String(i), status: "queued", direction: "en2zh",
    el: { isConnected: true, setAttribute() {} },
    wrap: { classList: { add() {}, remove() {} }, textContent: "loading" },
  }));
  const observed = [], sent = [], ports = [];
  const state = {
    active: true, resolvedDirection: "en2zh", roundChars: 0, roundItems: 0,
    elementsById: new Map(records.map(r => [r.id, r])), pageMemCache: new Map(),
    queuedIds: new Set(records.map(r => r.id)), inFlightIds: new Set(), activePorts: new Set(),
    intersectionObserver: { observe(el) { observed.push(el); }, unobserve() {}, disconnect() {} },
  };
  state.idByElement = new WeakMap();
  state.nextId = 3;
  state.settings = { direction: "auto", displayMode: "target-only" };
  const watchers = new Map();
  for (const rec of records) {
    const attrs = new Map();
    Object.assign(rec.el, {
      nodeType: 1, tagName: "P", childNodes: [{ nodeType: 3, nodeValue: rec.text }, rec.wrap],
      appendChild(child) { this.childNodes.push(child); child.parentNode = this; },
      getAttribute: key => attrs.get(key), removeAttribute: key => attrs.delete(key),
      setAttribute: (key, value) => attrs.set(key, value),
    });
    Object.assign(rec.wrap, {
      tagName: "TC-BILINGUAL-BLOCK", nodeType: 1, parentNode: rec.el,
      remove() {
        this.parentNode = null;
        rec.el.childNodes = rec.el.childNodes.filter(n => n !== this);
      },
    });
    state.idByElement.set(rec.el, rec.id);
  }
  function connect() {
    if (fail === "connect") throw Error("context invalidated");
    const port = { onMessage: event(), onDisconnect: event(),
      disconnect() { this.disconnected = true; },
      postMessage(req) {
        if (fail === "send") throw Error("port disconnected");
        sent.push(req);
      },
    };
    ports.push(port);
    return port;
  }
  const ctx = {
    MutationObserver: class {
      constructor(callback) { this.callback = callback; }
      observe(el, options) { this.el = el; this.options = options; watchers.set(el, this); }
      disconnect() { watchers.delete(this.el); }
    },
    chrome: { runtime: { connect, onMessage: event() } }, getStats() {}, document: {
      createElement(tag) { return {
        nodeType: 1, tagName: tag.toUpperCase(), dataset: {}, setAttribute() {},
        classList: { add() {}, remove() {} }, remove() { this.parentNode = null; },
      }; },
    }, window: { getComputedStyle() {}, addEventListener(name, fn) { this[name] = fn; } }, reader: null,
    MAX_CONCURRENT_PORTS: 1, MAX_WAVE_ITEMS: 15, MAX_WAVE_CHARS: 3800,
    state, updateFloatingPill() {}, addReader() {}, applyElementPresentation() {},
    renderInlineCodeSafe(wrap, text) { wrap.textContent = text; },
  };
  vm.runInNewContext(content.slice(content.indexOf("  const FORBIDDEN_TAGS"), content.indexOf("  function isElementVisible(")) +
    content.slice(content.indexOf("  function applyElementPresentation("),
    content.indexOf("  function observeElement(")) +
    content.slice(content.indexOf("  chrome.runtime.onMessage.addListener("), content.indexOf("  // Boot:")) +
    content.slice(content.indexOf("  function translateSingleHoveredBlock("), content.indexOf("  // Hover single-paragraph")) +
    content.slice(content.indexOf("  function startPageTranslation("), content.indexOf("  let lastTogglePageAt")), ctx);
  beforeFlush?.(records);
  ctx.flushNextBatch();
  ctx.findHoverCandidate = el => el;
  return { records, observed, sent, ports, state, ctx, watchers };
}

for (const terminal of ["disconnect", "done", "error"]) {
  test(`page keeps completed groups and never requeues interrupted partials on ${terminal}`, () => {
    const { records, observed, sent, ports, state } = page();
    const port = ports[0];
    assert.equal(sent[0].items.length, 2);
    port.onMessage.fire({ type: "item", item: { id: "0", translation: "finished" } });
    port.onMessage.fire({ type: "partial", partial: { id: "1", text: "unfinished" } });
    if (terminal === "disconnect") port.onDisconnect.fire();
    else port.onMessage.fire({ type: terminal });
    assert.deepEqual(records.map(r => r.status), ["done", "error", "done"]);
    assert.equal(records[2].wrap.textContent, "finished");
    assert.equal(state.pageMemCache.size, 1);
    assert.equal(state.inFlightIds.size, 0);
    assert.equal(observed.length, 0);
    assert.equal(sent.length, 1);
    records[1].wrap.onclick({ isTrusted: true, stopPropagation() {} });
    assert.equal(sent.length, 2);
    assert.equal(sent[1].items.length, 1);
    assert.equal(sent[1].items[0].text, "Beta");
  });
}

for (const fail of ["connect", "send"]) {
  test(`failure during port ${fail} releases all in-flight records`, () => {
    const { state, records, sent } = page({ fail });
    assert.equal(state.activePorts.size, 0);
    assert.equal(state.inFlightIds.size, 0);
    assert.ok(records.every(rec => rec.status === "error"));
    assert.equal(sent.length, 0);
  });
}

test("blank or duplicate final events never replace a completed translation", () => {
  const { ports, records, sent, state } = page();
  const port = ports[0];
  for (const [id, translation] of [["0", "first"], ["0", "second"], ["1", "  "]]) {
    port.onMessage.fire({ type: "item", item: { id, translation } });
  }
  port.onMessage.fire({ type: "done" });
  assert.equal(records[0].wrap.textContent, "first");
  assert.equal(records[1].status, "error");
  assert.equal(state.pageMemCache.size, 1);
  records[1].wrap.onclick({ isTrusted: false, stopPropagation() {} });
  assert.equal(sent.length, 1);
});

test("late port messages and disconnects cannot alter a restarted page", () => {
  const { records, ports, state, ctx } = page();
  const old = ports[0];
  ctx.stopPageTranslation();
  assert.equal(state.inFlightIds.size, 0);
  state.active = true;
  ctx.enqueueRecord(records[0], true);
  old.onMessage.fire({ type: "partial", partial: { id: "0", text: "obsolete" } });
  old.onMessage.fire({ type: "item", item: { id: "0", translation: "obsolete" } });
  old.onDisconnect.fire();
  assert.equal(records[0].status, "loading");
  assert.equal(state.pageMemCache.size, 0);
  assert.equal(state.inFlightIds.size, 1);
  ports[1].onMessage.fire({ type: "item", item: { id: "0", translation: "fresh" } });
  assert.equal(records[0].wrap.textContent, "fresh");
});

test("pagehide closes active translation ports even without speech support", () => {
  const { ctx, state, ports, records, sent } = page();
  const old = ports[0];
  old.onMessage.fire({ type: "item", item: { id: "0", translation: "complete" } });
  ctx.window.pagehide();
  assert.equal(old.disconnected, true);
  assert.equal(state.active, false);
  assert.equal(state.activePorts.size, 0);
  old.onMessage.fire({ type: "item", item: { id: "1", translation: "obsolete" } });
  assert.deepEqual(records.map(r => r.status), ["done", "idle", "done"]);
  assert.equal(state.pageMemCache.size, 1);
  assert.equal(sent.length, 1);
});

test("late allowlist settings cannot auto-start translation after Stop", async () => {
  const { ctx } = page();
  ctx.window.location = { hostname: "example.invalid" };
  ctx.safeSendMessage = async () => ({ ok: true, settings: { autoHosts: ["example.invalid"] } });
  let starts = 0;
  ctx.startPageTranslation = () => ++starts;
  vm.runInNewContext(content.slice(content.indexOf("  // Boot:"), content.lastIndexOf("})();")), ctx);
  ctx.stopPageTranslation();
  await Promise.resolve();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(starts, 0);
});

test("queued text replaced before dispatch is never sent", () => {
  const { sent } = page({ beforeFlush(records) {
    records[1].el.childNodes[0].nodeValue = "Replacement";
  } });
  assert.deepEqual(Array.from(sent[0].items, item => item.text), ["Alpha"]);
});

test("a changed lead cannot receive a partial or final meant for its unchanged duplicate", () => {
  const { ports, records, state, sent } = page();
  records[0].el.childNodes[0].nodeValue = "Changed";
  ports[0].onMessage.fire({ type: "partial", partial: { id: "0", text: "partial" } });
  assert.equal(records[0].wrap.parentNode, null);
  assert.equal(records[2].wrap.textContent, "partial");
  ports[0].onMessage.fire({ type: "item", item: { id: "0", translation: "final" } });
  assert.equal(state.elementsById.has("0"), false);
  assert.equal(records[2].wrap.textContent, "final");
  assert.equal(state.pageMemCache.has("en2zh::Changed"), false);
  assert.equal(sent.length, 1);
});

test("a detached translation wrapper cannot mark replacement content translated", () => {
  const { records, ports, state } = page();
  records[1].wrap.remove();
  ports[0].onMessage.fire({ type: "item", item: { id: "1", translation: "obsolete" } });
  assert.equal(records[1].el.getAttribute("data-tc-translated"), undefined);
  assert.equal(state.pageMemCache.size, 0);
});

test("editing a translated paragraph restores the original without dispatching new text", () => {
  const { ports, records, watchers, state, sent, ctx } = page();
  ports[0].onMessage.fire({ type: "item", item: { id: "0", translation: "finished" } });
  const { el, wrap } = records[0];
  const watcher = watchers.get(el);
  assert.equal(watcher?.options.characterData, true);
  watcher.callback([{ target: wrap }]);
  assert.equal(el.getAttribute("data-tc-translated"), "1");
  el.childNodes[0].nodeValue = "Edited";
  watcher.callback([{ target: el.childNodes[0] }]);
  assert.equal(wrap.parentNode, null);
  assert.equal(el.getAttribute("data-tc-translated"), undefined);
  assert.equal(el.getAttribute("data-tc-mode"), undefined);
  assert.equal(state.idByElement.has(el), false);
  assert.equal(watchers.has(el), false);
  assert.equal(sent.length, 1);
  ctx.stopPageTranslation();
  assert.equal(watchers.size, 0);
});

test("explicit hover after Stop translates edited text instead of showing the old result", () => {
  const { ports, records, ctx, sent, state } = page();
  ports[0].onMessage.fire({ type: "item", item: { id: "0", translation: "finished" } });
  ctx.stopPageTranslation();
  const { el } = records[0];
  el.childNodes[0].nodeValue = "Edited phrase";
  ctx.translateSingleHoveredBlock(el);
  assert.equal(state.active, false);
  assert.equal(sent.length, 2);
  assert.equal(sent[1].items.length, 1);
  assert.equal(sent[1].items[0].text, "Edited phrase");
});

test("inactive direction change invalidates a pinned batch without translating the page", () => {
  const { state, ports, ctx, sent, records } = page();
  ctx.stopPageTranslation();
  const { el } = records[0];
  ctx.translateSingleHoveredBlock(el);
  const old = ports[1];
  const item = sent[1].items[0];
  ctx.chrome.runtime.onMessage.fire({ type: "TC_SETTINGS_UPDATED", settings: { direction: "zh2en" } },
    null, () => {});
  old.onMessage.fire({ type: "item", item: { id: item.id, translation: "obsolete" } });
  assert.equal(state.active, false);
  assert.equal(state.pageMemCache.size, 0);
  assert.equal(sent.length, 2);
  ctx.translateSingleHoveredBlock(el);
  assert.equal(sent.length, 3);
  assert.equal(sent[2].items[0].direction, "zh2en");
});

test("hover lookup uses the requested direction even when a hidden translation exists", () => {
  const { state, ports, ctx, sent, records } = page();
  ports[0].onMessage.fire({ type: "item", item: { id: "0", translation: "old" } });
  ctx.stopPageTranslation();
  state.settings.direction = "zh2en";
  ctx.translateSingleHoveredBlock(records[0].el);
  assert.equal(sent.length, 2);
  assert.equal(sent[1].items[0].direction, "zh2en");
  assert.equal(state.pageMemCache.has("zh2en::Alpha"), false);
});

test("removed subtrees release records and observers while moved paragraphs survive", () => {
  const { records, ctx, state, watchers, ports, sent } = page();
  ctx.document.body = {};
  ctx.pickContentRoot = () => ctx.document.body;
  ctx.scanAndObserve = () => {};
  ctx.startPageTranslation();
  const observer = watchers.get(ctx.document.body);
  ports[0].onMessage.fire({ type: "item", item: { id: "0", translation: "finished" } });
  const [removed, pending, moved] = records;
  const unobserved = [];
  state.intersectionObserver.unobserve = el => unobserved.push(el);
  state.hoverEl = removed.el;
  removed.el.isConnected = pending.el.isConnected = false;
  removed.el.childNodes[0].nodeValue = "edited";
  observer.callback([{ removedNodes: [{ nodeType: 1 }, moved.el], addedNodes: [moved.el] }]);
  assert.deepEqual([...state.elementsById.values()], [moved]);
  assert.deepEqual(unobserved, [removed.el, pending.el]);
  assert.equal(state.hoverEl, null);
  assert.equal(state.inFlightIds.size, 0);
  assert.equal(state.idByElement.has(removed.el), false);
  assert.equal(watchers.has(removed.el), false);
  assert.equal(removed.el.childNodes[0].nodeValue, "edited");
  assert.ok(watchers.has(moved.el));
  assert.equal(moved.wrap.textContent, "finished");
  ports[0].onMessage.fire({ type: "item", item: { id: "1", translation: "late" } });
  assert.equal(pending.status, "retired");
  for (let i = 0; i < 100; i++) {
    removed.el.isConnected = true;
    const next = ctx.ensureRecord(removed.el, "edited");
    ctx.completeRecord(next, "replacement");
    assert.ok(watchers.has(removed.el));
    removed.el.isConnected = false;
    observer.callback([{ removedNodes: [removed.el], addedNodes: [] }]);
    assert.equal(state.elementsById.size, 1);
    assert.equal(watchers.size, 2);
  }
  ctx.stopPageTranslation();
  assert.equal(watchers.size, 0);
  observer.callback([{ removedNodes: [], addedNodes: [removed.el] }]);
  assert.equal(moved.el.getAttribute("data-tc-mode"), "original");
  assert.equal(sent.length, 1);
});

test("repeated source edits bound the page cache and keep recently reused translations", () => {
  const { records, state, ports, ctx, watchers, sent } = page();
  const [visible, editing] = records;
  ports[0].onMessage.fire({ type: "item", item: { id: "0", translation: "visible" } });
  ports[0].onMessage.fire({ type: "item", item: { id: "1", translation: "initial" } });
  ports[0].onMessage.fire({ type: "done" });
  const el = editing.el;
  function replace(text) {
    el.childNodes[0].nodeValue = text;
    watchers.get(el).callback();
    return ctx.ensureRecord(el, text);
  }
  for (let i = 0; i < 512; i++) {
    ctx.completeRecord(replace("paragraph " + i), "result " + i);
    if (i % 100 === 0) {
      const reused = replace("Beta");
      ctx.enqueueRecord(reused);
      assert.equal(reused.wrap.textContent, "initial");
    }
  }
  assert.equal(state.pageMemCache.size, 256);
  assert.equal(state.pageMemCache.has("en2zh::paragraph 0"), false);
  assert.equal(state.pageMemCache.get("en2zh::Beta"), "initial");
  assert.equal(state.pageMemCache.get("en2zh::paragraph 511"), "result 511");
  assert.equal(visible.wrap.textContent, "visible");
  assert.equal(sent.length, 1);
});

test("one trusted retry restores identical failed paragraphs without replaying other errors", () => {
  const { records, ports, sent } = page();
  ports[0].onMessage.fire({ type: "error" });
  records[2].wrap.onclick({ isTrusted: true, stopPropagation() {} });
  assert.equal(sent.length, 2);
  assert.equal(sent[1].items.length, 1);
  assert.equal(sent[1].items[0].text, "Alpha");
  assert.deepEqual(records.map(r => r.status), ["loading", "error", "loading"]);
  ports[1].onMessage.fire({ type: "item", item: { id: sent[1].items[0].id, translation: "ready" } });
  ports[1].onMessage.fire({ type: "done" });
  assert.deepEqual(records.map(r => r.status), ["done", "error", "done"]);
  assert.equal(sent.length, 2);
});

test("an edited retry target cannot authorize a request for another matching paragraph", () => {
  const { records, ports, sent } = page();
  ports[0].onMessage.fire({ type: "error" });
  records[0].el.childNodes[0].nodeValue = "Edited";
  records[0].wrap.onclick({ isTrusted: true, stopPropagation() {} });
  assert.equal(sent.length, 1);
  assert.equal(records[2].status, "error");
});

test("retry excludes hidden single-mode copies and other directions", () => {
  for (const active of [false, true]) {
    const { records, ports, sent, state } = page();
    ports[0].onMessage.fire({ type: "error" });
    state.active = active;
    records[0].singlePinned = true;
    if (active) records[2].direction = "zh2en";
    records[0].wrap.onclick({ isTrusted: true, stopPropagation() {} });
    assert.equal(sent[1].items.length, 1);
    assert.deepEqual(records.map(r => r.status), ["loading", "error", "error"]);
  }
});

test("changing workbench port retires old page work until an explicit restart", () => {
  const { state, ports, ctx, sent } = page();
  ports[0].onMessage.fire({ type: "item", item: { id: "0", translation: "prior" } });
  ctx.chrome.runtime.onMessage.fire({ type: "TC_SETTINGS_UPDATED", settings: { port: 19188 } },
    null, () => {});
  ports[0].onMessage.fire({ type: "item", item: { id: "1", translation: "late" } });
  assert.equal(state.active, false);
  assert.equal(state.activePorts.size, 0);
  assert.equal(state.pageMemCache.size, 0);
  assert.equal(sent.length, 1);
});

test("queued work cannot silently follow a different configured port", async () => {
  const { port, messages, calls } = broker();
  await port.onMessage.fire({ ...request, requestedPort: 19188 });
  assert.equal(calls.length, 0);
  assert.match(messages[0].error, /端口/);
});


test("first settings save using the same default port leaves the batch active", async () => {
  const { port, messages, calls } = broker({
    onProbe: change => change(18765, null),
    chunks: ['{"type":"done"}\n'],
  });
  await port.onMessage.fire(request);
  assert.equal(calls.length, 1);
  assert.deepEqual(messages.map(m => m.type), ["done"]);
});
