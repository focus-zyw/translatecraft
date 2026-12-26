const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const source = fs.readFileSync(require.resolve("../translatecraft/static/pronunciation.js"), "utf8");
const flush = () => new Promise(setImmediate);

function fixture() {
  const elements = {}, handlers = {};
  const element = () => ({
    hidden: true, dataset: {}, children: [], classList: { add() {} },
    setAttribute() {}, addEventListener() {}, scrollIntoView() {}, contains: () => false,
    append(...items) { this.children.push(...items); },
    replaceChildren(...items) { this.children = items; },
    querySelector() { return null; },
  });
  const get = id => elements[id] ||= element();
  let english = "first", rejectLookup;
  const context = {
    document: { getElementById: get, createElement: element, documentElement: element(),
      addEventListener(name, fn) { handlers[name] = fn; } },
    window: element(), clearTimeout, setTimeout,
    createIpaDictionary: () => ({ resolve: () => ({ source: "fixture" }) }),
    async fetch(url) {
      if (url === "/api/phonetics") return { ok: true, json: async () => ({ tokens: [{ text: english }] }) };
      return new Promise((resolve, reject) => { rejectLookup = reject; });
    },
  };
  const setup = vm.runInNewContext(source + "\nsetupPronunciation", context);
  const api = setup({}, () => english);
  return { get, handlers, api, change(text) { english = text; api.sync(); },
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
