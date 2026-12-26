const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const background = fs.readFileSync(require.resolve("../extension/background.js"), "utf8");
const event = () => ({ addListener(fn) { this.fire = fn; } });
const request = { items: [{ id: "one", text: "Synthetic example" }] };

function broker({ settings = async () => ({}), chunks = [] } = {}) {
  const messages = [], calls = [];
  const port = { name: "tc-batch-stream", onMessage: event(), onDisconnect: event(),
    postMessage(message) { messages.push(message); } };
  const chrome = {
    contextMenus: { onClicked: event() },
    storage: { local: { get: settings }, onChanged: event() },
    runtime: { onInstalled: event(), onStartup: event(), onMessage: event(), onConnect: event() },
    commands: { onCommand: event() },
  };
  vm.runInNewContext(background, { chrome, AbortController, TextDecoder,
    async fetch(url, opts) {
      calls.push({ url, opts });
      return { ok: true, body: { getReader: () => ({
        read: async () => chunks.length ? { value: Buffer.from(chunks.shift()) } : { done: true },
      }) } };
    },
  });
  chrome.runtime.onConnect.fire(port);
  return { port, messages, calls };
}

test("disconnect while loading settings never posts translation text", async () => {
  let resolve;
  const { port, messages, calls } = broker({ settings: () => new Promise(r => { resolve = r; }) });
  const started = port.onMessage.fire(request);
  port.onDisconnect.fire();
  resolve({});
  await started;
  assert.equal(calls.length, 0);
  assert.equal(messages.length, 0);
});

test("premature EOF preserves streamed items and reports interruption without retry", async () => {
  const { port, messages, calls } = broker({ chunks: [
    '{"type":"item","item":{"id":"one","translation":"示例"}}\n{"type":"part',
    'ial","partial":{"id":"two","text":"未完"}}\n{"type":"do',
  ] });
  await port.onMessage.fire(request);
  assert.deepEqual(messages.map(e => e.type), ["item", "partial", "error"]);
  assert.equal(calls.length, 1);
});

test("one terminal event and one request per extension port", async () => {
  const { port, messages, calls } = broker({ chunks: ['{"type":"done","total":1}\n{"type":"error"}\n'] });
  await Promise.all([port.onMessage.fire(request), port.onMessage.fire(request)]);
  assert.deepEqual(messages.map(e => e.type), ["done"]);
  assert.equal(calls.length, 1);
});

test("a final event without a newline is delivered once", async () => {
  const { port, messages } = broker({ chunks: ['{"type":"do', 'ne","total":1}'] });
  await port.onMessage.fire(request);
  assert.deepEqual(messages.map(e => e.type), ["done"]);
});
