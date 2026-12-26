const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const source = fs.readFileSync(require.resolve("../extension/content.js"), "utf8");
const tick = () => new Promise(resolve => setImmediate(resolve));

async function fixture() {
  const elements = [], writes = [], plays = [];
  function createElement() {
    const el = {
      isConnected: true, attachShadow: createElement, append() {}, add() {},
      setAttribute() {}, addEventListener() {},
    };
    elements.push(el);
    return el;
  }
  const rec = { text: "Hello", el: { closest() {} }, wrap: { attachShadow() {}, appendChild() {} } };
  const data = { session: "old", prefs: { order: "both", rounds: 1 },
    progress: { order: "both", rounds: 1, done: 1 } };
  const context = {
    rec, state: { elementsById: new Map() }, window: { addEventListener() {}, setInterval() {} },
    document: { createElement, addEventListener() {} }, Option: class {},
    reader: {
      stop() {},
      play(sides, rate, report, rounds, gap, start, checkpoint) {
        plays.push({ start, checkpoint });
        checkpoint(start);
      },
    },
    async safeSendMessage({ type, body }) {
      if (type === "TC_PRACTICE_KEY") return "a".repeat(64);
      if (type !== "TC_PRACTICE") return null;
      if (!body.progress) return data;
      writes.push(body);
      if (body.progress.done === 0) return { prefs: {}, session: "new" };
      return { conflict: true };
    },
  };
  vm.runInNewContext(source.slice(source.indexOf("  const rates = ["), source.indexOf("  function safeSendMessage")) +
    '\naddReader(rec, "你好");', context);
  const click = label => elements.find(el => el.textContent === label).onclick({
    isTrusted: true, preventDefault() {}, stopPropagation() {},
  });
  click("跟读");
  await tick();
  return { data, click, plays, writes };
}

test("extension rechecks saved progress before resuming", async () => {
  const { data, click, plays, writes } = await fixture();
  data.progress.done = 2;
  click("继续训练");
  await tick();
  assert.equal(plays.length, 0);
  assert.equal(writes.length, 0);
});

test("extension resumes without rewriting the offset and keeps the original session", async () => {
  const { click, plays, writes } = await fixture();
  click("继续训练");
  await tick();
  assert.equal(plays[0].start, 1);
  assert.equal(writes.length, 0);
  plays[0].checkpoint(2);
  await tick();
  assert.equal(writes[0].session, "old");
});

test("extension serializes checkpoints and stops saving a superseded session", async () => {
  const { click, plays, writes } = await fixture();
  click("开始训练");
  plays[0].checkpoint(1);
  plays[0].checkpoint(2);
  await tick();
  assert.deepEqual(writes.map(w => w.progress.done), [0, 1]);
  assert.equal(writes[0].stage, true);
  assert.equal(writes[1].session, "new");
});

test("stop cancels an extension resume awaiting the local service", async () => {
  const { click, plays, writes } = await fixture();
  click("继续训练");
  click("停止");
  await tick();
  assert.equal(plays.length, 0);
  assert.equal(writes.length, 0);
});
