(() => {
  "use strict";

  const FORBIDDEN_TAGS = new Set([
    "SCRIPT",
    "STYLE",
    "NOSCRIPT",
    "TEMPLATE",
    "SVG",
    "MATH",
    "CANVAS",
    "VIDEO",
    "AUDIO",
    "IFRAME",
    "OBJECT",
    "EMBED",
    "CODE",
    "PRE",
    "KBD",
    "SAMP",
    "VAR",
    "TEXTAREA",
    "INPUT",
    "SELECT",
    "OPTION",
    "BUTTON",
    "NAV",
    "ASIDE",
    "FOOTER",
    "TC-BILINGUAL-BLOCK",
    "TC-FLOATING-PILL",
  ]);

  const CANDIDATE_SELECTOR = [
    "p",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "li",
    "blockquote",
    "td",
    "th",
    "dt",
    "dd",
    "figcaption",
    "summary",
    "center",
    "caption",
    '[role="heading"]',
    '[data-testid="tweetText"]',
    '[data-testid="post-title"]',
    ".commtext",
    ".titleline",
  ].join(",");

  const BLOCK_DESCENDANT_SELECTOR = [
    "div",
    "section",
    "article",
    "main",
    "aside",
    "nav",
    "header",
    "footer",
    "p",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "ul",
    "ol",
    "li",
    "dl",
    "dt",
    "dd",
    "table",
    "thead",
    "tbody",
    "tr",
    "td",
    "th",
    "blockquote",
    "pre",
    "figure",
    "figcaption",
    "form",
    "hr",
    "center",
    "details",
    "summary",
    "caption",
  ].join(",");

  const SKIP_ANCESTOR_SELECTOR = [
    "pre",
    "code",
    "nav",
    "footer",
    "aside",
    "svg",
    "math",
    "button",
    "form",
    "script",
    "style",
    "noscript",
    "textarea",
    "select",
    "[contenteditable='true']",
    "[contenteditable='']",
    "[translate='no']",
    ".notranslate",
    ".katex",
    ".MathJax",
    ".highlight",
    ".blob-code",
    ".cm-editor",
    ".monaco-editor",
    "tc-bilingual-block",
    "tc-floating-pill",
  ].join(",");

  function detectTextDirection(text) {
    const cleaned = String(text || "")
      .replace(/`[^`\n]+`/g, " ")
      .replace(/(?:https?:\/\/\S+|[A-Za-z]:\\[^\s]+|(?:\/[\w.\-]+)+)/g, " ")
      .replace(/(?:^|\s)--?[A-Za-z][A-Za-z0-9_-]*/g, " ");

    const cjk = (cleaned.match(/[\u4e00-\u9fff]/g) || []).length;
    if (cjk === 0) return "en2zh";

    const cjkPunct = (cleaned.match(/[\u3000-\u303f\uff01-\uff0f\uff1a-\uff20\uff3b-\uff40\uff5b-\uff65]/g) || []).length;
    const proseOnly = cleaned.replace(
      /\b(?:[a-z]+[A-Z][A-Za-z0-9]*|[A-Z][a-z]+[A-Z][A-Za-z0-9]*|[A-Za-z0-9]+_[A-Za-z0-9_]+|[A-Z]{2,}[0-9]*)\b/g,
      " "
    );
    const enProseWords = (proseOnly.match(/[A-Za-z]+(?:[-'][A-Za-z]+)*/g) || []).length;
    if (enProseWords === 0) return "zh2en";

    const cjkMass = cjk + 0.5 * cjkPunct;
    const enMass = enProseWords * 1.5;
    return cjkMass >= enMass ? "zh2en" : "en2zh";
  }

  function shouldTranslateText(text, targetDirection) {
    const trimmed = String(text || "").trim();
    if (trimmed.length < 2) return false;

    const stripped = trimmed
      .replace(/`[^`\n]+`/g, " ")
      .replace(/https?:\/\/\S+/g, " ")
      .trim();

    const cjk = (stripped.match(/[\u4e00-\u9fff]/g) || []).length;
    const latinWords = (stripped.match(/[A-Za-z]{2,}/g) || []).length;

    // Pure numbers, version strings, single punctuation, or pure code
    if (cjk === 0 && latinWords === 0) return false;
    if (cjk === 0 && latinWords === 1 && stripped.length < 3) return false;

    if (targetDirection === "en2zh") {
      // Only translate blocks that are predominantly English
      return detectTextDirection(trimmed) === "en2zh";
    }
    if (targetDirection === "zh2en") {
      // Only translate blocks that are predominantly Chinese
      return detectTextDirection(trimmed) === "zh2en";
    }
    return true;
  }

  function extractBlockText(el) {
    const parts = [];

    function walk(node) {
      if (!node) return;
      if (node.nodeType === 3) {
        parts.push(node.nodeValue || "");
        return;
      }
      if (node.nodeType !== 1) return;
      const tag = (node.tagName || "").toUpperCase();
      if (tag === "TC-BILINGUAL-BLOCK" || tag === "TC-FLOATING-PILL") return;
      if (tag === "SCRIPT" || tag === "STYLE" || tag === "NOSCRIPT" || tag === "SVG") return;
      if (node.getAttribute && (node.getAttribute("aria-hidden") === "true" || node.hidden)) return;
      if (tag === "BR") {
        parts.push("\n");
        return;
      }
      if (tag === "CODE" || tag === "KBD") {
        const codeTxt = (node.textContent || "").trim();
        if (codeTxt) parts.push(" `" + codeTxt + "` ");
        return;
      }
      const children = node.childNodes || [];
      for (let i = 0; i < children.length; i += 1) {
        walk(children[i]);
      }
    }

    walk(el);
    return parts
      .join("")
      .replace(/[ \t\f\v]+/g, " ")
      .replace(/ *\n */g, "\n")
      .replace(/\n{3,}/g, "\n\n")
      .trim();
  }

  function isElementForbidden(el) {
    if (!el || el.nodeType !== 1) return true;
    const tag = (el.tagName || "").toUpperCase();
    if (FORBIDDEN_TAGS.has(tag)) return true;
    if (typeof el.closest === "function") {
      if (el.closest(SKIP_ANCESTOR_SELECTOR)) return true;
      // Skip site navigation <header> unless it lives inside <article> or <main>
      const hdr = el.closest("header");
      if (hdr && !hdr.closest("article, main, [role='main']")) return true;
    }
    return false;
  }

  function isElementVisible(el, win) {
    if (!win || typeof win.getComputedStyle !== "function") return true;
    const style = win.getComputedStyle(el);
    if (!style) return true;
    if (style.display === "none" || style.visibility === "hidden" || style.opacity === "0") {
      return false;
    }
    if (style.display !== "contents" && typeof el.getBoundingClientRect === "function") {
      const rect = el.getBoundingClientRect();
      if (rect.width === 0 && rect.height === 0) return false;
    }
    return true;
  }

  function isLeafInlineBlock(el) {
    if (!el || typeof el.querySelector !== "function") return false;
    return !el.querySelector(BLOCK_DESCENDANT_SELECTOR);
  }

  function hasTranslatableChildBlock(el) {
    if (typeof el.querySelectorAll !== "function") return false;
    const nested = el.querySelectorAll(CANDIDATE_SELECTOR);
    for (let i = 0; i < nested.length; i += 1) {
      const child = nested[i];
      if (child === el) continue;
      if (!isElementForbidden(child) && extractBlockText(child).length >= 2) {
        return true;
      }
    }
    return false;
  }

  function pickContentRoot(doc) {
    // Only narrow to a container when it uniquely represents the main article/body
    // (avoids grabbing just the 1st <article> card on multi-post feeds like X/Reddit/blogs).
    const singleSelectors = [
      "#mw-content-text",
      ".mw-parser-output",
      "article",
      "main",
      '[role="main"]',
      ".markdown-body",
      ".post-content",
      ".article-content",
      ".entry-content",
    ];
    const bodyLen = ((doc.body && doc.body.textContent) || "").trim().length;
    for (const sel of singleSelectors) {
      const matches = doc.querySelectorAll ? doc.querySelectorAll(sel) : [];
      if (matches.length !== 1) continue;
      const found = matches[0];
      const len = (found.textContent || "").trim().length;
      if (len >= 120 && (bodyLen === 0 || len >= bodyLen * 0.25)) {
        return found;
      }
    }
    return doc.body || doc.documentElement;
  }

  function collectTranslatableBlocks(root, win) {
    if (!root || typeof root.querySelectorAll !== "function") return [];
    const raw = [];
    const seen = new Set();

    // 1. Semantic readable blocks (p, h1-h6, li, td, center, blockquote, etc.)
    const semanticNodes = root.querySelectorAll(CANDIDATE_SELECTOR);
    for (let i = 0; i < semanticNodes.length; i += 1) {
      const el = semanticNodes[i];
      if (seen.has(el) || isElementForbidden(el)) continue;
      if (!isElementVisible(el, win)) continue;
      const text = extractBlockText(el);
      if (text.length < 2 || text.length > 2600) continue;
      seen.add(el);
      raw.push({ el, text });
    }

    // 2. Universal leaf inline-only <div>/<section> blocks (wikis, news cards, portals, SPAs)
    const containerNodes = root.querySelectorAll("div, section");
    for (let i = 0; i < containerNodes.length; i += 1) {
      const el = containerNodes[i];
      if (seen.has(el) || isElementForbidden(el)) continue;
      if (!isElementVisible(el, win)) continue;
      if (!isLeafInlineBlock(el)) continue;
      const text = extractBlockText(el);
      if (text.length < 2 || text.length > 2200) continue;
      seen.add(el);
      raw.push({ el, text });
    }

    if (raw.length <= 1) return raw;

    // 3. O(N) innermost-leaf deduplication: drop any candidate that contains another candidate
    const nonLeaf = new Set();
    for (let i = 0; i < raw.length; i += 1) {
      let cur = raw[i].el.parentElement;
      while (cur && cur !== root) {
        if (seen.has(cur)) {
          nonLeaf.add(cur);
        }
        cur = cur.parentElement;
      }
    }

    return raw.filter((item) => !nonLeaf.has(item.el));
  }

  function detectPageDirection(blockItems, configuredDirection) {
    if (configuredDirection === "en2zh" || configuredDirection === "zh2en") {
      return configuredDirection;
    }
    const sample = blockItems
      .slice(0, 24)
      .map((item) => item.text)
      .join("\n");
    return detectTextDirection(sample);
  }

  function renderInlineCodeSafe(container, text, doc) {
    container.textContent = "";
    const parts = String(text || "").split(/(`[^`\n]+`)/g);
    for (let i = 0; i < parts.length; i += 1) {
      const part = parts[i];
      if (!part) continue;
      if (part.length >= 2 && part.startsWith("`") && part.endsWith("`")) {
        const code = doc.createElement("code");
        code.className = "tc-inline-code";
        code.textContent = part.slice(1, -1);
        container.appendChild(code);
      } else {
        container.appendChild(doc.createTextNode(part));
      }
    }
  }

  // Export pure helpers for automated Node unit tests
  function localReader(synth, Utterance) {
    let active = null;
    function releaseUtterance(job) {
      // A speech engine may retain its last utterance after playback.
      const line = job.utterance;
      line.onstart = line.onend = line.onerror = null;
      job.utterance = null;
    }
    function stop() {
      const old = active;
      active = null;
      if (!old) return;
      if (old.rest) clearTimeout(old.rest.timer);
      if (old.utterance) {
        releaseUtterance(old);
        synth.cancel();
      }
      old.report("");
    }

    function tick(job) {
      if (job !== active || !job.rest || job.paused) return;
      const left = job.rest.until - Date.now();
      if (left <= 0) return skip();
      job.report(job.prefix + "请跟读 " + Math.ceil(left / 1000) + " 秒", "gap");
      job.rest.timer = setTimeout(() => tick(job), Math.min(250, left));
    }

    function pauseGap() {
      if (!active?.rest) return;
      const job = active;
      job.paused = !job.paused;
      if (job.paused) {
        clearTimeout(job.rest.timer);
        job.rest.left = job.rest.until - Date.now();
        job.report(job.prefix + "已暂停", "paused");
      } else {
        job.rest.until = Date.now() + job.rest.left;
        tick(job);
      }
    }

    function skip() {
      if (!active?.rest) return;
      const job = active;
      clearTimeout(job.rest.timer);
      job.rest = null;
      job.paused = false;
      job.next();
    }

    function play(sides, rate, report, rounds, gap, offset = 0, checkpoint = null) {
      stop();
      const voices = synth.getVoices().filter(v => v.localService);
      const tracks = [];
      for (const {text, lang, name} of sides) {
        const voice = voices.find(v => v.lang.replace("_", "-") === lang)
          || voices.find(v => v.lang.split(/[-_]/)[0] === lang.slice(0, 2));
        if (!voice) return report("未找到 " + lang + " 本机语音，请安装语音包后重试");
        if (!text.trim()) return report("没有可朗读的正文");
        tracks.push({text, name, voice});
      }
      let side = offset;
      let text = "";
      let voice;
      const job = active = { report, next };
      function next() {
        if (active !== job) return;
        text = text.trim();
        if (!text) {
          checkpoint?.(side);
          if (side === tracks.length * rounds) {
            active = null;
            report(tracks[0].name ? `训练完成 · 共 ${rounds} 轮` : "朗读完成", undefined, true);
            return;
          }
          const track = tracks[side % tracks.length];
          const turn = Math.floor(side / tracks.length) + 1;
          job.prefix = track.name ? `${turn}/${rounds} 轮 · ${track.name} · ` : "";
          voice = track.voice;
          text = track.text.trim();
          side++;
        }
        const head = Array.from(text.slice(0, 320)).slice(0, 160).join("");
        const end = text.length === head.length ? head.length :
          Math.max(...Array.from(" 。！？.!?\n", c => head.lastIndexOf(c) + 1)) || head.length;
        const line = job.utterance = new Utterance(text.slice(0, end));
        text = text.slice(end);
        Object.assign(line, { voice, lang: voice.lang, rate });
        let started = Date.now();
        line.onstart = () => { started = Date.now(); };
        line.onend = () => {
          if (active !== job || job.utterance !== line) return;
          releaseUtterance(job);
          if (!gap) return next();
          const seconds = gap === "auto" ? Math.min(20, Math.max(2, Math.ceil((Date.now() - started) / 1000))) : gap;
          job.rest = { until: Date.now() + seconds * 1000 };
          tick(job);
        };
        line.onerror = () => {
          if (active !== job || job.utterance !== line) return;
          releaseUtterance(job);
          active = null;
          report("朗读失败，请检查系统语音");
        };
        report(job.prefix + "朗读中", "playing");
        synth.speak(line);
      }
      next();
    }
    function read(text, lang, rate, report) {
      play([{ text, lang }], rate, report, 1, 0);
    }
    return { read, play, stop, pauseGap, skip };
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = {
      localReader,
      detectTextDirection,
      shouldTranslateText,
      extractBlockText,
      collectTranslatableBlocks,
      detectPageDirection,
      renderInlineCodeSafe,
    };
    return;
  }

  // Guard against double injection in the same extension world
  if (window.__translateCraftExtensionLoaded) return;
  window.__translateCraftExtensionLoaded = true;

  const reader = window.speechSynthesis && window.SpeechSynthesisUtterance
    ? localReader(window.speechSynthesis, window.SpeechSynthesisUtterance) : null;
  let pageGeneration = 0;
  if (reader) {
    window.speechSynthesis.getVoices();
    window.addEventListener("pagehide", () => {
      ++pageGeneration;
      ++readerAction;
      ++practiceRevision;
      reader.stop();
    });
  }

  const rates = [1, 1.25, 1.5, 0.5, 0.75, 0.9];
  const practicePrefs = { order: "both", rounds: "2", gap: "auto" };
  let practiceWrites = Promise.resolve();
  let practiceRevision = 0;
  let readerAction = 0;
  const latestPracticeWrite = new WeakMap();
  const unsavedPrefs = new Map();
  function savePractice(payload, note, run) {
    const version = ++practiceRevision;
    const generation = pageGeneration;
    latestPracticeWrite.set(note, version);
    practiceWrites = practiceWrites.then(async () => {
      if (run?.blocked) return;
      const body = await payload;
      // Do not start a run after navigation. Keep checkpoints for sides
      // already completed while the page was active.
      if (run && !body.progress.done && !run.completedSide && !run.isCurrent()) {
        run.blocked = true;
        return;
      }
      if (run && !body.key) {
        run.blocked = true;
        if (run.isCurrent()) note.textContent = "训练记录暂不可用，请重新展开跟读面板";
        return;
      }
      if (run && body.progress.done) body.session = run.session;
      else if (run) body.stage = true;
      const saved = await safeSendMessage({ type: "TC_PRACTICE", body });
      if (body.prefs) {
        for (const [name, value] of Object.entries(body.prefs)) {
          if (saved?.prefs?.[name] === value) unsavedPrefs.delete(name);
          else unsavedPrefs.set(name, value);
        }
      }
      if (!saved?.prefs) {
        if (run) run.blocked = true;
        const currentPreference = generation === pageGeneration && note.isConnected &&
          latestPracticeWrite.get(note) === version;
        if (run ? run.isCurrent() : currentPreference) {
          note.textContent = saved?.conflict ? "其他窗口已更新进度，本次训练不再保存" : "未连接训练库，本次更改未保存";
        }
      } else if (run) {
        if (!body.progress.done) run.session = saved.session;
        run.acknowledged = saved;
      }
    });
  }
  let speechRate = 1;
  let rateRevision = 0;
  let rateWrite = Promise.resolve();
  function displayRate(rate) {
    speechRate = rate;
    for (const rec of state.elementsById.values()) {
      if (rec.speed) rec.speed.textContent = rate + "×";
    }
  }
  function saveRate(rate, version, id, intent) {
    // The serialized write must not retain the paragraph or its playback observer.
    rateWrite = rateWrite.then(async () => {
      const result = await safeSendMessage({ type: "TC_SPEECH_RATE", rate });
      if (version !== rateRevision || intent !== readerAction || result?.rate === rate) return;
      const status = state.elementsById.get(id)?.readerStatus;
      if (status?.isConnected) status.textContent = "语速仅本页有效";
    });
  }
  async function refreshRate() {
    for (const rec of state.elementsById.values()) rec.refreshPractice?.();
    const version = ++rateRevision;
    await rateWrite;
    const result = await safeSendMessage({ type: "TC_SPEECH_RATE" });
    if (version === rateRevision && rates.includes(result?.rate) && result.rate !== speechRate) {
      displayRate(result.rate);
    }
  }

  let collectionNotice;
  function notifyCollection(message) {
    collectionNotice?.remove();
    const notice = document.createElement("tc-collection-status");
    collectionNotice = notice;
    notice.setAttribute("translate", "no");
    notice.setAttribute("role", "status");
    notice.style.cssText = "position:fixed;bottom:75px;right:20px;z-index:2147483647;background:#172438;color:white;font:14px/1.6 system-ui;padding:10px 15px;border-radius:8px;pointer-events:none";
    notice.textContent = message;
    document.documentElement.append(notice);
    setTimeout(() => notice.remove(), 3200);
  }

  function addReader(rec, translation) {
    if (rec.el.closest("button, a, [role=button]") || !rec.wrap.attachShadow) return;
    if (reader && !rateRevision) {
      refreshRate();
      window.addEventListener("focus", refreshRate);
      window.setInterval(() => {
        if (!document.hidden && document.querySelector('tc-bilingual-block:not([hidden])')) refreshRate();
      }, 4000);
      document.addEventListener("visibilitychange", () => {
        if (!document.hidden) refreshRate();
      });
    }
    const host = document.createElement("span");
    const root = host.attachShadow({ mode: "open" });
    const style = document.createElement("style");
    style.textContent = `
      :host { display:inline-block; max-width:100%; color:inherit; }
      button,output,select { font: 12px/1.6 system-ui; }
      button,output { color:inherit; }
      button { border:0; background:transparent; cursor:pointer; padding:2px 5px; border-radius:5px; }
      button:hover,button:focus-visible { background:color-mix(in srgb,currentColor 14%,transparent); }
      output { margin-inline-start:4px; }
      .panel { display:flex; flex-wrap:wrap; gap:4px; align-items:center; padding:5px 2px; }
      .panel[hidden] { display:none; }
      select { padding:3px; border:1px solid #8888; border-radius:5px; }
    `;
    root.append(style);
    const status = document.createElement("output");
    status.setAttribute("aria-label", "朗读状态");
    let panel, pause, skip, observer;
    let reportVersion = 0;
    const report = (message, phase) => {
      ++reportVersion;
      status.textContent = message;
      if (pause) {
        pause.hidden = skip.hidden = phase !== "gap" && phase !== "paused";
        pause.textContent = phase === "paused" ? "继续" : "暂停";
      }
      if (phase && !observer) {
        observer = new MutationObserver(() => {
          if (!host.isConnected) reader.stop();
        });
        observer.observe(document, {childList:true, subtree:true});
      } else if (!phase && observer) {
        observer.disconnect();
        observer = null;
      }
    };
    function button(label, action, parent = root) {
      const el = document.createElement("button");
      el.type = "button";
      el.textContent = label;
      el.onclick = e => {
        e.preventDefault();
        e.stopPropagation();
        if (e.isTrusted) {
          ++readerAction;
          action();
        }
      };
      parent.append(el);
      return el;
    }
    const zh = rec.direction === "zh2en";
    function addCollection() {
      const save = button("收藏例句", async () => {
        save.disabled = true;
        const message = await safeSendMessage({ type: "TC_COLLECT", kind: "sentence",
          english: zh ? translation : rec.text, chinese: zh ? rec.text : translation });
        save.disabled = false;
        notifyCollection(message || "收藏未确认，请检查扩展和本机服务");
      });
      save.title = "保存本段原文和译文至本机例句本，不保存网址";
    }
    if (!reader) {
      addCollection();
      rec.wrap.appendChild(host);
      return;
    }
    button("读原文", () => reader.read(rec.text, zh ? "zh-CN" : "en-US", speechRate, report));
    button("读译文", () => reader.read(translation, zh ? "en-US" : "zh-CN", speechRate, report));
    button("停止", () => { reader.stop(); report(""); });
    rec.readerStatus = status;
    rec.speed = button(speechRate + "×", () => {
      reader.stop();
      const rate = rates[(rates.indexOf(speechRate) + 1) % rates.length];
      const version = ++rateRevision;
      displayRate(rate);
      saveRate(rate, version, rec.id, readerAction);
    });
    const toggle = button("跟读", () => {
      if (!panel) buildPractice();
      panel.hidden = !panel.hidden;
      toggle.setAttribute("aria-expanded", String(!panel.hidden));
      if (!panel.hidden) rec.refreshPractice(true);
      if (panel.hidden && observer) reader.stop();
    });
    toggle.setAttribute("aria-expanded", "false");
    addCollection();
    function buildPractice() {
      panel = document.createElement("span");
      panel.className = "panel";
      panel.hidden = true;
      panel.addEventListener("click", e => e.stopPropagation());
      root.append(panel);
      const material = [zh ? "zh-CN" : "en-US", rec.text, translation]
        .map(value => value.trim().replace(/\r\n/g, "\n"));
      let key;
      // Only an explicit open or start may retry a disconnected key lookup.
      function requestKey() {
        key ??= safeSendMessage({ type: "TC_PRACTICE_KEY", material }).then(value => {
          if (typeof value === "string" && /^[0-9a-f]{64}$/.test(value)) return value;
          key = null;
          return null;
        });
        return key;
      }
      const note = document.createElement("output");
      note.setAttribute("aria-label", "训练进度");
      let offset = 0, session;
      function select(key, label, values) {
        const el = document.createElement("select");
        el.setAttribute("aria-label", label);
        for (const [value, name] of values) el.add(new Option(name, value));
        el.value = practicePrefs[key];
        el.onchange = e => {
          if (!e.isTrusted) return;
          if (observer) reader.stop();
          practicePrefs[key] = el.value;
          offset = 0;
          resume.hidden = true;
          const value = key === "order" || el.value === "auto" ? el.value : Number(el.value);
          savePractice({prefs: { [key]: value }}, note);
          rec.refreshPractice();
        };
        panel.append(el);
        return el;
      }
      const order = select("order", "顺序", [["both", "原文 → 译文"], ["reverse", "译文 → 原文"],
        ["source", "只听原文"], ["target", "只听译文"]]);
      const rounds = select("rounds", "轮数", [1, 2, 3, 5].map(n => [n, n + " 轮"]));
      const gap = select("gap", "跟读留白", [["auto", "自动留白"], [0, "不留白"],
        [2, "留白 2 秒"], [4, "留白 4 秒"], [6, "留白 6 秒"]]);
      let currentRun = 0;
      function train(start) {
        const a = { text:rec.text, lang:zh ? "zh-CN" : "en-US", name:"原文" };
        const b = { text:translation, lang:zh ? "en-US" : "zh-CN", name:"译文" };
        const sides = { both:[a,b], reverse:[b,a], source:[a], target:[b] }[order.value];
        const count = Number(rounds.value);
        const rest = gap.value === "auto" ? "auto" : Number(gap.value);
        if (!Array.isArray(sides) || ![1,2,3,5].includes(count) || !["auto",0,2,4,6].includes(rest)) return;
        const runKey = requestKey();
        const selected = order.value;
        const generation = pageGeneration;
        const runId = ++currentRun;
        const run = {
          session: start ? session : undefined,
          isCurrent: () => generation === pageGeneration && runId === currentRun && host.isConnected,
        };
        resume.hidden = true;
        reader.play(sides, speechRate, async (message, phase, finished) => {
          if (!finished) {
            report(message, phase);
            if (!phase) rec.refreshPractice();
            return;
          }
          if (!run.isCurrent()) return;
          report("播放结束 · 正在确认训练进度");
          const version = reportVersion;
          await practiceWrites;
          if (version !== reportVersion || !run.isCurrent()) return;
          // A lost acknowledgement is ambiguous. Read once without replaying the write.
          const refreshed = await rec.refreshPractice();
          if (version !== reportVersion || !run.isCurrent()) return;
          // Readback may already show another window's restart. Keep its resume
          // position while honoring a direct acknowledgement of this run.
          const confirmed = [run.acknowledged, refreshed?.data].some(saved =>
            saved && run.session !== undefined && saved.session === run.session &&
            saved.progress?.order === selected && saved.progress.rounds === count &&
            saved.progress.done === sides.length * count);
          report(confirmed ? message : "播放结束 · 训练进度未确认，请核对续练位置");
        }, count, rest, start, done => {
          if (run.blocked || !run.isCurrent() || (start && done === start)) return;
          if (done > start) run.completedSide = true;
          note.textContent = `已练 ${done}/${sides.length * count} 项`;
          const progress = { order: selected, rounds: count, done };
          savePractice(runKey.then(key => ({key, progress})), note, run);
        });
      }
      button("开始训练", () => train(0), panel);
      const resume = button("继续训练", async () => {
        if (!offset) return;
        const intent = readerAction;
        const previous = { offset, session, order: order.value, rounds: rounds.value };
        const checked = await rec.refreshPractice();
        if (intent !== readerAction || checked?.version !== revision || !offset || panel.hidden || observer || !host.isConnected) return;
        if (previous.session !== session || previous.offset !== offset ||
            previous.order !== order.value || previous.rounds !== rounds.value) {
          note.textContent += " · 进度已更新，请确认后继续";
          return;
        }
        train(offset);
      }, panel);
      resume.hidden = true;
      pause = button("暂停", reader.pauseGap, panel);
      skip = button("跳过", reader.skip, panel);
      pause.hidden = skip.hidden = true;
      panel.append(note);
      let revision = 0;
      rec.refreshPractice = async (open = false) => {
        if (panel.hidden || observer || !host.isConnected) return;
        const version = ++revision;
        const latest = practiceRevision;
        const lookup = open ? requestKey() : key;
        await practiceWrites;
        const id = await lookup;
        if (latest !== practiceRevision || version !== revision || observer || panel.hidden || !host.isConnected) return;
        const data = id && await safeSendMessage({type:"TC_PRACTICE", body:{ key: id }});
        if (latest !== practiceRevision || version !== revision || observer || panel.hidden || !host.isConnected) return;
        if (!data?.prefs) {
          note.textContent = "本机训练记录暂不可用";
          return;
        }
        session = data.session;
        for (const [name, field] of Object.entries({order, rounds, gap})) {
          if (unsavedPrefs.has(name) && data.prefs[name] !== unsavedPrefs.get(name)) {
            field.value = String(unsavedPrefs.get(name));
            continue;
          }
          unsavedPrefs.delete(name);
          if (data.prefs[name] != null) field.value = practicePrefs[name] = String(data.prefs[name]);
        }
        const p = data.progress;
        const total = Number(rounds.value) * (["both","reverse"].includes(order.value) ? 2 : 1);
        const done = p && p.order === order.value && p.rounds === Number(rounds.value) ? p.done : 0;
        offset = done < total ? done : 0;
        resume.hidden = !offset;
        note.textContent = done ? (done === total ? "上次训练已完成" : `已练 ${done}/${total} 项`) : "";
        if (unsavedPrefs.size) note.textContent += " 训练设置未保存";
        return { version, data };
      };
    }
    root.append(status);
    rec.wrap.appendChild(host);
  }

  function safeSendMessage(payload) {
    try {
      const res = chrome.runtime.sendMessage(payload);
      if (res && typeof res.catch === "function") {
        return res.catch(() => null);
      }
      return Promise.resolve(res || null);
    } catch {
      return Promise.resolve(null);
    }
  }

  const MAX_CONCURRENT_PORTS = 1;
  const MAX_WAVE_ITEMS = 15;
  const MAX_WAVE_CHARS = 3800;

  const state = {
    active: false, // whether bilingual page translation is currently turned on
    autoStartCancelled: false,
    roundItems: 0,
    roundChars: 0,
    paused: false,
    moreBtn: null,
    settings: {
      port: 18765,
      direction: "auto",
      displayMode: "bilingual", // "bilingual" | "target-only"
      stylePreset: "accent", // "accent" | "underline" | "subtle" | "plain"
      autoHosts: [],
    },
    resolvedDirection: "en2zh",
    nextId: 1,
    elementsById: new Map(), // id -> { id, el, text, wrap, status, direction }
    idByElement: new WeakMap(),
    pageMemCache: new Map(), // `${dir}::${text}` -> translated string
    queuedIds: new Set(),
    inFlightIds: new Set(),
    activePorts: new Set(),
    flushTimer: null,
    scrollPruneTimer: null,
    intersectionObserver: null,
    mutationObserver: null,
    hoverEl: null,
    pillEl: null,
    pillDismissed: false,
    lastError: "",
  };

  function getStats() {
    let total = 0;
    let done = 0;
    let loading = 0;
    let errored = 0;
    state.elementsById.forEach((rec) => {
      if (!rec.el.isConnected) return;
      total += 1;
      if (rec.status === "done") done += 1;
      else if (rec.status === "loading" || rec.status === "queued") loading += 1;
      else if (rec.status === "error") errored += 1;
    });
    return {
      active: state.active,
      displayMode: state.settings.displayMode,
      stylePreset: state.settings.stylePreset,
      direction: state.settings.direction,
      resolvedDirection: state.resolvedDirection,
      host: window.location.hostname.toLowerCase(),
      total,
      done,
      loading,
      errored,
      lastError: state.lastError,
    };
  }

  function ensureFloatingPill() {
    if (state.pillEl && state.pillEl.isConnected) return state.pillEl;
    const pill = document.createElement("tc-floating-pill");
    pill.className = "tc-pill";
    pill.setAttribute("translate", "no");
    pill.hidden = true;

    const dot = document.createElement("span");
    dot.className = "tc-pill-dot";
    dot.setAttribute("aria-hidden", "true");

    const text = document.createElement("span");
    text.className = "tc-pill-text";

    const modeBtn = document.createElement("button");
    modeBtn.type = "button";
    modeBtn.className = "tc-pill-btn";
    modeBtn.addEventListener("click", () => toggleDisplayMode());

    const toggleBtn = document.createElement("button");
    toggleBtn.type = "button";
    toggleBtn.className = "tc-pill-btn";
    toggleBtn.addEventListener("click", () => togglePageTranslation());

    const closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "tc-pill-close";
    closeBtn.setAttribute("aria-label", "隐藏状态浮标");
    closeBtn.title = "隐藏状态浮标";
    closeBtn.innerHTML =
      '<svg width="11" height="11" viewBox="0 0 12 12" fill="none" aria-hidden="true"><path d="M2.5 2.5 9.5 9.5M9.5 2.5 2.5 9.5" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>';
    closeBtn.addEventListener("click", () => {
      state.pillDismissed = true;
      pill.hidden = true;
    });

    const more = document.createElement("button");
    more.type = "button";
    more.className = "tc-pill-btn";
    more.textContent = "继续翻译";
    more.title = "继续翻译当前视口附近的内容，每轮最多 15 段或 3800 字符";
    more.addEventListener("click", () => {
      if (!state.active || !state.paused) return;
      resetRound();
      scanAndObserve(pickContentRoot(document), true);
    });
    state.moreBtn = more;
    pill.append(dot, text, modeBtn, toggleBtn, more, closeBtn);
    (document.body || document.documentElement).appendChild(pill);
    state.pillEl = pill;
    return pill;
  }

  function updateFloatingPill() {
    const pill = ensureFloatingPill();
    if (!state.active || state.pillDismissed) {
      pill.hidden = true;
      return;
    }

    const stats = getStats();
    const dot = pill.querySelector(".tc-pill-dot");
    const text = pill.querySelector(".tc-pill-text");
    const modeBtn = pill.querySelectorAll(".tc-pill-btn")[0];
    const toggleBtn = pill.querySelectorAll(".tc-pill-btn")[1];

    pill.hidden = false;
    state.moreBtn.hidden = !state.paused;
    const isBusy = stats.loading > 0 && !state.lastError;
    if (isBusy) {
      pill.classList.add("is-busy");
    } else {
      pill.classList.remove("is-busy");
    }
    if (pill.style && typeof pill.style.setProperty === "function") {
      const pct = stats.total > 0 ? Math.min(100, Math.round((stats.done / stats.total) * 100)) : 0;
      pill.style.setProperty("--tc-progress", `${pct}%`);
    }
    if (state.lastError) {
      dot.className = "tc-pill-dot is-error";
      text.textContent = `翻译中断 · 已译 ${stats.done} 段`;
    } else if (stats.loading > 0) {
      dot.className = "tc-pill-dot";
      text.textContent = `双语翻译中 ${stats.done}/${stats.total}`;
    } else if (state.paused) {
      dot.className = "tc-pill-dot is-done";
      text.textContent = `已暂停 · 已译 ${stats.done} 段`;
    } else if (stats.total === 0) {
      dot.className = "tc-pill-dot is-done";
      text.textContent = "未发现需译段落（可在弹窗切方向）";
    } else {
      dot.className = "tc-pill-dot is-done";
      text.textContent =
        stats.displayMode === "target-only"
          ? `仅译文 (${stats.done})`
          : `双语对照 (${stats.done})`;
    }
    modeBtn.textContent = stats.displayMode === "target-only" ? "双语" : "仅译文";
    toggleBtn.textContent = "还原";
  }

  function applyElementPresentation(rec) {
    if (!rec || !rec.el) return;
    if (!state.active && !rec.singlePinned) {
      rec.el.setAttribute("data-tc-mode", "original");
      return;
    }
    if (rec.status === "done" && !rec.sourceObserver) {
      if (!currentRecord(rec)) return;
      // Site edits can leave the original hidden in target-only mode.
      // Retire the translation without enqueueing the replacement text.
      rec.sourceObserver = new MutationObserver(() => {
        if (!currentRecord(rec)) updateFloatingPill();
      });
      rec.sourceObserver.observe(rec.el, { childList: true, characterData: true, subtree: true });
    }
    const mode = state.settings.displayMode === "target-only" ? "target-only" : "bilingual";
    rec.el.setAttribute("data-tc-mode", mode);
    if (rec.wrap) {
      rec.wrap.classList.remove(
        "tc-style-accent",
        "tc-style-underline",
        "tc-style-subtle",
        "tc-style-plain"
      );
      rec.wrap.classList.add(`tc-style-${state.settings.stylePreset || "accent"}`);
    }
  }

  function applyPresentationAll() {
    state.elementsById.forEach((rec) => {
      if (rec.el.isConnected) applyElementPresentation(rec);
    });
    updateFloatingPill();
  }

  function ensureRecord(el, text, singlePinned = false, direction = state.resolvedDirection) {
    let id = state.idByElement.get(el);
    if (id && state.elementsById.has(id)) {
      const existing = state.elementsById.get(id);
      if (existing.direction !== direction) retireRecord(existing);
      else if (currentRecord(existing)) {
        if (singlePinned) existing.singlePinned = true;
        return existing;
      }
    }

    id = String(state.nextId++);
    const cs = window.getComputedStyle(el);
    let isRowFlex = false;
    if (cs) {
      el.style.setProperty("--tc-orig-font-size", cs.fontSize || "16px");
      el.style.setProperty(
        "--tc-orig-line-height",
        cs.lineHeight && cs.lineHeight !== "normal" ? cs.lineHeight : "1.65"
      );
      isRowFlex =
        (cs.display === "flex" || cs.display === "inline-flex") &&
        (!cs.flexDirection || cs.flexDirection.startsWith("row"));
      if (isRowFlex) {
        el.classList.add("tc-host-flex-wrap");
      }
    }

    const wrap = document.createElement("tc-bilingual-block");
    const isCompact = text.length <= 32;
    wrap.className = `tc-tx-wrap tc-style-${state.settings.stylePreset || "accent"}${
      isCompact ? " tc-tx-compact" : ""
    }${isRowFlex ? " tc-tx-flex-line" : ""}`;
    wrap.setAttribute("translate", "no");
    wrap.dataset.tcId = id;
    el.appendChild(wrap);

    const rec = {
      id,
      el,
      text,
      wrap,
      status: "idle", // "idle" | "queued" | "loading" | "done" | "error"
      singlePinned,
      direction,
    };
    state.idByElement.set(el, id);
    state.elementsById.set(id, rec);
    applyElementPresentation(rec);
    return rec;
  }

  function retireRecord(rec) {
    if (state.elementsById.get(rec.id) !== rec) return;
    rec.status = "retired";
    rec.sourceObserver?.disconnect();
    state.queuedIds.delete(rec.id);
    state.inFlightIds.delete(rec.id);
    state.elementsById.delete(rec.id);
    state.idByElement.delete(rec.el);
    state.intersectionObserver?.unobserve(rec.el);
    rec.wrap.onclick = null;
    rec.wrap.remove();
    rec.el.removeAttribute("data-tc-translated");
    rec.el.removeAttribute("data-tc-mode");
  }

  function pruneDetachedRecords() {
    // Check final connectivity so same-batch moves retain their translation.
    if (state.hoverEl && !state.hoverEl.isConnected) state.hoverEl = null;
    const previousSize = state.elementsById.size;
    for (const rec of state.elementsById.values()) {
      if (!rec.el.isConnected) retireRecord(rec);
    }
    return previousSize !== state.elementsById.size;
  }

  function currentRecord(rec) {
    if (!rec || state.elementsById.get(rec.id) !== rec) return false;
    if (rec.el.isConnected && rec.wrap.parentNode === rec.el &&
        !isElementForbidden(rec.el) && extractBlockText(rec.el) === rec.text) return true;
    retireRecord(rec);
    return false;
  }

  // Match the backend's default entry budget on long-lived, changing pages.
  const MAX_PAGE_CACHE_ENTRIES = 256;

  function completeRecord(rec, translation) {
    if (!currentRecord(rec)) return;
    rec.status = "done";
    rec.wrap.classList.remove("tc-is-loading", "tc-is-streaming", "tc-is-error");
    renderInlineCodeSafe(rec.wrap, translation, document);
    addReader(rec, translation);
    rec.el.setAttribute("data-tc-translated", "1");
    applyElementPresentation(rec);
    // Cache hits also complete here. Move them to the most recent end.
    const key = `${rec.direction || state.resolvedDirection}::${rec.text}`;
    const cache = state.pageMemCache;
    cache.delete(key);
    cache.set(key, translation);
    if (cache.size > MAX_PAGE_CACHE_ENTRIES) cache.delete(cache.keys().next().value);
  }

  function resetRound() {
    state.roundItems = 0;
    state.roundChars = 0;
    state.paused = false;
  }

  function queueRecord(rec) {
    if (!currentRecord(rec) || rec.status === "done" || rec.status === "loading" || rec.status === "queued") {
      return;
    }
    const memKey = `${rec.direction || state.resolvedDirection}::${rec.text}`;
    if (state.pageMemCache.has(memKey)) {
      completeRecord(rec, state.pageMemCache.get(memKey));
      return true;
    }
    if (state.paused && !rec.singlePinned) return;
    rec.status = "queued";
    rec.wrap.onclick = null;
    rec.wrap.title = "";
    rec.wrap.classList.remove("tc-is-error", "tc-is-streaming");
    rec.wrap.classList.add("tc-is-loading");
    rec.wrap.textContent = "翻译中…";
    state.queuedIds.add(rec.id);
    return true;
  }

  function enqueueRecord(rec, immediate = false) {
    if (!queueRecord(rec)) return;
    updateFloatingPill();
    if (rec.status === "queued") scheduleFlush(immediate ? 0 : 35);
  }

  function scheduleFlush(delayMs = 35) {
    if (state.activePorts.size >= MAX_CONCURRENT_PORTS) return;
    if (delayMs <= 0) {
      if (state.flushTimer) {
        clearTimeout(state.flushTimer);
        state.flushTimer = null;
      }
      flushNextBatch();
      return;
    }
    if (state.flushTimer) return;
    state.flushTimer = setTimeout(() => {
      state.flushTimer = null;
      flushNextBatch();
    }, delayMs);
  }

  function viewportPriorityScore(el) {
    if (!el || typeof el.getBoundingClientRect !== "function") return 1e9;
    const rect = el.getBoundingClientRect();
    const vh = window.innerHeight || 800;
    const onScreen = rect.bottom >= 0 && rect.top <= vh;
    if (onScreen) {
      // Strictly top-to-bottom reading order for currently visible elements!
      return Math.max(0, rect.top);
    }
    const center = vh / 2;
    return 100000 + Math.abs((rect.top + rect.bottom) / 2 - center);
  }

  function pruneFarQueuedOnScroll() {
    if (!state.active || state.queuedIds.size === 0) return;
    const vh = window.innerHeight || 800;
    state.queuedIds.forEach((id) => {
      const rec = state.elementsById.get(id);
      if (!rec || rec.singlePinned || !rec.el.isConnected) return;
      const rect = rec.el.getBoundingClientRect();
      if (rect.bottom < -1600 || rect.top > vh + 1800) {
        state.queuedIds.delete(id);
        rec.status = "idle";
        rec.wrap.classList.remove("tc-is-loading", "tc-is-streaming");
        rec.wrap.textContent = "";
        if (state.intersectionObserver) {
          state.intersectionObserver.observe(rec.el);
        }
      }
    });
  }

  function flushNextBatch() {
    if (state.activePorts.size >= MAX_CONCURRENT_PORTS || state.queuedIds.size === 0) return;

    const candidates = [];
    state.queuedIds.forEach((id) => {
      const rec = state.elementsById.get(id);
      if (!currentRecord(rec) || (!state.active && !rec.singlePinned)) {
        state.queuedIds.delete(id);
        return;
      }
      const memKey = `${rec.direction || state.resolvedDirection}::${rec.text}`;
      if (state.pageMemCache.has(memKey)) {
        state.queuedIds.delete(id);
        completeRecord(rec, state.pageMemCache.get(memKey));
        return;
      }
      candidates.push(rec);
    });

    if (!candidates.length) {
      updateFloatingPill();
      return;
    }

    // Prioritize visible reading order top-to-bottom, then nearest prefetch blocks
    candidates.sort((a, b) => viewportPriorityScore(a.el) - viewportPriorityScore(b.el));

    // Group identical (direction, text) within this wave so duplicates translate once and fan out
    const waveGroups = new Map(); // `${dir}::${text}` -> { leadRec, members: [rec, ...] }
    const allWaveRecs = [];
    let charBudget = 0;

    for (const rec of candidates) {
      const dir = rec.direction || state.resolvedDirection;
      const key = `${dir}::${rec.text}`;
      if (waveGroups.has(key)) {
        waveGroups.get(key).members.push(rec);
        allWaveRecs.push(rec);
        state.queuedIds.delete(rec.id);
        state.inFlightIds.add(rec.id);
        rec.status = "loading";
        continue;
      }
      if (rec.text.length > MAX_WAVE_CHARS) {
        state.queuedIds.delete(rec.id);
        rec.status = "error";
        rec.wrap.classList.remove("tc-is-loading");
        rec.wrap.textContent = "段落过长，请选中部分文字翻译";
        continue;
      }
      // Count across all scroll and mutation callbacks, including failed requests.
      if (!rec.singlePinned && (state.paused || state.roundItems >= MAX_WAVE_ITEMS ||
          state.roundChars + rec.text.length > MAX_WAVE_CHARS)) {
        state.paused = true;
        state.queuedIds.delete(rec.id);
        rec.status = "idle";
        rec.wrap.classList.remove("tc-is-loading", "tc-is-streaming");
        rec.wrap.textContent = "";
        continue;
      }
      if (waveGroups.size >= MAX_WAVE_ITEMS || charBudget + rec.text.length > MAX_WAVE_CHARS) {
        break;
      }
      if (!rec.singlePinned) {
        state.roundItems++;
        state.roundChars += rec.text.length;
      }
      waveGroups.set(key, { leadRec: rec, dir, text: rec.text, members: [rec] });
      allWaveRecs.push(rec);
      charBudget += rec.text.length;
      state.queuedIds.delete(rec.id);
      state.inFlightIds.add(rec.id);
      rec.status = "loading";
    }

    updateFloatingPill();
    if (!waveGroups.size) return;

    const membersByLeadId = new Map();
    const requestItems = [];
    waveGroups.forEach((grp) => {
      membersByLeadId.set(String(grp.leadRec.id), grp.members);
      requestItems.push({
        id: grp.leadRec.id,
        text: grp.text,
        direction: grp.dir,
      });
    });

    let port;
    try {
      port = chrome.runtime.connect({ name: "tc-batch-stream" });
    } catch {
      markBatchError(allWaveRecs, "扩展上下文已刷新，请重新加载当前网页。");
      return;
    }

    state.activePorts.add(port);
    state.lastError = "";
    updateFloatingPill();

    let closed = false;
    const finishPort = (message = "翻译连接中断，请手动重试未完成的段落") => {
      if (closed || !state.activePorts.has(port)) return;
      closed = true;
      state.activePorts.delete(port);
      const unfinished = allWaveRecs.filter(rec => rec.status === "loading");
      if (unfinished.length) markBatchError(unfinished, message);
      else updateFloatingPill();
      try { port.disconnect(); } catch { /* already disconnected */ }
      if (state.queuedIds.size > 0) scheduleFlush(10);
    };

    port.onMessage.addListener((ev) => {
      if (closed || !state.activePorts.has(port) || !ev || typeof ev.type !== "string") return;
      if (ev.type === "partial" && ev.partial) {
        const members = membersByLeadId.get(String(ev.partial.id)) || [];
        for (const rec of members) {
          if (rec.status !== "loading" || !currentRecord(rec)) continue;
          rec.wrap.classList.remove("tc-is-loading", "tc-is-error");
          rec.wrap.classList.add("tc-is-streaming");
          renderInlineCodeSafe(rec.wrap, ev.partial.text, document);
        }
      } else if (ev.type === "item" && ev.item) {
        const members = membersByLeadId.get(String(ev.item.id)) || [];
        for (const rec of members) {
          if (rec.status !== "loading" || typeof ev.item.translation !== "string" ||
              !ev.item.translation.trim()) continue;
          completeRecord(rec, ev.item.translation);
          state.inFlightIds.delete(rec.id);
        }
        updateFloatingPill();
      } else if (ev.type === "error") {
        finishPort(ev.error || "翻译请求失败");
      } else if (ev.type === "done") {
        finishPort("未收到完整译文，请手动重试未完成的段落");
      }
    });

    port.onDisconnect.addListener(() => finishPort());
    try {
      port.postMessage({
        items: requestItems,
        requestedPort: state.settings.port,
        direction: state.resolvedDirection,
        bypassCache: false,
      });
    } catch {
      finishPort();
    }
  }

  function markBatchError(batch, message) {
    state.lastError = message;
    batch.forEach((rec) => {
      state.inFlightIds.delete(rec.id);
      if (rec.status === "done" || !currentRecord(rec)) return;
      rec.status = "error";
      rec.wrap.classList.remove("tc-is-loading", "tc-is-streaming");
      rec.wrap.classList.add("tc-is-error");
      rec.wrap.textContent = "翻译失败（点击重试）";
      rec.wrap.title = message;
      rec.wrap.onclick = (e) => {
        if (!e.isTrusted || rec.status !== "error" || !currentRecord(rec)) return;
        e.stopPropagation();
        state.lastError = "";
        // Queue the failed copies together before the immediate flush deduplicates them.
        // Single-paragraph mode must never reveal another hidden paragraph.
        for (const copy of state.elementsById.values()) {
          if (copy !== rec && (!state.active || copy.status !== "error" ||
              copy.direction !== rec.direction || copy.text !== rec.text)) continue;
          copy.singlePinned = true;
          copy.wrap.onclick = null;
          copy.wrap.title = "";
          queueRecord(copy);
        }
        updateFloatingPill();
        if (state.queuedIds.size) scheduleFlush(0);
      };
    });
    updateFloatingPill();
  }

  function observeElement(el, text) {
    if (!shouldTranslateText(text, state.resolvedDirection)) return null;
    const rec = ensureRecord(el, text, false);
    applyElementPresentation(rec);
    if (rec.status === "done") return rec;
    const memKey = `${rec.direction}::${rec.text}`;
    if (state.pageMemCache.has(memKey)) {
      completeRecord(rec, state.pageMemCache.get(memKey));
      return rec;
    }
    if (state.intersectionObserver) {
      state.intersectionObserver.observe(el);
    } else {
      enqueueRecord(rec, false);
    }
    return rec;
  }

  function scanAndObserve(root, syncFlushViewport = false) {
    const blocks = collectTranslatableBlocks(root, window);
    if (root === pickContentRoot(document) || root === document.body) {
      state.resolvedDirection = detectPageDirection(blocks, state.settings.direction);
    }
    const vh = window.innerHeight || 800;
    let queuedImmediate = 0;

    for (const item of blocks) {
      const rec = observeElement(item.el, item.text);
      if (syncFlushViewport && rec && rec.status === "idle") {
        const rect = item.el.getBoundingClientRect();
        if (rect.bottom >= -120 && rect.top <= vh + 420) {
          if (state.intersectionObserver) {
            state.intersectionObserver.unobserve(item.el);
          }
          rec.status = "queued";
          rec.wrap.classList.remove("tc-is-error", "tc-is-streaming");
          rec.wrap.classList.add("tc-is-loading");
          rec.wrap.textContent = "翻译中…";
          state.queuedIds.add(rec.id);
          queuedImmediate += 1;
        }
      }
    }

    if (syncFlushViewport && queuedImmediate > 0) {
      flushNextBatch();
    }
    updateFloatingPill();
  }

  function startPageTranslation() {
    pruneDetachedRecords();
    resetRound();
    state.active = true;
    state.pillDismissed = false;
    state.lastError = "";

    if (!state.intersectionObserver) {
      state.intersectionObserver = new IntersectionObserver(
        (entries) => {
          if (!state.active) return;
          for (const entry of entries) {
            if (!entry.isIntersecting) continue;
            const id = state.idByElement.get(entry.target);
            const rec = id ? state.elementsById.get(id) : null;
            if (rec && rec.status === "idle") {
              enqueueRecord(rec, false);
            }
            if (state.intersectionObserver) {
              state.intersectionObserver.unobserve(entry.target);
            }
          }
        },
        { rootMargin: "350px 0px 850px 0px", threshold: 0.01 }
      );
    }

    const root = pickContentRoot(document);
    // Synchronously enqueue & flush visible first-screen paragraphs in 0ms!
    scanAndObserve(root, true);

    if (!state.mutationObserver) {
      state.mutationObserver = new MutationObserver((mutations) => {
        if (!state.active) return;
        const removedElements = mutations.some(m =>
          Array.from(m.removedNodes).some(node => node.nodeType === 1 && !node.isConnected)
        );
        if (removedElements && pruneDetachedRecords()) updateFloatingPill();
        for (const m of mutations) {
          for (const node of m.addedNodes) {
            if (!node || node.nodeType !== 1) continue;
            const tag = (node.tagName || "").toUpperCase();
            if (tag === "TC-BILINGUAL-BLOCK" || tag === "TC-FLOATING-PILL") continue;
            if (!isElementForbidden(node)) {
              const isSemantic = node.matches && node.matches(CANDIDATE_SELECTOR) && !hasTranslatableChildBlock(node);
              const isLeafDiv = (tag === "DIV" || tag === "SECTION") && isLeafInlineBlock(node);
              if (isSemantic || isLeafDiv) {
                const txt = extractBlockText(node);
                if (txt.length >= 2) observeElement(node, txt);
              }
              scanAndObserve(node, false);
            }
          }
        }
      });
      state.mutationObserver.observe(document.body || document.documentElement, {
        childList: true,
        subtree: true,
      });
    }

    applyPresentationAll();
    updateFloatingPill();
  }

  function stopPageTranslation() {
    state.autoStartCancelled = true;
    reader?.stop();
    state.active = false;
    state.queuedIds.clear();
    if (state.flushTimer) {
      clearTimeout(state.flushTimer);
      state.flushTimer = null;
    }
    // Invalidate ownership before disconnect, even for synchronous callbacks.
    const ports = [...state.activePorts];
    state.activePorts.clear();
    state.inFlightIds.clear();
    ports.forEach((p) => {
      try {
        p.disconnect();
      } catch {
        /* ignore */
      }
    });
    if (state.intersectionObserver) {
      state.intersectionObserver.disconnect();
      state.intersectionObserver = null;
    }
    if (state.mutationObserver) {
      state.mutationObserver.disconnect();
      state.mutationObserver = null;
    }
    pruneDetachedRecords();
    // Hide translations non-destructively so toggling back on is instant
    state.elementsById.forEach((rec) => {
      rec.singlePinned = false;
      rec.sourceObserver?.disconnect();
      rec.sourceObserver = null;
      if (rec.status === "queued" || rec.status === "loading") {
        rec.status = "idle";
        rec.wrap.classList.remove("tc-is-loading", "tc-is-streaming");
        rec.wrap.textContent = "";
      }
      if (rec.el.isConnected) {
        rec.el.setAttribute("data-tc-mode", "original");
      }
    });
    updateFloatingPill();
  }

  window.addEventListener("pagehide", () => {
    state.autoStartCancelled = true;
    if (state.active || state.activePorts.size || state.queuedIds.size) stopPageTranslation();
  });

  let lastTogglePageAt = 0;
  let lastToggleModeAt = 0;

  function togglePageTranslation() {
    const now = Date.now();
    if (now - lastTogglePageAt < 280) {
      return getStats();
    }
    lastTogglePageAt = now;
    if (state.active) {
      stopPageTranslation();
    } else {
      startPageTranslation();
    }
    return getStats();
  }

  function toggleDisplayMode() {
    const now = Date.now();
    if (now - lastToggleModeAt < 280) {
      return getStats();
    }
    lastToggleModeAt = now;
    const next = state.settings.displayMode === "bilingual" ? "target-only" : "bilingual";
    state.settings.displayMode = next;
    safeSendMessage({ type: "TC_SAVE_SETTINGS", patch: { displayMode: next } });
    if (!state.active) {
      startPageTranslation();
    } else {
      applyPresentationAll();
    }
    return getStats();
  }

  function findHoverCandidate(targetEl) {
    if (!targetEl || typeof targetEl.closest !== "function") return null;
    const semantic = targetEl.closest(CANDIDATE_SELECTOR);
    if (semantic && !isElementForbidden(semantic) && !hasTranslatableChildBlock(semantic)) {
      return semantic;
    }
    let cur = targetEl.nodeType === 1 ? targetEl : targetEl.parentElement;
    while (cur && cur !== document.body && cur !== document.documentElement) {
      const tag = (cur.tagName || "").toUpperCase();
      if ((tag === "DIV" || tag === "SECTION") && !isElementForbidden(cur) && isLeafInlineBlock(cur)) {
        if (extractBlockText(cur).length >= 2) return cur;
      }
      cur = cur.parentElement;
    }
    return null;
  }

  function translateSingleHoveredBlock(targetEl) {
    if (!state.active) pruneDetachedRecords();
    if (!targetEl.isConnected) return;
    const candidate = findHoverCandidate(targetEl);
    if (!candidate) return;
    const text = extractBlockText(candidate);
    const direction = state.settings.direction === "auto" ? detectTextDirection(text) : state.settings.direction;
    const existingId = state.idByElement.get(candidate);
    if (existingId && state.elementsById.has(existingId)) {
      const rec = state.elementsById.get(existingId);
      if (rec.status === "done" && currentRecord(rec) && rec.direction === direction) {
        const isHidden = candidate.getAttribute("data-tc-mode") === "original";
        if (!isHidden) reader?.stop();
        rec.singlePinned = isHidden;
        if (isHidden) applyElementPresentation(rec);
        else candidate.setAttribute("data-tc-mode", "original");
        return;
      }
    }
    if (text.length < 2) return;
    const rec = ensureRecord(candidate, text, true, direction);
    applyElementPresentation(rec);
    enqueueRecord(rec, true);
  }

  // Hover single-paragraph shortcut: Alt+T & rapid-scroll offscreen pruning
  window.addEventListener(
    "scroll",
    () => {
      if (!state.active || state.scrollPruneTimer) return;
      state.scrollPruneTimer = setTimeout(() => {
        state.scrollPruneTimer = null;
        pruneFarQueuedOnScroll();
      }, 160);
    },
    { passive: true }
  );

  document.addEventListener(
    "mousemove",
    (e) => {
      state.hoverEl = e.target;
    },
    { passive: true }
  );

  function isEditableTarget(el) {
    if (!el || el.nodeType !== 1) return false;
    const tag = (el.tagName || "").toUpperCase();
    return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || Boolean(el.isContentEditable);
  }

  // Direct capture-phase page shortcuts (works even if browser commands table has conflicts!)
  // Alt+A: toggle full page bilingual translation
  // Alt+S: toggle bilingual / target-only mode
  // Alt+T: translate single hovered paragraph
  window.addEventListener(
    "keydown",
    (e) => {
      if (!e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
      if (isEditableTarget(e.target) || isEditableTarget(document.activeElement)) return;
      const code = e.code || "";
      const key = (e.key || "").toLowerCase();
      if (code === "KeyA" || key === "a") {
        e.preventDefault();
        e.stopPropagation();
        togglePageTranslation();
      } else if (code === "KeyS" || key === "s") {
        e.preventDefault();
        e.stopPropagation();
        toggleDisplayMode();
      } else if (code === "KeyT" || key === "t") {
        if (state.hoverEl) {
          e.preventDefault();
          e.stopPropagation();
          translateSingleHoveredBlock(state.hoverEl);
        }
      }
    },
    true
  );

  chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
    if (!msg || typeof msg.type !== "string") return false;
    if (msg.type === "TC_COLLECTION_STATUS") {
      notifyCollection(msg.message);
      sendResponse({ ok: true });
      return false;
    }
    if (msg.type === "TC_GET_PAGE_STATE") {
      sendResponse(getStats());
      return false;
    }
    if (msg.type === "TC_TOGGLE_PAGE") {
      sendResponse(togglePageTranslation());
      return false;
    }
    if (msg.type === "TC_START_PAGE") {
      if (!state.active) startPageTranslation();
      sendResponse(getStats());
      return false;
    }
    if (msg.type === "TC_STOP_PAGE") {
      stopPageTranslation();
      sendResponse(getStats());
      return false;
    }
    if (msg.type === "TC_TOGGLE_MODE") {
      sendResponse(toggleDisplayMode());
      return false;
    }
    if (msg.type === "TC_SETTINGS_UPDATED" && msg.settings) {
      const prevDir = state.settings.direction;
      const prevPort = state.settings.port;
      state.settings = { ...state.settings, ...msg.settings };
      const moved = prevPort !== state.settings.port;
      if (moved || (prevDir !== state.settings.direction && (state.active || state.elementsById.size))) {
        // A pinned paragraph can be streaming even when page translation is off.
        // A different backend needs a fresh user action before receiving page text.
        const restartPage = state.active && !moved;
        stopPageTranslation();
        state.elementsById.forEach(retireRecord);
        state.pageMemCache.clear();
        if (restartPage) startPageTranslation();
      } else {
        applyPresentationAll();
      }
      sendResponse(getStats());
      return false;
    }
    return false;
  });

  // Boot: load user settings & check domain auto-translate whitelist
  safeSendMessage({ type: "TC_GET_SETTINGS" }).then((resp) => {
    if (!resp || !resp.ok || !resp.settings) return;
    state.settings = { ...state.settings, ...resp.settings };
    const host = window.location.hostname.toLowerCase();
    if (!state.autoStartCancelled && !state.active && host && Array.isArray(state.settings.autoHosts) && state.settings.autoHosts.includes(host)) {
      startPageTranslation();
    }
  });
})();
