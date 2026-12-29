const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const source = fs.readFileSync(require.resolve("../translatecraft/static/materials.js"), "utf8");

function fixture(fetchOverride, wordDetails) {
  const elements = {}, events = {};
  const element = () => ({ hidden: true, dataset: {}, classList: { toggle() {} },
    replaceChildren() {}, add() {}, focus() {}, append() {}, setAttribute() {}, querySelectorAll: () => [], showModal() { this.open = true; } });
  const get = id => elements[id] ||= element();
  let timer, calls = 0, now = new Date(2026, 0, 1, 23, 59, 58).getTime();
  const midnight = now + 2000;
  const context = {
    document: { getElementById: get, createElement: element },
    window: { addEventListener(name, fn) { events[name] = fn; } },
    Date: class extends Date { static now() { return now; } },
    Option: class {}, appendVocabulary() {}, wordDetails, AbortController, queueMicrotask, Blob, location: {}, examNames: {},
    clearTimeout(id) { if (id === timer) timer = null; },
    setTimeout(fn, delay) { timer = { fn, delay }; return timer; },
    async fetch(url, options) {
      calls++;
      if (fetchOverride && calls > 1) return fetchOverride(calls, now, options);
      return { ok: true, json: async () => ({ reviewed: now < midnight ? 1 : 0,
        now: now / 1000, upcoming: calls > 2 ? null : midnight / 1000 + 86400, due: 0, new: 0, limit: 10 }) };
    },
  };
  const library = vm.runInNewContext(source + "\ncreateMaterialLibrary(null, wordDetails, null, async () => {})", context);
  get("learn-daily").onclick();
  return { library, get, events, midnight, get calls() { return calls; }, get timer() { return timer; },
    advance(time) { now = time; } };
}

const flush = () => new Promise(setImmediate);

test("completed review wakes at midnight, including focus after sleep", async () => {
  const app = fixture();
  const { get, events, midnight } = app;
  await flush();
  assert.equal(app.timer.delay, 2000);
  events.focus();
  assert.equal(app.calls, 1);
  app.advance(midnight + 60000);
  events.focus();
  events.focus();
  await new Promise(setImmediate);
  assert.equal(app.calls, 2);
  assert.match(get("daily-count").textContent, /今日已练 0 条/);
  assert.equal(app.timer.delay, 86400000 - 60000);
  app.advance(midnight + 86400000);
  app.timer.fn();
  await new Promise(setImmediate);
  assert.equal(app.calls, 3);
  get("final-dialog").onclose();
  assert.equal(app.timer, null);
});

test("automatic refresh survives a connection failure and ignores a late response after close", async () => {
  let resolve;
  const app = fixture(call => {
    if (call === 2) throw new Error("offline");
    return new Promise(done => { resolve = done; });
  });
  await flush();
  app.advance(app.midnight);
  app.timer.fn();
  await flush();
  assert.equal(app.get("daily-empty").hidden, false);
  assert.equal(app.timer.delay, 5000);
  app.advance(app.midnight + 5000);
  app.timer.fn();
  app.events.focus();
  assert.equal(app.calls, 3);
  app.get("final-dialog").onclose();
  resolve({ ok: true, json: async () => ({ reviewed: 42 }) });
  await flush();
  assert.equal(app.timer, null);
  assert.doesNotMatch(app.get("daily-count").textContent, /42/);
});

test("failed automatic reads stop after three retries", async () => {
  const app = fixture(() => ({ ok: false, json: async () => ({ error: "offline" }) }));
  await flush();
  let time = app.midnight;
  for (const delay of [0, 5000, 15000, 60000]) {
    app.advance(time += delay);
    app.timer.fn();
    await flush();
  }
  assert.equal(app.calls, 5);
  assert.equal(app.timer, null);
});

test("recovery displays the due card once and stops waking while it is active", async () => {
  const app = fixture(call => {
    if (call === 2) throw new Error("offline");
    return { ok: true, json: async () => ({ reviewed: 0, due: 1, new: 0,
      generation: "a".repeat(32), card: { kind: "word", source_text: "retry", attempts: 1 } }) };
  });
  await flush();
  app.advance(app.midnight);
  app.timer.fn();
  await flush();
  app.advance(app.midnight + 5000);
  app.timer.fn();
  await flush();
  assert.equal(app.get("daily-source").textContent, "retry");
  assert.equal(app.timer, null);
  app.events.focus();
  assert.equal(app.calls, 3);
});

test("hung review reads abort on timeout and on dialog close", async () => {
  let signal;
  const app = fixture((call, now, options) => new Promise((resolve, reject) => {
    signal = options.signal;
    signal.addEventListener("abort", () => reject(signal.reason));
  }));
  await flush();
  app.advance(app.midnight);
  app.timer.fn();
  await flush();
  assert.equal(app.timer.delay, 15000);
  app.timer.fn();
  await flush();
  assert.ok(signal.aborted);
  assert.equal(app.timer.delay, 5000);
  app.advance(app.midnight + 20000);
  app.timer.fn();
  app.get("final-dialog").onclose();
  await flush();
  assert.ok(signal.aborted);
  assert.equal(app.timer, null);
});

