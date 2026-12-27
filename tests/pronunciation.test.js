const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const source = fs.readFileSync(require.resolve("../translatecraft/static/pronunciation.js"), "utf8");
const flush = () => new Promise(setImmediate);

function fixture(phonetics) {
  const elements = {}, handlers = {};
  const element = () => ({
    hidden: true, insertBefore() {}, style: {}, dataset: {}, children: [], classList: { add() {} },
    setAttribute() {}, addEventListener() {}, scrollIntoView() {}, contains: () => false,
    append(...items) { this.children.push(...items); },
    replaceChildren(...items) { this.children = items; },
    querySelector() { return null; },
  });
  const get = id => elements[id] ||= element();
  let english = "first", rejectLookup, finishLookup, timer;
  const region = { textContent: english, isConnected: true, contains: () => true,
    closest: selector => selector.startsWith("#source") ? region : null };
  const node = { nodeType: 3, data: english, parentElement: region };
  const context = {
    document: { getElementById: get, createElement: element, documentElement: element(),
      caretPositionFromPoint: () => ({ offsetNode: node, offset: 1 }),
      createRange: () => ({ setStart() {}, setEnd() {}, selectNodeContents() {}, toString: () => "",
        getClientRects: () => [{ top: 0, bottom: 20, left: 0, right: 20 }] }),
      addEventListener(name, fn) { handlers[name] = fn; } },
    window: element(), Node: { TEXT_NODE: 3 }, innerWidth: 800, innerHeight: 600,
    clearTimeout() {}, setTimeout(fn) { timer = fn; },
    createIpaDictionary: () => ({ has: () => false, resolve: () => ({ source: "fixture" }) }),
    async fetch(url) {
      if (url === "/api/phonetics" && phonetics) return phonetics(english);
      if (url === "/api/phonetics") return { ok: true, json: async () => ({ tokens: [{ text: english }] }) };
      return new Promise((resolve, reject) => { finishLookup = resolve; rejectLookup = reject; });
    },
  };
  const setup = vm.runInNewContext(source + "\nsetupPronunciation", context);
  const api = setup({}, () => english, null, context.fetch);
  return { get, handlers, api, change(text) { english = text; api.sync(); },
    async replaceHoveredText() {
      get("ipa-hover").checked = true;
      handlers.pointermove({ target: region, clientX: 5, clientY: 5 });
      const pending = timer();
      region.textContent = "replacement";
      finishLookup({ ok: true, json: async () => ({ word: "first", readings: [] }) });
      await pending;
    },
    fail() { rejectLookup(new Error("old lookup failed")); } };
}

test("a pending sentence lookup cannot surface errors for a replaced refinement", async () => {
  const app = fixture();
  await app.get("ipa-sentence-btn").onclick();
  app.get("ipa-sentence").children[1].children[0].onclick();
  app.change("second");
  app.fail();
  await flush();
  assert.equal(app.get("ipa-result").hidden, true);
  assert.notEqual(app.get("ipa-result").textContent, "old lookup failed");
});

test("independent word queries still report errors after a source change", async () => {
  const app = fixture();
  app.get("ipa-word").value = "standalone";
  app.get("ipa-form").onsubmit({ preventDefault() {} });
  app.change("second");
  app.fail();
  await flush();
  assert.equal(app.get("ipa-result").textContent, "old lookup failed");
});

test("hover does not reopen on a connected region whose text was replaced", async () => {
  const app = fixture();
  await app.replaceHoveredText();
  assert.equal(app.get("ipa-card").hidden, true);
});

test("evicted phonetics requests cannot replace a reopened sentence or evict its fresh cache", async () => {
  for (const fail of [true, false]) {
    let finish, calls = 0;
    const response = text => ({ ok: true, json: async () => ({ tokens: [{ text }] }) });
    const app = fixture(text => {
      if (text === "first" && ++calls === 1) {
        return new Promise((resolve, reject) => {
          finish = () => fail ? reject(new Error("stale")) : resolve(response("obsolete"));
        });
      }
      return response(text);
    });
    const toggle = app.get("ipa-sentence-btn");
    const sentence = app.get("ipa-sentence");
    const pending = toggle.onclick();
    // Other contexts (including hover lookups) can evict the initial in-flight request.
    for (let i = 0; i < 30; i++) {
      app.change("context " + i);
      await toggle.onclick();
    }
    app.change("first");
    await toggle.onclick();
    const current = sentence.children[1];
    finish();
    await pending;
    assert.notEqual(sentence.textContent, "stale");
    assert.equal(sentence.children[1], current);
    await toggle.onclick();
    await toggle.onclick();
    assert.equal(calls, 2);
  }
});
