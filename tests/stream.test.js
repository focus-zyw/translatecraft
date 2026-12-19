const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const source = fs.readFileSync(require.resolve("../translatecraft/static/stream.js"), "utf8");
const readStream = vm.runInThisContext(`(() => { ${source}; return readTranslationStream; })()`);

test("handles ping, split UTF-8 and a final result without newline", async () => {
  const bytes = new TextEncoder().encode(
    '{"type":"ping"}\n{"type":"delta","text":"译"}\n{"type":"result","result":{"answer":"译文"}}'
  );
  const body = new ReadableStream({
    start(controller) {
      for (const byte of bytes) controller.enqueue(Uint8Array.of(byte));
      controller.close();
    },
  });
  const parts = [];
  const result = await readStream(new Response(body), new AbortController().signal, ev => parts.push(ev.text));
  assert.deepEqual(parts, ["译"]);
  assert.equal(result.answer, "译文");
  assert.equal(body.locked, false);
});

test("EOF after a partial answer cannot complete a turn", async () => {
  const response = new Response('{"type":"delta","text":"partial"}\n');
  await assert.rejects(readStream(response, new AbortController().signal, () => {}), /提前结束/);
});

test("propagates server errors", async () => {
  const response = new Response('{"type":"error","error":"worker exited"}\n');
  await assert.rejects(readStream(response, new AbortController().signal, () => {}), /worker exited/);
});

test("aborted request discards buffered output", async () => {
  const controller = new AbortController();
  controller.abort();
  const response = new Response('{"type":"delta","text":"stale"}\n');
  await assert.rejects(readStream(response, controller.signal, assert.fail), { name: "AbortError" });
});