test("lost save response can be checked without resending or replacing a newer draft", async () => {
  const actions = [];
  let material = null;
  const app = fixture((call, now, options) => {
    const body = JSON.parse(options.body);
    actions.push(body.action);
    assert.equal(options.redirect, "error");
    assert.equal(options.credentials, "omit");
    if (body.action === "save") {
      material = { id: 7, source_text: "example", current_version: 1,
        versions: [{ version: 1, content: body.content, context: "", us: "", uk: "", notes: "" }] };
      throw new Error("response lost");
    }
    return { ok: true, json: async () => ({ material }) };
  });
  await flush();
  app.library.collect("sentence", "example");
  await flush();
  const field = app.get("final-text"), check = app.get("final-verify");
  field.value = "saved";
  app.get("final-save").onclick();
  await flush();
  assert.equal(check.hidden, false);
  check.onclick();
  field.value = "newer";
  await flush();
  assert.equal(field.value, "newer");
  field.value = "saved";
  check.onclick();
  await flush();
  assert.match(app.get("final-title").textContent, /V1/);
  assert.equal(check.hidden, true);
  assert.deepEqual(actions, ["get", "save", "get", "get"]);
});

test("late dictionary lookup respects an explicitly cleared meaning", async () => {
  let finish;
  const app = fixture(() => ({ ok: true, json: async () => ({ material: null }) }),
    () => new Promise(resolve => { finish = resolve; }));
  await flush();
  app.library.collect("word", "example", { content: "original" });
  await flush();
  const meaning = app.get("final-text");
  assert.equal(meaning.value, "original");
  meaning.value = "";
  meaning.oninput();
  finish({ content: "dictionary", us: "US", uk: "UK" });
  await flush();
  assert.equal(meaning.value, "");
  assert.equal(app.get("final-us").value, "US");
  assert.equal(app.get("final-uk").value, "UK");
});

test("a stalled grade unlocks refresh without replaying the mutation", async () => {
  const actions = [];
  const app = fixture((call, now, options) => {
    const { action } = JSON.parse(options.body);
    actions.push(action);
    if (action === "rate") return new Promise((resolve, reject) => {
      options.signal.addEventListener("abort", () => reject(options.signal.reason));
    });
    return { ok: true, json: async () => ({
      now: now / 1000, reviewed: 0, due: 0, new: 1, limit: 10,
      generation: "a".repeat(32), card: { id: 1, current_version: 1, kind: "sentence", source_text: "Example",
        attempts: 0, content: "例句", intervals: { good: 2 } },
    }) };
  });
  const { get } = app;
  await flush();
  get("daily-refresh").onclick();
  await flush();
  let rate;
  get("daily-ratings").replaceChildren = button => { rate = button; };
  get("daily-reveal").onclick();
  rate.onclick();
  assert.equal(get("daily-panel").inert, true);
  assert.equal(app.timer.delay, 15000);
  app.timer.fn();
  await flush();
  assert.equal(get("daily-panel").inert, false);
  assert.equal(get("daily-ratings").hidden, true);
  assert.match(get("final-status").textContent, /评分结果未确认/);
  assert.equal(app.timer, null);
  get("daily-refresh").onclick();
  await flush();
  assert.deepEqual(actions, ["daily", "rate", "daily"]);
  assert.equal(get("daily-reveal").hidden, false);
});

test("oversized UTF-8 save stays editable without a write or uncertain acknowledgement", async () => {
  const app = fixture(() => ({ ok: true, json: async () => ({ material: null }) }));
  await flush();
  app.library.collect("sentence", "example");
  await flush();
  const field = app.get("final-text");
  const draft = "稿".repeat(666667);
  field.value = draft;
  const reads = app.calls;
  app.get("final-save").onclick();
  await flush();
  assert.equal(app.calls, reads);
  assert.equal(field.value, draft);
  assert.equal(app.get("final-editor").inert, false);
  assert.equal(app.get("final-verify").hidden, true);
  assert.match(app.get("final-status").textContent, /2000000.*分段/);
});

test("a grade reply from a different instance cannot acknowledge or replace the card", async () => {
  const actions = [];
  let sent;
  const app = fixture((call, now, options) => {
    const { action, generation } = JSON.parse(options.body);
    actions.push(action);
    if (action === "rate") {
      sent = { generation, redirect: options.redirect };
      return { ok: true, json: async () => ({ generation: "b".repeat(32), scheduled: now / 1000 + 600,
        reviewed: 1, card: { kind: "word", source_text: "unrelated" } }) };
    }
    return { ok: true, json: async () => ({ generation: "a".repeat(32), reviewed: 0, due: 0, new: 1, limit: 10,
      card: { id: 1, current_version: 1, kind: "word", source_text: "original",
        attempts: 0, content: "原文", intervals: { good: 2 } } }) };
  });
  const { get } = app;
  await flush();
  get("daily-refresh").onclick();
  await flush();
  let rate;
  get("daily-ratings").replaceChildren = button => { rate = button; };
  get("daily-reveal").onclick();
  rate.onclick();
  await flush();
  assert.match(get("final-status").textContent, /评分结果未确认/);
  assert.deepEqual(sent, { generation: "a".repeat(32), redirect: "error" });
  assert.equal(get("daily-source").textContent, "original");
  assert.equal(get("daily-ratings").hidden, true);
  assert.deepEqual(actions, ["daily", "rate"]);
});
