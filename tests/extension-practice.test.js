const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const source = fs.readFileSync(require.resolve("../extension/content.js"), "utf8");
const tick = () => new Promise(resolve => setImmediate(resolve));

async function fixture({ exchange, materialKey, saveRate } = {}) {
  const elements = [], writes = [], plays = [];
  function createElement() {
    const el = {
      isConnected: true, attachShadow: createElement, append() {}, add() {},
      setAttribute(name, value) { this[name] = value; }, addEventListener() {},
    };
    elements.push(el);
    return el;
  }
  const rec = { id: "0", text: "Hello", el: { closest() {} }, wrap: { attachShadow() {}, appendChild() {} } };
  const data = { session: "old", prefs: { order: "both", rounds: 1 },
    progress: { order: "both", rounds: 1, done: 1 } };
  const observers = new Set();
  const context = {
    MutationObserver: class {
      constructor(callback) { this.callback = callback; }
      observe() { observers.add(this); }
      disconnect() { observers.delete(this); }
    },
    rec, state: { elementsById: new Map([[rec.id, rec]]) }, window: {
      addEventListener(event, handler) { this[event] = handler; }, setInterval() {},
      speechSynthesis: { getVoices() {} }, SpeechSynthesisUtterance: class {},
    },
    document: { createElement, addEventListener() {} }, Option: class {},
    reader: {
      stop() {},
      play(sides, rate, report, rounds, gap, start, checkpoint) {
        plays.push({ start, checkpoint, report });
        checkpoint(start);
      },
    },
    async send({ type, body, rate }) {
      if (type === "TC_SPEECH_RATE" && rate && saveRate) return saveRate();
      if (type === "TC_PRACTICE_KEY") return materialKey ? materialKey() : "a".repeat(64);
      if (type !== "TC_PRACTICE") return null;
      if (body.progress) writes.push(body);
      if (exchange) return exchange(body, data);
      if (!body.progress) return data;
      if (body.progress.done === 0) return { prefs: {}, session: "new" };
      return { conflict: true };
    },
  };
  context.localReader = () => context.reader;
  context.chrome = { runtime: { sendMessage: context.send } };
  vm.runInNewContext(source.slice(source.indexOf("  const reader = window.speechSynthesis"), source.indexOf("  const MAX_CONCURRENT_PORTS")) +
    '\naddReader(rec, "你好");', context);
  const click = label => elements.find(el => el.textContent === label).onclick({
    isTrusted: true, preventDefault() {}, stopPropagation() {},
  });
  click("跟读");
  await tick();
  const labeled = label => elements.find(el => el["aria-label"] === label);
  return { labeled, detach() { elements.forEach(el => { el.isConnected = false; }); context.state.elementsById.clear(); }, observers, data, click, plays, writes, pagehide: context.window.pagehide, status: labeled("朗读状态"), note: labeled("训练进度"), rec };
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

for (const committed of [false, true]) {
  test(`extension reconciles a dropped final response (committed=${committed}) without replay`, async () => {
    let disconnect;
    const { click, plays, status, note, writes } = await fixture({
      exchange(body, data) {
        if (!body.progress) return data;
        if (committed) data.progress = body.progress;
        return new Promise((_, reject) => { disconnect = reject; });
      },
    });
    click("继续训练");
    await tick();
    plays[0].checkpoint(2);
    plays[0].report("训练完成 · 共 1 轮", undefined, true);
    await tick();
    assert.doesNotMatch(status.textContent, /训练完成/);
    disconnect(new Error("disconnected"));
    await tick();
    assert.equal(writes.length, 1);
    assert.match(status.textContent, committed ? /训练完成/ : /未确认/);
    assert.match(note.textContent, committed ? /已完成/ : /1\/2/);
  });
}

test("another session's completion cannot acknowledge a lost extension save", async () => {
  const { click, plays, status, writes } = await fixture({
    exchange(body, data) {
      if (!body.progress) return data;
      data.session = "replacement";
      data.progress = body.progress;
      throw new Error("channel closed");
    },
  });
  click("继续训练");
  await tick();
  plays[0].checkpoint(2);
  await plays[0].report("训练完成", undefined, true);
  assert.match(status.textContent, /未确认/);
  assert.equal(writes.length, 1);
});

test("a disconnected key lookup recovers on reopening without sending unkeyed practice requests", async () => {
  let lookups = 0;
  const reads = [];
  const { rec, click, plays, note } = await fixture({
    materialKey() {
      if (++lookups === 1) throw new Error("extension reloaded");
      return "a".repeat(64);
    },
    exchange(body, data) {
      reads.push(body.key);
      return body.key ? data : { prefs: {}, progress: null };
    },
  });
  await rec.refreshPractice();
  assert.equal(lookups, 1);
  assert.deepEqual(reads, []);
  assert.match(note.textContent, /不可用/);
  click("跟读");
  click("跟读");
  await tick();
  assert.equal(lookups, 2);
  click("继续训练");
  await tick();
  assert.equal(plays[0].start, 1);
  assert.ok(reads.every(key => key === "a".repeat(64)));
});

test("pagehide cancels a resume awaiting a background response", async () => {
  let resolveRead, reads = 0;
  const { click, pagehide, plays, writes } = await fixture({
    exchange(body, data) {
      if (++reads === 1) return data;
      return new Promise(resolve => { resolveRead = () => resolve(data); });
    },
  });
  click("继续训练");
  await tick();
  pagehide();
  resolveRead();
  await tick();
  assert.equal(plays.length, 0);
  assert.equal(writes.length, 0);
});

test("pagehide cancels an unsent start still waiting for its material identifier", async () => {
  let resolveKey;
  const { click, pagehide, writes } = await fixture({
    materialKey: () => new Promise(resolve => { resolveKey = resolve; }),
  });
  click("开始训练");
  pagehide();
  resolveKey("a".repeat(64));
  await tick();
  assert.equal(writes.length, 0);
});

test("navigation keeps already completed sides but ignores later playback callbacks", async () => {
  let resolveKey;
  const { click, pagehide, writes, plays } = await fixture({
    materialKey: () => new Promise(resolve => { resolveKey = resolve; }),
  });
  click("开始训练");
  plays[0].checkpoint(1);
  pagehide();
  plays[0].checkpoint(2);
  resolveKey("a".repeat(64));
  await tick();
  assert.deepEqual(writes.map(w => w.progress.done), [0, 1]);
});

for (const action of ["play", "pagehide", "detach", "stop", "none"]) {
  test("delayed rate failure respects reader ownership after " + action, async () => {
    let finish;
    const { click, plays, observers, status, pagehide } = await fixture({
      saveRate: () => new Promise(resolve => { finish = resolve; }),
    });
    click("1×");
    await tick();
    if (action === "play") {
      click("开始训练");
      await plays[0].report("朗读中", "playing");
    } else if (action === "pagehide") pagehide();
    else if (action === "detach") status.isConnected = false;
    else if (action === "stop") click("停止");
    const prior = status.textContent;
    finish(null);
    await tick();
    assert.equal(status.textContent, action === "none" ? "语速仅本页有效" : prior);
    assert.equal(observers.size, action === "play" ? 1 : 0);
  });
}

for (const action of ["detach", "restart", "navigate"]) {
  test(`late practice conflict leaves progress untouched after ${action}`, async () => {
    let release;
    const { click, plays, note, writes, detach, pagehide } = await fixture({
      exchange(body, data) {
        if (!body.progress) return data;
        if (body.stage) return { prefs: {}, session: "next" };
        return new Promise(resolve => { release = () => resolve({ conflict: true }); });
      },
    });
    click("继续训练");
    await tick();
    plays[0].checkpoint(2);
    await tick();
    if (action === "detach") detach();
    if (action === "restart") click("开始训练");
    if (action === "navigate") pagehide();
    const prior = note.textContent;
    release();
    await tick();
    assert.equal(note.textContent, prior);
    assert.equal(writes.filter(body => body.session === "old").length, 1);
  });
}

test("detached completion persists once without a reconciliation read", async () => {
  let release, reads = 0;
  const { click, plays, data, detach, writes, status } = await fixture({
    exchange(body, data) {
      if (!body.progress) { reads++; return data; }
      data.progress = body.progress;
      return new Promise(resolve => { release = () => resolve(data); });
    },
  });
  click("继续训练");
  await tick();
  plays[0].checkpoint(2);
  const finished = plays[0].report("训练完成", undefined, true);
  await tick();
  detach();
  const prior = status.textContent;
  release();
  await finished;
  assert.equal(status.textContent, prior);
  assert.equal(reads, 2);
  assert.equal(writes.length, 1);
  assert.equal(data.progress.done, 2);
});

test("a new session on readback does not undo an acknowledged completion", async () => {
  let acknowledge;
  const { click, plays, status, note, writes, data } = await fixture({
    exchange(body, data) {
      if (!body.progress) return data;
      const saved = { ...data, progress: body.progress };
      return new Promise(resolve => { acknowledge = () => resolve(saved); });
    },
  });
  click("继续训练");
  await tick();
  plays[0].checkpoint(2);
  const finished = plays[0].report("训练完成", undefined, true);
  await tick();
  data.session = "another-window";
  data.progress = { order: "both", rounds: 1, done: 1 };
  acknowledge();
  await finished;
  assert.equal(status.textContent, "训练完成");
  assert.match(note.textContent, /1\/2/);
  assert.equal(writes.length, 1);
  click("继续训练");
  await tick();
  assert.equal(plays[1].start, 1);
  plays[1].checkpoint(2);
  await tick();
  assert.equal(writes[1].session, "another-window");
  acknowledge();
  await tick();
});

test("a delayed preference failure cannot replace a new run's progress", async () => {
  let release;
  const patches = [];
  const { click, labeled, note, writes } = await fixture({
    exchange(body, data) {
      if (body.prefs) {
        patches.push(body.prefs);
        return new Promise(resolve => { release = resolve; });
      }
      return data;
    },
  });
  const gap = labeled("跟读留白");
  gap.value = "4";
  gap.onchange({ isTrusted: true });
  await tick();
  click("开始训练");
  assert.match(note.textContent, /0\/2/);
  release(null);
  await tick();
  assert.match(note.textContent, /0\/2/);
  assert.deepEqual(JSON.parse(JSON.stringify(patches)), [{ gap: 4 }]);
  assert.equal(writes.length, 1);
});

test("independent extension clients merge preferences despite a stale acknowledgement", async () => {
  const prefs = { order: "both", rounds: 1, gap: 0 };
  const changes = [];
  let release;
  function exchange(body) {
    if (body.prefs) {
      changes.push(body.prefs);
      Object.assign(prefs, body.prefs);
      const snapshot = { prefs: { ...prefs } };
      if (changes.length === 1) return new Promise(resolve => { release = () => resolve(snapshot); });
    }
    return { prefs: { ...prefs } };
  }
  const a = await fixture({ exchange });
  const b = await fixture({ exchange });
  const gap = a.labeled("跟读留白");
  gap.value = "4";
  gap.onchange({ isTrusted: true });
  await tick();
  const rounds = b.labeled("轮数");
  rounds.value = "3";
  rounds.onchange({ isTrusted: true });
  await tick();
  release();
  await tick();
  assert.deepEqual(JSON.parse(JSON.stringify(changes)), [{ gap: 4 }, { rounds: 3 }]);
  for (const client of [a, b]) {
    assert.equal(client.labeled("轮数").value, "3");
    assert.equal(client.labeled("跟读留白").value, "4");
  }
});

test("reopening extension practice retains failed choices until confirmed without replay", async () => {
  const prefs = { order: "both", rounds: 1, gap: 2 };
  let saves = 0, release;
  const { click, labeled, note, rec } = await fixture({
    async exchange(body) {
      if (body.prefs) { saves++; return null; }
      const snapshot = { ...prefs };
      if (saves && !release) await new Promise(resolve => { release = resolve; });
      return { prefs: snapshot };
    },
  });
  const gap = labeled("跟读留白");
  gap.value = "0";
  gap.onchange({ isTrusted: true });
  await tick();
  click("跟读");
  prefs.rounds = 3;
  click("跟读");
  await tick();
  release();
  await tick();
  assert.equal(gap.value, "0");
  assert.equal(labeled("轮数").value, "3");
  assert.match(note.textContent, /未保存/);
  prefs.gap = 0;
  await rec.refreshPractice();
  assert.doesNotMatch(note.textContent, /未保存/);
  prefs.gap = 4;
  await rec.refreshPractice();
  assert.equal(gap.value, "4");
  assert.equal(saves, 1);
});
