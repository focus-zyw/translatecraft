const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const source = fs.readFileSync(require.resolve("../translatecraft/static/ipa-dictionary.js"), "utf8");

function editor(storage) {
  const fields = {};
  const get = id => fields[id] ||= { value: "", focus() {}, showModal() {}, append() {}, replaceChildren() {} };
  const context = {
    document: { getElementById: get, createElement: () => ({ append() {} }) },
    localStorage: { getItem: () => storage.data, setItem(key, data) { storage.data = data; } },
    window: { addEventListener(name, fn) { this.refresh = () => fn({ key: null }); } },
  };
  const api = vm.runInNewContext(source + "\ncreateIpaDictionary(() => {})", context);
  return { get, api, refresh: context.window.refresh, save(word, ipa) {
    get("ipa-entry").value = word;
    get("ipa-us").value = ipa;
    get("ipa-edit").onsubmit({ preventDefault() {} });
  } };
}

test("a delayed storage event cannot cause a different entry to disappear", () => {
  const storage = {};
  const first = editor(storage), second = editor(storage);
  first.save("one", "wʌn");
  second.save("two", "tuː");
  assert.deepEqual(JSON.parse(storage.data).map(item => item.word), ["one", "two"]);
});

test("same-word conflict retains the newer reading and the local draft", () => {
  const storage = {};
  const first = editor(storage), second = editor(storage);
  first.save("read", "riːd");
  second.refresh();
  second.api.open("read");
  first.api.open("read");
  first.save("read", "red");
  second.refresh();
  second.save("read", "rid");
  assert.equal(JSON.parse(storage.data)[0].us, "red");
  assert.equal(second.get("ipa-us").value, "rid");
  assert.match(second.get("ipa-save-status").textContent, /变化/);
});

test("unreadable dictionary is never replaced with a partial list", () => {
  const storage = { data: "damaged" };
  const app = editor(storage);
  app.save("two", "tuː");
  assert.equal(storage.data, "damaged");
  assert.equal(app.get("ipa-us").value, "tuː");
});
