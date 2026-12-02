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
    '[data-testid="tweetText"]',
    '[data-testid="post-title"]',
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
    if (cjk === 0 && latinWords === 1 && stripped.length < 4) return false;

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
    if (typeof el.getBoundingClientRect === "function") {
      const rect = el.getBoundingClientRect();
      if (rect.width === 0 && rect.height === 0) return false;
    }
    return true;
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
    const preferred = [
      "article",
      "main",
      '[role="main"]',
      ".markdown-body",
      ".post-content",
      ".article-content",
      ".entry-content",
    ];
    for (const sel of preferred) {
      const found = doc.querySelector ? doc.querySelector(sel) : null;
      if (found && (found.textContent || "").trim().length >= 120) {
        return found;
      }
    }
    return doc.body || doc.documentElement;
  }

  function collectTranslatableBlocks(root, win) {
    if (!root || typeof root.querySelectorAll !== "function") return [];
    const nodes = root.querySelectorAll(CANDIDATE_SELECTOR);
    const out = [];
    for (let i = 0; i < nodes.length; i += 1) {
      const el = nodes[i];
      if (isElementForbidden(el)) continue;
      if (!isElementVisible(el, win)) continue;
      if (hasTranslatableChildBlock(el)) continue;
      const text = extractBlockText(el);
      if (text.length < 2) continue;
      out.push({ el, text });
    }
    return out;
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
  if (typeof module !== "undefined" && module.exports) {
    module.exports = {
      detectTextDirection,
      shouldTranslateText,
      extractBlockText,
      collectTranslatableBlocks,
      detectPageDirection,
      renderInlineCodeSafe,
    };
    return;
  }

  // Guard against double injection in the browser
  if (window.__translateCraftExtensionLoaded) return;
  window.__translateCraftExtensionLoaded = true;

  const state = {
    active: false, // whether bilingual page translation is currently turned on
    settings: {
      port: 18765,
      direction: "auto",
      displayMode: "bilingual", // "bilingual" | "target-only"
      stylePreset: "accent", // "accent" | "underline" | "subtle" | "plain"
      autoHosts: [],
    },
    resolvedDirection: "en2zh",
    nextId: 1,
    elementsById: new Map(), // id -> { id, el, text, wrap, status }
    idByElement: new WeakMap(),
    queuedIds: new Set(),
    inFlightIds: new Set(),
    activePort: null,
    flushTimer: null,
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

    pill.append(dot, text, modeBtn, toggleBtn, closeBtn);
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
    if (state.lastError) {
      dot.className = "tc-pill-dot is-error";
      text.textContent = "守护进程未连接";
    } else if (stats.loading > 0) {
      dot.className = "tc-pill-dot";
      text.textContent = `双语翻译中 ${stats.done}/${stats.total}`;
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

  function ensureRecord(el, text, singlePinned = false) {
    let id = state.idByElement.get(el);
    if (id && state.elementsById.has(id)) {
      const existing = state.elementsById.get(id);
      if (singlePinned) existing.singlePinned = true;
      return existing;
    }

    id = String(state.nextId++);
    const cs = window.getComputedStyle(el);
    if (cs) {
      el.style.setProperty("--tc-orig-font-size", cs.fontSize || "16px");
      el.style.setProperty(
        "--tc-orig-line-height",
        cs.lineHeight && cs.lineHeight !== "normal" ? cs.lineHeight : "1.65"
      );
    }

    const wrap = document.createElement("tc-bilingual-block");
    wrap.className = `tc-tx-wrap tc-style-${state.settings.stylePreset || "accent"}`;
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
      direction: state.resolvedDirection,
    };
    state.idByElement.set(el, id);
    state.elementsById.set(id, rec);
    applyElementPresentation(rec);
    return rec;
  }

  function enqueueRecord(rec, priority = false) {
    if (!rec || rec.status === "done" || rec.status === "loading" || rec.status === "queued") {
      return;
    }
    rec.status = "queued";
    rec.wrap.classList.remove("tc-is-error");
    rec.wrap.classList.add("tc-is-loading");
    rec.wrap.textContent = "翻译中…";
    state.queuedIds.add(rec.id);
    updateFloatingPill();
    scheduleFlush(priority ? 20 : 120);
  }

  function scheduleFlush(delayMs = 120) {
    if (state.activePort) return;
    if (state.flushTimer) clearTimeout(state.flushTimer);
    state.flushTimer = setTimeout(() => {
      state.flushTimer = null;
      flushNextBatch();
    }, delayMs);
  }

  function distanceToViewportCenter(el) {
    if (!el || typeof el.getBoundingClientRect !== "function") return 1e9;
    const rect = el.getBoundingClientRect();
    const vh = window.innerHeight || 800;
    const center = vh / 2;
    return Math.abs((rect.top + rect.bottom) / 2 - center);
  }

  function flushNextBatch() {
    if (state.activePort || state.queuedIds.size === 0) return;

    const candidates = [];
    state.queuedIds.forEach((id) => {
      const rec = state.elementsById.get(id);
      if (rec && rec.el.isConnected && (state.active || rec.singlePinned)) {
        candidates.push(rec);
      } else {
        state.queuedIds.delete(id);
      }
    });

    if (!candidates.length) {
      updateFloatingPill();
      return;
    }

    // Prioritize blocks closest to the user's current viewport center
    candidates.sort((a, b) => distanceToViewportCenter(a.el) - distanceToViewportCenter(b.el));

    const batch = [];
    let charBudget = 0;
    for (const rec of candidates) {
      if (batch.length >= 8 || (batch.length > 0 && charBudget + rec.text.length > 2600)) {
        break;
      }
      batch.push(rec);
      charBudget += rec.text.length;
      state.queuedIds.delete(rec.id);
      state.inFlightIds.add(rec.id);
      rec.status = "loading";
    }

    if (!batch.length) return;

    let port;
    try {
      port = chrome.runtime.connect({ name: "tc-batch-stream" });
    } catch (err) {
      markBatchError(batch, "扩展上下文已刷新，请重新加载当前网页。");
      return;
    }

    state.activePort = port;
    state.lastError = "";
    updateFloatingPill();

    const finishPort = () => {
      if (state.activePort === port) {
        state.activePort = null;
      }
      batch.forEach((rec) => {
        state.inFlightIds.delete(rec.id);
        if (rec.status === "loading") {
          rec.status = "idle";
        }
      });
      updateFloatingPill();
      if (state.queuedIds.size > 0) {
        scheduleFlush(40);
      }
    };

    port.onMessage.addListener((ev) => {
      if (!ev || typeof ev.type !== "string") return;
      if (ev.type === "item" && ev.item) {
        const rec = state.elementsById.get(String(ev.item.id));
        if (rec && rec.el.isConnected) {
          rec.status = "done";
          rec.wrap.classList.remove("tc-is-loading", "tc-is-error");
          renderInlineCodeSafe(rec.wrap, ev.item.translation, document);
          rec.el.setAttribute("data-tc-translated", "1");
          applyElementPresentation(rec);
        }
        state.inFlightIds.delete(String(ev.item.id));
        updateFloatingPill();
      } else if (ev.type === "error") {
        markBatchError(batch, ev.error || "翻译请求失败");
        try {
          port.disconnect();
        } catch {
          /* ignore */
        }
        finishPort();
      } else if (ev.type === "done") {
        try {
          port.disconnect();
        } catch {
          /* ignore */
        }
        finishPort();
      }
    });

    port.onDisconnect.addListener(() => {
      finishPort();
    });

    port.postMessage({
      items: batch.map((rec) => ({
        id: rec.id,
        text: rec.text,
        direction: rec.direction || state.resolvedDirection,
      })),
      direction: state.resolvedDirection,
      bypassCache: false,
    });
  }

  function markBatchError(batch, message) {
    state.lastError = message;
    batch.forEach((rec) => {
      if (rec.status === "done") return;
      rec.status = "error";
      rec.wrap.classList.remove("tc-is-loading");
      rec.wrap.classList.add("tc-is-error");
      rec.wrap.textContent = "翻译失败（点击重试）";
      rec.wrap.title = message;
      rec.wrap.onclick = (e) => {
        e.stopPropagation();
        rec.wrap.onclick = null;
        state.lastError = "";
        enqueueRecord(rec, true);
      };
    });
    updateFloatingPill();
  }

  function observeElement(el, text) {
    if (!shouldTranslateText(text, state.resolvedDirection)) return;
    const rec = ensureRecord(el, text, false);
    rec.direction = state.resolvedDirection;
    applyElementPresentation(rec);
    if (rec.status === "done") return;
    if (state.intersectionObserver) {
      state.intersectionObserver.observe(el);
    } else {
      enqueueRecord(rec, false);
    }
  }

  function scanAndObserve(root) {
    const blocks = collectTranslatableBlocks(root, window);
    if (root === pickContentRoot(document) || root === document.body) {
      state.resolvedDirection = detectPageDirection(blocks, state.settings.direction);
    }
    for (const item of blocks) {
      observeElement(item.el, item.text);
    }
    updateFloatingPill();
  }

  function startPageTranslation() {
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
        { rootMargin: "450px 0px 750px 0px", threshold: 0.01 }
      );
    }

    const root = pickContentRoot(document);
    scanAndObserve(root);

    if (!state.mutationObserver) {
      state.mutationObserver = new MutationObserver((mutations) => {
        if (!state.active) return;
        for (const m of mutations) {
          for (const node of m.addedNodes) {
            if (!node || node.nodeType !== 1) continue;
            const tag = (node.tagName || "").toUpperCase();
            if (tag === "TC-BILINGUAL-BLOCK" || tag === "TC-FLOATING-PILL") continue;
            if (!isElementForbidden(node)) {
              if (node.matches && node.matches(CANDIDATE_SELECTOR) && !hasTranslatableChildBlock(node)) {
                const txt = extractBlockText(node);
                if (txt.length >= 2) observeElement(node, txt);
              }
              scanAndObserve(node);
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
    state.active = false;
    state.queuedIds.clear();
    if (state.flushTimer) {
      clearTimeout(state.flushTimer);
      state.flushTimer = null;
    }
    if (state.activePort) {
      try {
        state.activePort.disconnect();
      } catch {
        /* ignore */
      }
      state.activePort = null;
    }
    if (state.intersectionObserver) {
      state.intersectionObserver.disconnect();
      state.intersectionObserver = null;
    }
    if (state.mutationObserver) {
      state.mutationObserver.disconnect();
      state.mutationObserver = null;
    }
    // Hide translations non-destructively so toggling back on is instant
    state.elementsById.forEach((rec) => {
      rec.singlePinned = false;
      if (rec.status === "queued" || rec.status === "loading") {
        rec.status = "idle";
        rec.wrap.classList.remove("tc-is-loading");
        rec.wrap.textContent = "";
      }
      if (rec.el.isConnected) {
        rec.el.setAttribute("data-tc-mode", "original");
      }
    });
    updateFloatingPill();
  }

  function togglePageTranslation() {
    if (state.active) {
      stopPageTranslation();
    } else {
      startPageTranslation();
    }
    return getStats();
  }

  function toggleDisplayMode() {
    const next = state.settings.displayMode === "bilingual" ? "target-only" : "bilingual";
    state.settings.displayMode = next;
    chrome.runtime.sendMessage({ type: "TC_SAVE_SETTINGS", patch: { displayMode: next } }).catch(() => {});
    if (!state.active) {
      startPageTranslation();
    } else {
      applyPresentationAll();
    }
    return getStats();
  }

  function translateSingleHoveredBlock(targetEl) {
    if (!targetEl || typeof targetEl.closest !== "function") return;
    const candidate = targetEl.closest(CANDIDATE_SELECTOR);
    if (!candidate || isElementForbidden(candidate) || hasTranslatableChildBlock(candidate)) {
      return;
    }
    const existingId = state.idByElement.get(candidate);
    if (existingId && state.elementsById.has(existingId)) {
      const rec = state.elementsById.get(existingId);
      if (rec.status === "done") {
        const isHidden = candidate.getAttribute("data-tc-mode") === "original";
        rec.singlePinned = isHidden;
        candidate.setAttribute(
          "data-tc-mode",
          isHidden ? state.settings.displayMode : "original"
        );
        return;
      }
    }
    const text = extractBlockText(candidate);
    if (text.length < 2) return;
    const rec = ensureRecord(candidate, text, true);
    rec.direction =
      state.settings.direction === "auto"
        ? detectTextDirection(text)
        : state.settings.direction;
    applyElementPresentation(rec);
    enqueueRecord(rec, true);
  }

  // Hover single-paragraph shortcut: Alt+T
  document.addEventListener(
    "mousemove",
    (e) => {
      state.hoverEl = e.target;
    },
    { passive: true }
  );

  document.addEventListener("keydown", (e) => {
    if (e.altKey && !e.ctrlKey && !e.metaKey && !e.shiftKey && (e.key === "t" || e.key === "T")) {
      const activeTag = (document.activeElement && document.activeElement.tagName || "").toUpperCase();
      if (activeTag === "INPUT" || activeTag === "TEXTAREA") return;
      if (state.hoverEl) {
        e.preventDefault();
        translateSingleHoveredBlock(state.hoverEl);
      }
    }
  });

  chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
    if (!msg || typeof msg.type !== "string") return false;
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
      state.settings = { ...state.settings, ...msg.settings };
      if (state.active && prevDir !== state.settings.direction) {
        // Direction changed while active: clear cached DOM states & re-translate
        stopPageTranslation();
        state.elementsById.forEach((rec) => {
          if (rec.wrap && rec.wrap.parentNode) rec.wrap.remove();
          rec.el.removeAttribute("data-tc-translated");
          rec.el.removeAttribute("data-tc-mode");
        });
        state.elementsById.clear();
        state.idByElement = new WeakMap();
        startPageTranslation();
      } else {
        applyPresentationAll();
      }
      sendResponse(getStats());
      return false;
    }
    return false;
  });

  // Boot: load user settings & check domain auto-translate whitelist
  chrome.runtime
    .sendMessage({ type: "TC_GET_SETTINGS" })
    .then((resp) => {
      if (!resp || !resp.ok || !resp.settings) return;
      state.settings = { ...state.settings, ...resp.settings };
      const host = window.location.hostname.toLowerCase();
      if (host && Array.isArray(state.settings.autoHosts) && state.settings.autoHosts.includes(host)) {
        startPageTranslation();
      }
    })
    .catch(() => {});
})();
