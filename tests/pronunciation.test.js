const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const source = fs.readFileSync(require.resolve("../translatecraft/static/pronunciation.js"), "utf8");
const flush = () => new Promise(setImmediate);

function fixture() {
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
      if (url === "/api/phonetics") return { ok: true, json: async () => ({ tokens: [{ text: english }] }) };
      return new Promise((resolve, reject) => { finishLookup = resolve; rejectLookup = reject; });
    },
  };
  const setup = vm.runInNewContext(source + "\nsetupPronunciation", context);
  const api = setup({}, () => english);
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
