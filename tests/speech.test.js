const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const source = fs.readFileSync(require.resolve("../translatecraft/static/speech.js"), "utf8");
const chunks = vm.runInThisContext(`(() => { ${source}; return speechChunks; })()`);

test("speech omits fenced source code and link URLs", () => {
  const text = "## 文档\n[说明](https://example.com)\n```js\nprivate()\n```\nUse `save`.";
  assert.deepEqual(chunks(text), ["文档 说明 Use save ."]);
  assert.deepEqual(chunks("~~~\ncode\n~~~"), []);
});

test("long speech chunks stay bounded and preserve surrogate pairs", () => {
  const text = "A".repeat(184) + "🌍" + "中文".repeat(670);
  const parts = chunks(text);
  assert.equal(parts.join(""), text);
  assert.ok(parts.every(p => p.length <= 440 && !/[\uD800-\uDBFF]$/.test(p)));
});

function fixture(sample = "Hello", nextCard, practiceApi) {
  const elements = {};
  const requests = [];
  const controls = [];
  const played = [];
  function el(id) {
    return elements[id] ||= {
      id, value: "1", options: [{}, {}], classList: { toggle() {} }, append() {},
      addEventListener(name, cb) { this[name] = cb; },
    };
  }
  const crypto = practiceApi ? { subtle: { digest: async () => new Uint8Array(32) } } : undefined;
  const context = vm.createContext({
    crypto, TextEncoder, AbortSignal,
    AbortController, Blob, URL, setTimeout, clearTimeout,
    document: { getElementById: el, addEventListener() {} },
    window: { crypto, addEventListener() {}, confirm() { return true; } },
    Audio: class {
      constructor(src) { this.src = src; }
      play() { played.push(this); return Promise.resolve(); }
      pause() {}
      removeAttribute() {}
      load() {}
    },
    fetch(url, opts) {
      if (!opts?.body) return Promise.resolve({ json: () => ({ azure: true }) });
      if (url === "/api/practice" && practiceApi) return practiceApi(JSON.parse(opts.body));
      if (url !== "/api/speech") {
        controls.push({ url, body: JSON.parse(opts.body) });
        return Promise.resolve({ ok: true });
      }
      return new Promise((resolve, reject) => requests.push({
        reject,
        ...JSON.parse(opts.body), signal: opts.signal,
        finish() { resolve({ ok: true, blob: async () => new Blob(["sound"]) }); },
      }));
    },
  });
  const player = vm.runInContext(source + "\ncreateSpeechPlayer", context)(translated => ({
    text: translated ? "译文" : sample, lang: translated ? "zh-CN" : "en-US",
  }), nextCard || (() => null), (url, body, signal) => context.fetch(url, { body, signal }));
  return { player, el, requests, played, controls };
}
const tick = () => new Promise(resolve => setImmediate(resolve));

test("switching tracks discards late audio and speed changes do not synthesize again", async () => {
  const { player, el, requests, played } = fixture();
  player.speak();
  player.speak(true);
  assert.equal(requests[0].signal.aborted, true);
  assert.equal(requests[1].lang, "zh-CN");
  requests[1].finish();
  requests[0].finish();
  await tick();
  assert.equal(played.length, 1);
  el("speech-speed").value = "0.75";
  el("speech-speed").change();
  assert.equal(played[0].playbackRate, 0.75);
  player.speak(true);
  await tick();
  assert.equal(requests.length, 2);
  assert.equal(played.length, 2);
  player.stop();
  assert.equal(el("speech-stop").disabled, true);
});

test("cloud voice never activates by default and uses a separate cache", async () => {
  const { player, el, requests } = fixture();
  player.speak();
  assert.equal(requests[0].provider, "local");
  requests[0].finish();
  await tick();
  el("speech-provider").value = "azure";
  el("speech-provider").change();
  player.speak();
  assert.equal(requests[1].provider, "azure");
  player.stop();
});

test("warmup sends no text, cloud prefetch stays one chunk ahead and stops", async () => {
  const { player, el, requests, controls } = fixture("A short sentence. ".repeat(90));
  el("speech-provider").value = "azure";
  el("speech-provider").change();
  assert.deepEqual(controls, [{ url: "/api/speech/warm", body: {} }]);
  assert.equal(requests.length, 0);
  player.speak();
  assert.equal(requests.length, 1);
  requests[0].finish();
  await tick();
  assert.equal(requests.length, 2);
  requests[1].finish();
  await tick();
  assert.equal(requests.length, 2);
  player.stop();
  assert.equal(requests[1].signal.aborted, true);
});

test("listening review preloads only the next local source, never an Azure card", async () => {
  for (const provider of ["local", "azure"]) {
    const { player, el, requests } = fixture("First", () => ({ text: "下一条", lang: "zh-CN" }));
    player.move(true);
    el("speech-provider").value = provider;
    player.speak();
    requests[0].finish();
    await tick();
    assert.equal(requests.length, provider === "local" ? 2 : 1);
    if (provider === "local") {
      assert.equal(requests[1].lang, "zh-CN");
      assert.equal(requests[1].text, "下一条");
    }
    player.move(false);
    assert.equal(requests.at(-1).signal.aborted, true);
  }
});

