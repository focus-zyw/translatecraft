const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const source = fs.readFileSync(require.resolve("../translatecraft/static/materials.js"), "utf8");

test("completed review wakes at midnight, including focus after sleep", async () => {
  const elements = {}, events = {};
  const element = () => ({ hidden: true, dataset: {}, classList: { toggle() {} },
    append() {}, setAttribute() {}, querySelectorAll: () => [], showModal() { this.open = true; } });
  const get = id => elements[id] ||= element();
  let timer, calls = 0, now = new Date(2026, 0, 1, 23, 59, 58).getTime();
  const midnight = now + 2000;
  const context = {
    document: { getElementById: get, createElement: element },
    window: { addEventListener(name, fn) { events[name] = fn; } },
    Date: class extends Date { static now() { return now; } },
    Blob, location: {}, examNames: {},
    clearTimeout() { timer = null; },
    setTimeout(fn, delay) { timer = { fn, delay }; return timer; },
    async fetch() {
      calls++;
      return { ok: true, json: async () => ({ reviewed: now < midnight ? 1 : 0,
        now: now / 1000, upcoming: calls > 2 ? null : midnight / 1000 + 86400, due: 0, new: 0, limit: 10 }) };
    },
  };
  vm.runInNewContext(source + "\ncreateMaterialLibrary()", context);
  get("learn-daily").onclick();
  await new Promise(setImmediate);
  assert.equal(timer.delay, 2000);
  events.focus();
  assert.equal(calls, 1);
  now = midnight + 60000;
  events.focus();
  events.focus();
  await new Promise(setImmediate);
  assert.equal(calls, 2);
  assert.match(get("daily-count").textContent, /今日已练 0 条/);
  assert.equal(timer.delay, 86400000 - 60000);
  now = midnight + 86400000;
  timer.fn();
  await new Promise(setImmediate);
  assert.equal(calls, 3);
  get("final-dialog").onclose();
  assert.equal(timer, null);
});
