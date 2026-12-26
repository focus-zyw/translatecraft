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

test("a new English refinement invalidates the old breakdown without erasing the conversation", async () => {
  const controller = new AbortController();
  const tutor = { contextKey: "例", history: [{ q: "question" }] };
  const tutorEls = { context: {}, analysisCard: {}, analysis: {}, latency: {}, error: {},
    sheet: { scrollIntoView() {} } };
  let finish, translation = "old";
  const saveAnalysis = {};
  const context = { tutor, tutorEls, saveAnalysis, pronunciation: { sync() {} }, grammar: {},
    state: { effectiveDirection: "zh2en" }, setTutorBusy() {}, renderSkeleton() {},
    startTutorRequest: () => tutor.controller = controller,
    streamTutor: () => new Promise(resolve => { finish = resolve; }),
    currentTutorContext: () => ({ source: "例", translation }) };
  vm.runInNewContext(source.slice(source.indexOf("  function syncTutorContext()"),
    source.indexOf("  function setTutorBusy(")) + source.slice(source.indexOf("  async function runTutorAnalyze"),
    source.indexOf("  function appendTutorMessage")), context);
  const pending = context.runTutorAnalyze();
  translation = "new";
  context.syncTutorContext();
  finish({ markdown: "old explanation", target_text: "old" });
  await pending;
  assert.ok(controller.signal.aborted);
  assert.equal(tutor.controller, null);
  assert.equal(tutorEls.analysisCard.hidden, true);
  assert.equal(tutorEls.analysis.textContent, "");
  assert.equal(saveAnalysis.hidden, true);
  assert.equal(tutor.history.length, 1);
});

test("glossary save retains rejected drafts and edits typed during a save", async () => {
  let submit, ok = false;
  const messages = [];
  const els = {
    glossaryForm: { addEventListener(_, handler) { submit = handler; } },
    dntForm: { addEventListener() {} },
    glsSrc: { value: "a", focus() {} }, glsTgt: { value: "b" },
  };
  const state = { glossary: { terms: {} } };
  vm.runInNewContext(source.slice(source.indexOf("  async function saveGlossary"), source.indexOf("  const review = document")) +
    source.slice(source.indexOf("  els.glossaryForm.addEventListener"), source.indexOf("  function resetClearConfirm")), {
    els, state, renderGlossary() {}, showToast(message) { messages.push(message); },
    fetch: async () => ({ ok, json: async () => ok ? { terms: { a: "b" } } : { error: "invalid" } }),
  });
  const event = { preventDefault() {} };
  await submit(event);
  assert.equal(messages[0], "invalid");
  assert.equal(els.glsSrc.value, "a");
  assert.equal(els.glsTgt.value, "b");
  ok = true;
  const pending = submit(event);
  els.glsTgt.value = "new draft";
  await pending;
  assert.equal(state.glossary.terms.a, "b");
  assert.equal(els.glsTgt.value, "new draft");
});

test("a glossary conflict refreshes terms and waits for an explicit retry", async () => {
  const requests = [];
  const current = { terms: { existing: "translation" }, do_not_translate: ["keep"], fingerprint: "latest" };
  const state = { glossary: { terms: {}, fingerprint: "old" } };
  let submit;
  const els = {
    glossaryForm: { addEventListener(_, handler) { submit = handler; } },
    dntForm: { addEventListener() {} },
    glsSrc: { value: "draft", focus() {} }, glsTgt: { value: "value" },
  };
  vm.runInNewContext(source.slice(source.indexOf("  async function saveGlossary"), source.indexOf("  const review = document")) +
    source.slice(source.indexOf("  els.glossaryForm.addEventListener"), source.indexOf("  function resetClearConfirm")), {
    els, state, renderGlossary() {}, showToast() {},
    fetch: async (_, options) => {
      const body = JSON.parse(options.body);
      requests.push(body);
      return requests.length === 1
        ? { ok: false, status: 409, json: async () => ({ current, error: "conflict" }) }
        : { ok: true, json: async () => ({ ...body, fingerprint: "saved" }) };
    },
  });
  const event = { preventDefault() {} };
  await Promise.all([submit(event), submit(event)]);
  assert.equal(requests.length, 1);
  assert.equal(requests[0].fingerprint, "old");
  assert.equal(state.glossary, current);
  assert.equal(els.glsSrc.value, "draft");
  assert.equal(els.glsTgt.value, "value");
  await submit(event);
  assert.deepEqual(requests[1], { ...current, terms: { ...current.terms, draft: "value" } });
  assert.equal(els.glsSrc.value, "");
});