test("old status responses cannot overwrite a new speed selection", async () => {
  const { player, el, controls } = fixture();
  const speed = el("speech-speed");
  speed.options = [{value: "1"}, {value: "0.75"}];
  const old = player.rateListener();
  speed.value = "0.75";
  speed.change();
  await tick();
  old(1);
  assert.equal(speed.value, "0.75");
  assert.deepEqual(controls, [{ url: "/api/speech/rate", body: { rate: 0.75 } }]);
  player.rateListener()(1);
  assert.equal(speed.value, "1");
});

test("training alternates both languages, counts rounds and reuses complete audio", async () => {
  const { el, requests, played } = fixture();
  el("practice-order").value = "both";
  el("practice-rounds").value = "2";
  el("practice-gap").value = "0";
  el("practice-start").click();
  for (let i = 0; i < 4; i++) {
    if (i < 2) requests[i].finish();
    await tick();
    assert.equal(played.length, i + 1);
    assert.match(el("speech-info").textContent, i % 2 ? /译文/ : /原文/);
    played[i].onended();
  }
  assert.equal(requests.length, 2);
  assert.equal(el("speech-stop").disabled, true);
  assert.match(el("speech-info").textContent, /训练完成.*2/);
});

test("cloud failure during pause waits for resume, then replays locally", async () => {
  const { el, requests, played, player } = fixture();
  el("speech-provider").value = "azure";
  player.speak();
  requests[0].finish();
  await tick();
  await el("speech-pause").click();
  played[0].onerror();
  assert.equal(requests.length, 1);
  await el("speech-pause").click();
  assert.equal(requests[1].provider, "local");
  assert.equal(requests[0].signal.aborted, true);
  requests[1].finish();
  await tick();
  assert.equal(played.length, 2);
  player.stop();
});

test("resume cannot overwrite practice completed in another window", async () => {
  let done = 1;
  const writes = [];
  const { el, requests, player } = fixture("Hello", undefined, async body => {
    if (body.progress) writes.push(body.progress.done);
    const prefs = { order: "both", rounds: 1 };
    return { ok: true, json: () => ({ prefs, progress: { ...prefs, done } }) };
  });
  const panel = el("practice");
  panel.open = true;
  await panel.toggle();
  assert.equal(el("practice-resume").hidden, false);
  done = 2;
  await el("practice-resume").click();
  await tick();
  player.stop();
  assert.deepEqual(writes, []);
  assert.equal(requests.length, 0);
  assert.match(el("practice-saved").textContent, /完成/);
});

test("resume waits for saved progress and writes only after finishing the next side", async () => {
  let online = true;
  const writes = [];
  const { el, requests, played } = fixture("Hello", undefined, async body => {
    if (!online) throw new Error("offline");
    if (body.progress) writes.push(body.progress.done);
    const prefs = { order: "both", rounds: 1, gap: 0 };
    return { ok: true, json: () => ({ prefs, progress: { ...prefs, done: writes.at(-1) ?? 1 } }) };
  });
  const panel = el("practice");
  panel.open = true;
  await panel.toggle();
  online = false;
  await el("practice-resume").click();
  assert.equal(requests.length, 0);
  assert.match(el("practice-saved").textContent, /暂不可用/);
  online = true;
  await el("practice-resume").click();
  assert.equal(requests[0].lang, "zh-CN");
  requests[0].finish();
  await tick();
  assert.deepEqual(writes, []);
  played[0].onended();
  await tick();
  assert.deepEqual(writes, [2]);
});

test("active practice uses the acknowledged session and stops writing after conflict", async () => {
  const writes = [];
  let acknowledge;
  const { el, requests, played, player } = fixture("Hello", undefined, async body => {
    writes.push(body);
    if (body.progress.done === 0) {
      await new Promise(resolve => { acknowledge = resolve; });
      return { ok: true, json: () => ({ session: "first" }) };
    }
    return { ok: false, status: 409 };
  });
  el("practice-order").value = "both";
  el("practice-rounds").value = "2";
  el("practice-gap").value = "0";
  el("practice-start").click();
  requests[0].finish();
  await tick();
  played[0].onended();
  await tick();
  assert.equal(writes.length, 1);
  assert.equal(writes[0].stage, true);
  acknowledge();
  await tick();
  assert.equal(writes[1].session, "first");
  requests[1].finish();
  await tick();
  played[1].onended();
  await tick();
  assert.equal(writes.length, 2);
  assert.match(el("practice-saved").textContent, /其他窗口/);
  player.stop();
});

