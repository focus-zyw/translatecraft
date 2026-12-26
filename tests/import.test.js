const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const source = fs.readFileSync(require.resolve("../translatecraft/static/app.js"), "utf8");
function fixture() {
  const readers = [], messages = [], sourceInput = { value: "original" };
  const context = {
    FileReader: class { readAsText(file) { this.result = file.name; readers.push(this); } },
    els: { sourceInput }, state: {}, showToast: text => messages.push(text), updateCounter() {},
  };
  const start = source.indexOf("  function loadMarkdownFile(");
  vm.runInNewContext(source.slice(start, source.indexOf("  function exportMarkdown", start)), context);
  return { readers, messages, sourceInput, load: name => context.loadMarkdownFile({ name, size: 10 }) };
}

test("delayed import preserves intervening source edits", () => {
  const app = fixture();
  app.load("old.md");
  app.sourceInput.value = "newer draft";
  app.readers[0].onload();
  assert.equal(app.sourceInput.value, "newer draft");
  assert.match(app.messages.at(-1), /未导入/);
});

test("newer file selection wins even when the older read finishes first", () => {
  const app = fixture();
  app.load("first.md");
  app.load("second.md");
  app.readers[0].onload();
  assert.equal(app.sourceInput.value, "original");
  app.readers[1].onload();
  assert.equal(app.sourceInput.value, "second.md");
});

test("read failure leaves source intact and reports the failure", () => {
  const app = fixture();
  app.load("error.md");
  app.readers[0].onerror();
  assert.equal(app.sourceInput.value, "original");
  assert.match(app.messages.at(-1), /读取失败/);
});
