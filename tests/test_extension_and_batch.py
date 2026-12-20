"""Unit & integration tests for v0.3.0 batch streaming translation and MV3 browser extension."""

from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

from translatecraft.engine import TranslationEngine
from translatecraft.config import AppConfig, project_root
from translatecraft.prompts import build_batch_turn_prompt, parse_batch_output, parse_batch_streaming
from translatecraft.web_server import WorkbenchServer


class _FakeBatchWorker:
    """Mock stream-json worker that handles both single-turn and sentinel-delimited batch turns."""

    def __init__(self, gear: int, model: str, effort: str, drop_index: int | None = None) -> None:
        self.gear = gear
        self.model = model
        self.effort = effort
        self.drop_index = drop_index
        self.user_turns = 0
        self.warmed = True
        self.closed = False
        self.lock = threading.Lock()

    def is_alive(self) -> bool:
        return not self.closed

    def warmup(self, glossary_summary: str) -> None:
        self.warmed = True

    def send_turn(self, prompt: str, on_delta=None, is_cancelled=None) -> tuple[str, dict]:
        with self.lock:
            self.user_turns += 1
            src_m = re.search(r"<source_text>\n([\s\S]*?)\n</source_text>", prompt)
            src_text = src_m.group(1).strip() if src_m else "fallback"
            prefix_matches = list(re.finditer(r"(?:^|\n)@@(\d+)@@[ \t]*([^\n]+)", src_text))
            if prefix_matches:
                chunks: list[str] = []
                for m in prefix_matches:
                    idx = int(m.group(1))
                    src = m.group(2).strip()
                    if self.drop_index is not None and idx == self.drop_index:
                        continue
                    chunks.append(f"@@{idx}@@ [ZH] {src}")
                    acc = "\n".join(chunks)
                    if on_delta is not None:
                        on_delta(acc)
                return "\n".join(chunks), {"total_tokens": 60}

            reply = f"[SINGLE] {src_text}"
            if on_delta is not None:
                on_delta(reply)
            return reply, {"total_tokens": 20}

    def close(self) -> None:
        self.closed = True