test("completion waits for storage and retains the failed-save warning after refresh", async () => {
  let rejectSave;
  const prefs = { order: "both", rounds: 1, gap: 0 };
  const { el, requests, played } = fixture("Hello", undefined, async body => {
    if (body.progress) {
      await new Promise((_, reject) => { rejectSave = reject; });
    }
    return { ok: true, json: () => ({ prefs, progress: { ...prefs, done: 1 }, session: "old" }) };
  });
  const panel = el("practice");
  panel.open = true;
  await panel.toggle();
  await el("practice-resume").click();
  requests[0].finish();
  await tick();
  played[0].onended();
  await tick();
  assert.doesNotMatch(el("speech-info").textContent, /训练完成/);
  rejectSave(new Error("private detail"));
  await tick();
  assert.match(el("speech-info").textContent, /未确认|未保存/);
  assert.match(el("practice-saved").textContent, /1\/2/);
  assert.equal(el("practice-resume").hidden, false);
});

test("late practice save acknowledgement cannot replace a newer playback status", async () => {
  let acknowledge;
  const prefs = { order: "both", rounds: 1, gap: 0 };
  const { el, player, requests, played } = fixture("Hello", undefined, async body => {
    if (body.progress) await new Promise(resolve => { acknowledge = resolve; });
    return { ok: true, json: () => ({ prefs, progress: body.progress || { ...prefs, done: 1 }, session: "old" }) };
  });
  const panel = el("practice");
  panel.open = true;
  await panel.toggle();
  await el("practice-resume").click();
  requests[0].finish();
  await tick();
  played[0].onended();
  await tick();
  player.speak(false);
  const message = el("speech-info").textContent;
  assert.match(message, /正在合成/);
  acknowledge();
  await tick();
  assert.equal(el("speech-info").textContent, message);
  player.stop();
});

test("late web preference failure cannot overwrite active practice progress", async () => {
  const patches = [];
  let release;
  const { el, player } = fixture("Hello", undefined, async body => {
    if (body.prefs) {
      patches.push(body.prefs);
      return new Promise(resolve => { release = resolve; });
    }
    return { ok: true, json: () => ({ prefs: {}, session: "current" }) };
  });
  el("practice-order").value = "both";
  el("practice-rounds").value = "2";
  el("practice-gap").value = "0";
  el("practice-gap").change();
  await tick();
  el("practice-start").click();
  assert.match(el("practice-saved").textContent, /0\/4/);
  release({ ok: false, status: 503 });
  await tick();
  assert.deepEqual(patches, [{ gap: 0 }]);
  assert.match(el("practice-saved").textContent, /0\/4/);
  player.stop();
});

test("reopening practice preserves a failed local choice until readback confirms it", async () => {
  let release;
  let prefs = { order: "both", rounds: 2, gap: 2 };
  const patches = [];
  const { el } = fixture("Hello", undefined, async body => {
    if (body.prefs) {
      patches.push(body.prefs);
      return { ok: false, status: 503 };
    }
    const snapshot = { ...prefs };
    if (patches.length && !release) await new Promise(resolve => { release = resolve; });
    return { ok: true, json: () => ({ prefs: snapshot }) };
  });
  const panel = el("practice");
  panel.open = true;
  await panel.toggle();
  const gap = el("practice-gap");
  gap.value = "0";
  gap.change();
  await tick();
  panel.open = false;
  await panel.toggle();
  prefs.rounds = 3;
  panel.open = true;
  await panel.toggle();
  release();
  await tick();
  assert.equal(gap.value, "0");
  assert.equal(el("practice-rounds").value, "3");
  assert.match(el("practice-saved").textContent, /未保存/);
  prefs.gap = 0;
  await panel.toggle();
  assert.doesNotMatch(el("practice-saved").textContent, /未保存/);
  prefs.gap = 4;
  await panel.toggle();
  assert.equal(gap.value, "4");
  assert.deepEqual(patches, [{ gap: 0 }]);
});

for (const [session, conflict, confirmed] of [["run", false, true], ["other", false, false], ["run", true, false]]) {
  test(`web completion readback checks session=${session} and conflict=${conflict}`, async () => {
    const prefs = { order: "both", rounds: 1, gap: 0 };
    let writes = 0;
    const { el, requests, played } = fixture("Hello", undefined, async body => {
      if (body.progress) {
        writes++;
        if (conflict) return { ok: false, status: 409 };
        throw new Error("response lost");
      }
      return { ok: true, json: () => ({
        prefs, session: writes ? session : "run", progress: { ...prefs, done: writes ? 2 : 1 },
      }) };
    });
    el("practice").open = true;
    await el("practice").toggle();
    await el("practice-resume").click();
    requests[0].finish();
    await tick();
    played[0].onended();
    await tick();
    assert.equal(writes, 1);
    assert.match(el("speech-info").textContent, confirmed ? /训练完成/ : /未确认/);
  });
}

test("unverified workbench does not retry a cloud request with another voice", async () => {
  const { player, el, requests, played } = fixture();
  el("speech-provider").value = "azure";
  el("speech-provider").change();
  player.speak();
  requests[0].reject(new DOMException("Unavailable", "WorkbenchUnavailable"));
  await tick();
  assert.deepEqual(requests.map(r => r.provider), ["azure"]);
  assert.equal(played.length, 0);
  assert.equal(el("speech-info").textContent, "Unavailable");
});
