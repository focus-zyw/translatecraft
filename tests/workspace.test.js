const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const source = fs.readFileSync(require.resolve("../translatecraft/static/app.js"), "utf8");

function workspace(value = "", accept = false) {
  let receive;
  const sourceInput = { value }, state = {}, actions = [];
  const window = {
    chrome: { webview: { addEventListener(name, handler) { receive = handler; } } },
    confirm() { actions.push("confirm"); return accept; },
  };
  vm.runInNewContext(source.slice(source.indexOf("  window.chrome?.webview?.addEventListener"),
    source.indexOf("  setInterval(refreshStatus")), {
    window, state, els: { sourceInput }, updateCounter() { actions.push("update"); },
    discardActiveTranslation() { actions.push("discard"); },
    setGear() { actions.push("gear"); }, renderResult(answer) { state.lastResult = answer; actions.push("answer"); },
  });
  return { send: data => receive({ data }), sourceInput, state, actions };
}

const handoff = { source: "sample", answer: { source_text: "sample", gear: 1, translation: "例" } };

test("declining a delayed handoff leaves edits and translation alone", () => {
  const app = workspace("draft");
  app.send(handoff);
  assert.equal(app.sourceInput.value, "draft");
  assert.deepEqual(app.actions, ["confirm"]);
});

test("confirmed same-source replacement cancels outstanding work before rendering", () => {
  const app = workspace("sample", true);
  app.state.abortController = {};
  app.send(handoff);
  assert.deepEqual(app.actions, ["confirm", "discard", "update", "gear", "answer"]);
});

test("initial handoff accepts matching answers only", () => {
  const app = workspace();
  app.send({ ...handoff, source: "changed" });
  assert.equal(app.sourceInput.value, "changed");
  assert.ok(!app.actions.includes("answer"));
  assert.ok(!app.actions.includes("confirm"));
});

test("initial handoff handles Windows line endings without prompting", () => {
  const app = workspace();
  app.send({ source: "one\r\ntwo ", answer: { ...handoff.answer, source_text: "one\ntwo" } });
  assert.deepEqual(app.actions, ["discard", "update", "gear", "answer"]);
});

test("copy and export use the edited first version supplied by an older desktop", () => {
  const app = workspace();
  app.send({ source: "sample", answer: { source_text: "sample", gear: 2,
    translation: "old", variants: [{ text: "edited" }, { text: "other" }] } });
  assert.equal(app.state.lastResult.translation, "edited");
  assert.equal(app.state.lastResult.variants[1].text, "other");
});