class ExtensionAndBatchTests(unittest.TestCase):
    def test_batch_prompt_and_incremental_parser(self) -> None:
        prompt = build_batch_turn_prompt(
            [(0, "First paragraph with `sessionToken`."), (1, "Second paragraph.")],
            direction="en2zh",
            glossary_hint="Mandatory glossary: foundation -> 底座",
        )
        self.assertIn("@@0@@ First paragraph", prompt)
        self.assertIn("@@1@@ Second paragraph.", prompt)
        self.assertIn("Mandatory glossary: foundation -> 底座", prompt)

        # Partial streaming chunk: item 0 is guaranteed closed because @@1@@ started; item 1 is active
        partial = "@@0@@ 第一段包含 `sessionToken`。\n@@1@@ 第二段正在生"
        completed, active = parse_batch_streaming(partial)
        self.assertEqual(completed, {0: "第一段包含 `sessionToken`。"})
        self.assertEqual(active, (1, "第二段正在生"))

        only_closed = parse_batch_output(partial, include_incomplete=False)
        self.assertEqual(only_closed, {0: "第一段包含 `sessionToken`。"})

        with_trailing = parse_batch_output(partial, include_incomplete=True)
        self.assertEqual(
            with_trailing,
            {0: "第一段包含 `sessionToken`。", 1: "第二段正在生"},
        )

    def test_engine_translate_batch_cache_streaming_fallback_and_history_isolation(self) -> None:
        with tempfile.TemporaryDirectory(prefix="tc_batch_") as tmp:
            db_path = Path(tmp) / "tc.db"
            gls_path = Path(tmp) / "glossary.json"
            gls_path.write_text(json.dumps({"terms": {}, "do_not_translate": []}), encoding="utf-8")

            workers: list[_FakeBatchWorker] = []

            def _factory(g: int, m: str, e: str) -> _FakeBatchWorker:
                # Deliberately drop index 1 inside batch to test missing-item recovery fallback
                w = _FakeBatchWorker(g, m, e, drop_index=1)
                workers.append(w)
                return w

            cfg = AppConfig(glossary_path=gls_path, db_path=db_path)
            engine = TranslationEngine(cfg, worker_factory=_factory)
            try:
                # Pre-warm cache with one paragraph
                engine.translate("Cached intro paragraph.", gear=1, record_history=False)
                self.assertEqual(workers[0].user_turns, 1)

                streamed: list[dict] = []
                partials: list[dict] = []
                batch_items = [
                    {"id": "p0", "text": "Cached intro paragraph."},
                    {"id": "p1", "text": "Fresh paragraph one."},
                    {"id": "p1_dup", "text": "Fresh paragraph one."},
                    {"id": "p2", "text": "Fresh paragraph two."},
                    {"id": "p3", "text": "Fresh paragraph three."},
                ]
                results = engine.translate_batch(
                    batch_items,
                    direction_override="en2zh",
                    on_item=streamed.append,
                    on_partial=partials.append,
                    record_history=False,
                )

                self.assertEqual(len(results), 5)
                self.assertEqual(len(streamed), 5)
                # Cached item must stream first at 0ms
                self.assertEqual(streamed[0]["id"], "p0")
                self.assertTrue(streamed[0]["cached"])
                self.assertEqual(streamed[0]["duration_ms"], 0)

                # All 3 unique uncached items pack into 1 batch; index 1 ("p2") was dropped -> recovered via fallback!
                by_id = {r["id"]: r for r in results}
                self.assertEqual(by_id["p1"]["translation"], "[ZH] Fresh paragraph one.")
                self.assertEqual(by_id["p1_dup"]["translation"], "[ZH] Fresh paragraph one.")
                self.assertEqual(by_id["p2"]["translation"], "[SINGLE] Fresh paragraph two.")
                self.assertEqual(by_id["p3"]["translation"], "[ZH] Fresh paragraph three.")

                # Webpage batch translations must NOT spam personal Translation History
                self.assertEqual(engine.history(), [])
            finally:
                engine.close()

            # Cross-restart SQLite cache must serve all 4 paragraphs at 0ms with 0 worker turns!
            workers2: list[_FakeBatchWorker] = []
            engine2 = TranslationEngine(
                AppConfig(glossary_path=gls_path, db_path=db_path),
                worker_factory=lambda g, m, e: workers2.append(_FakeBatchWorker(g, m, e)) or workers2[-1],
            )
            try:
                res2 = engine2.translate_batch(batch_items, direction_override="en2zh")
                self.assertEqual(len(res2), 5)
                self.assertTrue(all(r["cached"] and r["duration_ms"] == 0 for r in res2))
                self.assertEqual(len(workers2), 0)
            finally:
                engine2.close()

    def test_http_batch_api_and_extension_cors_security(self) -> None:
        with tempfile.TemporaryDirectory(prefix="tc_batch_http_") as tmp:
            gls_path = Path(tmp) / "glossary.json"
            gls_path.write_text(json.dumps({"terms": {}, "do_not_translate": []}), encoding="utf-8")
            cfg = AppConfig(glossary_path=gls_path, web_port=0)
            engine = TranslationEngine(cfg, worker_factory=lambda g, m, e: _FakeBatchWorker(g, m, e))
            server = WorkbenchServer(cfg, engine, port=0, icon_path=Path(tmp) / "tc.ico")
            url = server.start()
            try:
                ext_origin = "chrome-extension://abcdefghijklmnopabcdefghijklmnop"

                # 1. Extension OPTIONS preflight allowed with matching ACAO header
                opt_req = urllib.request.Request(
                    f"{url}/api/translate/batch",
                    headers={"Origin": ext_origin},
                    method="OPTIONS",
                )
                with urllib.request.urlopen(opt_req, timeout=2.0) as resp:
                    self.assertEqual(resp.status, 204)
                    self.assertEqual(resp.headers.get("Access-Control-Allow-Origin"), ext_origin)

                # 2. Extension POST /api/translate/batch streams NDJSON items + done
                batch_req = urllib.request.Request(
                    f"{url}/api/translate/batch",
                    data=json.dumps(
                        {
                            "items": [
                                {"id": "1", "text": "Zero-copy deserialization reduces GC pressure."},
                                {"id": "2", "text": "Keep `sessionToken` immutable across retries."},
                            ],
                            "direction": "en2zh",
                        }
                    ).encode("utf-8"),
                    headers={"Content-Type": "application/json", "Origin": ext_origin},
                    method="POST",
                )
                with urllib.request.urlopen(batch_req, timeout=3.0) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertEqual(resp.headers.get("Access-Control-Allow-Origin"), ext_origin)
                    events = [
                        json.loads(line)
                        for line in resp.read().decode("utf-8").splitlines()
                        if line.strip()
                    ]

                item_events = [ev["item"] for ev in events if ev["type"] == "item"]
                done_events = [ev for ev in events if ev["type"] == "done"]
                self.assertEqual(len(item_events), 2)
                self.assertEqual(len(done_events), 1)
                self.assertEqual(done_events[0]["total"], 2)

                for oversized in ([{"text": "abc"}] * 16, [{"text": "a" * 1900}, {"text": "b" * 1901}]):
                    req = urllib.request.Request(
                        f"{url}/api/translate/batch",
                        data=json.dumps({"items": oversized}).encode(),
                        headers={"Content-Type": "application/json", "Origin": ext_origin},
                    )
                    with self.assertRaises(urllib.error.HTTPError) as error:
                        urllib.request.urlopen(req, timeout=2.0)
                    self.assertEqual(error.exception.code, 400)

                # 3. Malicious web origin MUST still be blocked with 403
                evil_req = urllib.request.Request(
                    f"{url}/api/translate/batch",
                    data=json.dumps({"items": [{"id": "1", "text": "hello"}]}).encode("utf-8"),
                    headers={"Content-Type": "application/json", "Origin": "https://evil.example"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(evil_req, timeout=2.0)
                self.assertEqual(ctx.exception.code, 403)
            finally:
                server.stop()
                engine.close()

    def test_extension_manifest_and_content_js_logic_in_node(self) -> None:
        ext_dir = project_root() / "extension"
        manifest = json.loads((ext_dir / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["manifest_version"], 3)
        self.assertIn("toggle-page-translate", manifest["commands"])
        self.assertIn("toggle-display-mode", manifest["commands"])
        for icon_rel in manifest["icons"].values():
            self.assertTrue((ext_dir / icon_rel).is_file(), f"Missing icon: {icon_rel}")
        for rel in ("background.js", "content.js", "content.css", "popup.html", "popup.css", "popup.js"):
            self.assertTrue((ext_dir / rel).is_file(), f"Missing extension asset: {rel}")

        content_js = (ext_dir / "content.js").as_posix()
        script = f"""
const assert = require('assert');
const ext = require({json.dumps(content_js)});

assert.strictEqual(ext.detectTextDirection('Zero-copy deserialization reduces GC pressure.'), 'en2zh');
assert.strictEqual(ext.detectTextDirection('修复 HTTP API 的 sessionToken 并发竞态'), 'zh2en');

// Noise / already-in-target filtering
assert.strictEqual(ext.shouldTranslateText('2026-12-02', 'en2zh'), false);
assert.strictEqual(ext.shouldTranslateText('https://example.com/docs', 'en2zh'), false);
assert.strictEqual(ext.shouldTranslateText('这段本来就是中文', 'en2zh'), false);
assert.strictEqual(ext.shouldTranslateText('This paragraph should be translated.', 'en2zh'), true);
assert.strictEqual(ext.shouldTranslateText('这段中文需要译为英文', 'zh2en'), true);

// extractBlockText preserves inline <code> as backticks and ignores injected <tc-bilingual-block>
const fakeBlock = {{
  nodeType: 1,
  tagName: 'P',
  childNodes: [
    {{ nodeType: 3, nodeValue: 'Protect ' }},
    {{ nodeType: 1, tagName: 'CODE', textContent: 'sessionToken' }},
    {{ nodeType: 3, nodeValue: ' with an idempotent lock.' }},
    {{ nodeType: 1, tagName: 'TC-BILINGUAL-BLOCK', textContent: '不应重复抓取已注入译文' }},
  ],
}};
assert.strictEqual(
  ext.extractBlockText(fakeBlock),
  'Protect `sessionToken` with an idempotent lock.'
);

// renderInlineCodeSafe renders <code> tokens cleanly and never creates <script> elements
const created = [];
const fakeDoc = {{
  createElement(tag) {{
    const el = {{ tag: tag.toLowerCase(), className: '', textContent: '' }};
    created.push(el);
    return el;
  }},
  createTextNode(t) {{
    return {{ tag: '#text', textContent: String(t) }};
  }},
}};
const host = {{
  children: [],
  set textContent(v) {{ this.children = []; }},
  appendChild(c) {{ this.children.push(c); return c; }},
}};
ext.renderInlineCodeSafe(host, '使用 `sessionToken` 并忽略 <script>alert(1)</script>', fakeDoc);
assert.strictEqual(created.length, 1);
assert.strictEqual(created[0].tag, 'code');
assert.strictEqual(created[0].textContent, 'sessionToken');
assert(!host.children.some(c => c.tag === 'script'), 'Zero script elements allowed');
console.log('EXTENSION_CONTENT_JS_OK');
"""
        proc = subprocess.run(
            ["node", "-e", script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"node failed: {proc.stderr}\n{proc.stdout}")
        self.assertIn("EXTENSION_CONTENT_JS_OK", proc.stdout)

    def test_extension_alt_a_keydown_triggers_sync_batch_and_streaming_render(self) -> None:
        content_js = (project_root() / "extension" / "content.js").as_posix()
        script = f"""
const assert = require('assert');
const fs = require('fs');
const vm = require('vm');

const keyListeners = [];
let portPosted = null;
let portMsgCb = null;

function makeEl(tag, text, children = []) {{
  const attrs = {{}};
  const cls = new Set();
  return {{
    nodeType: 1,
    tagName: tag.toUpperCase(),
    isConnected: true,
    childNodes: text ? [{{ nodeType: 3, nodeValue: text }}, ...children] : [...children],
    children: [...children],
    dataset: {{}},
    style: {{ setProperty() {{}} }},
    classList: {{
      add(...xs) {{ xs.forEach(x => cls.add(x)); }},
      remove(...xs) {{ xs.forEach(x => cls.delete(x)); }},
      contains(x) {{ return cls.has(x); }},
    }},
    set className(v) {{ cls.clear(); String(v).split(/\\s+/).filter(Boolean).forEach(x => cls.add(x)); }},
    get className() {{ return Array.from(cls).join(' '); }},
    setAttribute(k, v) {{ attrs[k] = String(v); }},
    getAttribute(k) {{ return attrs[k] ?? null; }},
    removeAttribute(k) {{ delete attrs[k]; }},
    closest() {{ return null; }},
    getBoundingClientRect() {{ return {{ top: 80, bottom: 120, width: 600, height: 40 }}; }},
    appendChild(c) {{ this.children.push(c); this.childNodes.push(c); c.parentNode = this; return c; }},
    append(...cs) {{ cs.forEach(c => this.appendChild(c)); }},
    addEventListener(event, fn) {{ this[event] = fn; }},
    querySelector(sel) {{
      if (sel === '.tc-pill-dot') return this.children[0];
      if (sel === '.tc-pill-text') return this.children[1];
      return null;
    }},
    querySelectorAll(sel) {{
      if (sel === '.tc-pill-btn') return [this.children[2], this.children[3]];
      return [];
    }},
    get textContent() {{
      return this.childNodes.map(c => c.nodeType === 3 ? c.nodeValue : c.textContent).join('');
    }},
    set textContent(v) {{
      this.childNodes = v ? [{{ nodeType: 3, nodeValue: String(v) }}] : [];
      this.children = [];
    }},
  }};
}}

const p1 = makeEl('p', 'First technical paragraph about distributed systems.');
const p2 = makeEl('p', 'Second paragraph explaining idempotent retries.');
const extra = Array.from({{length: 16}}, (_, i) => makeEl('p', 'Additional technical paragraph number ' + i));
let observe;
for (const p of extra) p.getBoundingClientRect = () => ({{top: 2000, bottom: 2040, width: 600, height: 40}});
const body = makeEl('body', '');
body.querySelectorAll = (sel) => {{
  if (sel === 'article') return [makeEl('article', 'a'), makeEl('article', 'b')];
  if (sel.includes('p,h1')) return [p1, p2, ...extra];
  return [];
}};

const ctx = {{
  console, setTimeout, clearTimeout, Date, Math, Map, Set, WeakMap,
  Array, String, Number, Boolean, Object, Promise,
  IntersectionObserver: class {{ constructor(cb) {{ observe = cb; }} observe() {{}} unobserve() {{}} disconnect() {{}} }},
  MutationObserver: class {{ observe() {{}} disconnect() {{}} }},
  chrome: {{
    runtime: {{
      sendMessage: () => Promise.resolve({{ ok: true, settings: {{ port: 18765, direction: 'auto', displayMode: 'bilingual', stylePreset: 'accent', autoHosts: [] }} }}),
      onMessage: {{ addListener() {{}} }},
      connect() {{
        return {{
          onMessage: {{ addListener(cb) {{ portMsgCb = cb; }} }},
          onDisconnect: {{ addListener() {{}} }},
          postMessage(msg) {{ portPosted = msg; }},
          disconnect() {{}},
        }};
      }},
    }},
  }},
  document: {{
    body,
    documentElement: body,
    activeElement: body,
    createElement: (tag) => makeEl(tag, ''),
    createTextNode: (t) => ({{ nodeType: 3, nodeValue: String(t) }}),
    addEventListener() {{}},
    querySelectorAll: (sel) => body.querySelectorAll(sel),
  }},
  window: null,
}};
ctx.window = {{
  innerHeight: 900,
  location: {{ hostname: 'example.com' }},
  getComputedStyle: () => ({{ display: 'block', visibility: 'visible', opacity: '1', fontSize: '16px', lineHeight: '24px' }}),
  addEventListener(ev, fn) {{ if (ev === 'keydown') keyListeners.push(fn); }},
}};

const code = fs.readFileSync({json.dumps(content_js)}, 'utf8');
vm.runInNewContext(code, ctx);

assert.strictEqual(keyListeners.length, 1, 'Alt+A keydown listener must attach on window');
let prevented = false;
keyListeners[0]({{
  altKey: true, ctrlKey: false, metaKey: false, shiftKey: false,
  code: 'KeyA', key: 'a', target: body,
  preventDefault() {{ prevented = true; }},
  stopPropagation() {{}},
}});
assert.strictEqual(prevented, true, 'Alt+A must preventDefault');
assert(portPosted && portPosted.items.length === 2, 'Alt+A must synchronously dispatch both paragraphs');

portMsgCb({{ type: 'partial', partial: {{ id: portPosted.items[0].id, text: '第一段分布式' }} }});
assert(p1.children[0].textContent.includes('第一段分布式'), 'Partial stream must render immediately');
portMsgCb({{ type: 'item', item: {{ id: portPosted.items[0].id, translation: '关于分布式系统的第一段技术说明。' }} }});
assert.strictEqual(p1.getAttribute('data-tc-translated'), '1');
assert.strictEqual(p1.children[0].textContent, '关于分布式系统的第一段技术说明。');
portMsgCb({{type: 'item', item: {{id: portPosted.items[1].id, translation: '第二段'}}}});
portMsgCb({{type: 'done'}});
for (const p of extra) p.getBoundingClientRect = p1.getBoundingClientRect;
observe(extra.map(target => ({{target, isIntersecting: true}})));
setTimeout(() => {{
  assert.strictEqual(portPosted.items.length, 13, 'scroll must share the initial 15-item budget');
  for (const item of portPosted.items) portMsgCb({{type:'item', item:{{id:item.id, translation:'译文'}}}});
  portMsgCb({{type:'done'}});
  const more = body.children.find(el => el.tagName === 'TC-FLOATING-PILL').children[4];
  assert.strictEqual(more.hidden, false);
  const long = ['First ', 'Second '].map(prefix => makeEl('p', prefix + 'technical text '.repeat(130)));
  extra.push(...long);
  more.click();
  assert.strictEqual(portPosted.items.length, 4, 'resume with three remaining paragraphs and one long paragraph');
  assert(portPosted.items.reduce((n, item) => n + item.text.length, 0) <= 3800);
  assert.strictEqual(more.hidden, false);
  for (const item of portPosted.items) portMsgCb({{type:'item', item:{{id:item.id, translation:'译文'}}}});
  portMsgCb({{type:'done'}});
  more.click();
  assert.strictEqual(portPosted.items.length, 1, 'the second long paragraph requires a new round');
  assert.strictEqual(more.hidden, true);
  console.log('LIVE_ALTA_E2E_SIM_OK');
}}, 80);
"""
        proc = subprocess.run(
            ["node", "-e", script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"Alt+A sim failed: {proc.stderr}\n{proc.stdout}")
        self.assertIn("LIVE_ALTA_E2E_SIM_OK", proc.stdout)

    def test_lol_wiki_leaf_div_and_center_block_discovery(self) -> None:
        content_js = (project_root() / "extension" / "content.js").as_posix()
        script = f"""
const assert = require('assert');
const ext = require({json.dumps(content_js)});

function node(tag, text = '', children = [], parent = null) {{
  const el = {{
    nodeType: 1,
    tagName: tag.toUpperCase(),
    parentElement: parent,
    childNodes: text ? [{{ nodeType: 3, nodeValue: text }}, ...children] : [...children],
    children: [...children],
    closest() {{ return null; }},
    getBoundingClientRect() {{ return {{ width: 300, height: 36 }}; }},
    querySelector(sel) {{
      const tags = new Set(sel.split(',').map(s => s.trim().toUpperCase()));
      const walk = (n) => {{
        for (const ch of (n.children || [])) {{
          if (tags.has(ch.tagName)) return ch;
          const found = walk(ch);
          if (found) return found;
        }}
        return null;
      }};
      return walk(this);
    }},
    querySelectorAll(sel) {{
      const tags = new Set(sel.split(',').map(s => s.trim().toUpperCase()));
      const acc = [];
      const walk = (n) => {{
        for (const ch of (n.children || [])) {{
          if (tags.has(ch.tagName)) acc.push(ch);
          walk(ch);
        }}
      }};
      walk(this);
      return acc;
    }},
    get textContent() {{
      return this.childNodes.map(c => c.nodeType === 3 ? c.nodeValue : c.textContent).join('');
    }},
  }};
  for (const ch of el.children) ch.parentElement = el;
  return el;
}}

// Mirror exact League of Legends Wiki homepage DOM patterns
const h2Welcome = node('h2', 'Welcome to the League of Legends Wiki!');
const pIntro = node('p', 'This is the official wiki for League of Legends, developed by Riot Games.');
const tileA = node('a', 'Champions');
const tileDiv = node('div', '', [tileA]);
const newsHeader = node('div', 'Dev Update: Season 1 2027');
const newsText = node('div', 'Pabro and Meddler talk about gameplay changes coming to Summoner\\'s Rift.');
const eventCenter = node('center', '• New skins • New cosmetics • New event pass');
const emptyIconLi = node('li', '', [node('a', '', [node('img')])]);
const newsRow = node('div', '', [newsHeader, newsText]);
const root = node('div', '', [h2Welcome, pIntro, tileDiv, newsRow, eventCenter, emptyIconLi]);

const win = {{ getComputedStyle: () => ({{ display: 'block', visibility: 'visible', opacity: '1' }}) }};
const blocks = ext.collectTranslatableBlocks(root, win);
const texts = blocks.map(b => b.text);

assert(texts.includes('Welcome to the League of Legends Wiki!'), 'h2 captured');
assert(texts.includes('Champions'), 'leaf div>a category tile captured');
assert(texts.includes('Dev Update: Season 1 2027'), 'news header div captured');
assert(texts.some(t => t.includes('Pabro and Meddler')), 'news body div captured');
assert(texts.some(t => t.includes('New skins')), 'center event bullets captured');
assert(!blocks.some(b => b.el === newsRow), 'non-leaf wrapper div must NOT be duplicated');
assert(!blocks.some(b => b.el === emptyIconLi), 'empty champion icon li must be skipped');
console.log('LOL_WIKI_DOM_DISCOVERY_OK');
"""
        proc = subprocess.run(
            ["node", "-e", script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"LoL Wiki DOM test failed: {proc.stderr}\n{proc.stdout}")
        self.assertIn("LOL_WIKI_DOM_DISCOVERY_OK", proc.stdout)


if __name__ == "__main__":
    unittest.main()
