(() => {
  "use strict";

  const MD = window.TranslateCraftMarkdown;

  const SAMPLE_MARKDOWN = [
    "## 并发幂等设计指南",
    "",
    "> [!NOTE]",
    "> 所有写操作接口都应结合 `sessionToken` 实施**幂等保护**，避免网络重试引发竞态条件。",
    "",
    "### 核心检查清单",
    "- [x] 为 `POST /api/orders` 接入幂等键校验",
    "- [ ] 补充超时重试后的**兜底**回滚日志（详见 [接口规范](https://example.com/docs/idempotency)）",
    "",
    "| 阶段 | 策略 | 预期耗时 |",
    "| :--- | :---: | ---: |",
    "| 1 档直译 | 预热常驻流 | `~1.7s` |",
    "| 缓存命中 | 本地 LRU | `0ms` |",
    "",
    "```python",
    "def acquire_idempotent_lock(session_token: str) -> bool:",
    "    return lock_store.set_nx(f\"lock:{session_token}\", ttl=30)",
    "```",
  ].join("\n");

  const state = {
    gear: 1,
    direction: "auto", // "auto" | "zh2en" | "en2zh"
    lockedForText: "",
    effectiveDirection: "zh2en",
    outputView: "render", // "render" | "raw"
    sourcePreview: false,
    lastResult: null,
    lastStreamRaw: "",
    glossary: { terms: {}, do_not_translate: [] },
    abortController: null,
    models: { g1: "gemini-4-hydrogen-low", g2: "gemini-4-carbon-high" },
  };

  const els = {
    gear1Btn: document.getElementById("gear1-btn"),
    gear2Btn: document.getElementById("gear2-btn"),
    statusGlyph: document.getElementById("status-glyph"),
    statusText: document.getElementById("status-text"),
    rewarmBtn: document.getElementById("rewarm-btn"),
    sourceSheet: document.getElementById("source-sheet"),
    directionBtn: document.getElementById("direction-btn"),
    directionLabel: document.getElementById("direction-label"),
    sourcePreviewBtn: document.getElementById("source-preview-btn"),
    importMdBtn: document.getElementById("import-md-btn"),
    mdFileInput: document.getElementById("md-file-input"),
    clearBtn: document.getElementById("clear-btn"),
    sourceInput: document.getElementById("source-input"),
    sourcePreview: document.getElementById("source-preview"),
    charCounter: document.getElementById("char-counter"),
    submitBtn: document.getElementById("submit-btn"),
    submitLabel: document.getElementById("submit-label"),
    latencyBadge: document.getElementById("latency-badge"),
    viewRenderBtn: document.getElementById("view-render-btn"),
    viewRawBtn: document.getElementById("view-raw-btn"),
    exportMdBtn: document.getElementById("export-md-btn"),
    copyPrimaryBtn: document.getElementById("copy-primary-btn"),
    copyPrimaryLabel: document.getElementById("copy-primary-label"),
    errorBanner: document.getElementById("error-banner"),
    outputLive: document.getElementById("output-live"),
    emptyState: document.getElementById("empty-state"),
    gear1View: document.getElementById("gear1-view"),
    gear1Prose: document.getElementById("gear1-prose"),
    namingStrip: document.getElementById("naming-strip"),
    namingList: document.getElementById("naming-list"),
    gear2View: document.getElementById("gear2-view"),
    variantList: document.getElementById("variant-list"),
    gear2NoteBox: document.getElementById("gear2-note-box"),
    gear2NoteText: document.getElementById("gear2-note-text"),
    modelTelemetry: document.getElementById("model-telemetry"),
    upgradeGear2Btn: document.getElementById("upgrade-gear2-btn"),
    tabGlossary: document.getElementById("tab-glossary"),
    tabHistory: document.getElementById("tab-history"),
    panelGlossary: document.getElementById("panel-glossary"),
    panelHistory: document.getElementById("panel-history"),
    glossaryCount: document.getElementById("glossary-count"),
    historyCount: document.getElementById("history-count"),
    glossaryForm: document.getElementById("glossary-form"),
    glsSrc: document.getElementById("gls-src"),
    glsTgt: document.getElementById("gls-tgt"),
    termsList: document.getElementById("terms-list"),
    dntList: document.getElementById("dnt-list"),
    dntForm: document.getElementById("dnt-form"),
    dntInput: document.getElementById("dnt-input"),
    historyList: document.getElementById("history-list"),
    clearHistoryBtn: document.getElementById("clear-history-btn"),
    hotkeySummary: document.getElementById("hotkey-summary"),
    toast: document.getElementById("toast"),
  };

  let toastTimer = null;

  function showToast(message) {
    els.toast.textContent = message;
    els.toast.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      els.toast.hidden = true;
    }, 2200);
  }

  async function copyToClipboard(text, label = "译文") {
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      showToast(`✓ 已复制${label}`);
    } catch {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      ta.remove();
      showToast(`✓ 已复制${label}`);
    }
  }

  function handleCopyCodeBlock(codeText, btn) {
    copyToClipboard(codeText, "代码块");
    if (btn) {
      btn.textContent = "已复制 ✓";
      setTimeout(() => {
        btn.textContent = "复制代码";
      }, 1400);
    }
  }

  function detectClientDirection(text) {
    if (state.direction !== "auto") return state.direction;
    const cleaned = text
      .replace(/^---\r?\n[\s\S]*?\r?\n---\r?\n?/, " ")
      .replace(/(?:```|~~~)[\s\S]*?(?:```|~~~)/g, " ")
      .replace(/`[^`\n]+`/g, " ")
      .replace(/\]\([^)\n]+\)/g, "]")
      .replace(/<[^>]+>/g, " ")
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

  function updateDirectionUI() {
    const src = els.sourceInput.value.trim();
    if (state.direction !== "auto" && src !== state.lockedForText) {
      // Automatically revert to smart auto-detection whenever user enters/pastes new content
      state.direction = "auto";
      state.lockedForText = "";
    }
    state.effectiveDirection = src ? detectClientDirection(src) : state.effectiveDirection;
    const prefix = state.direction === "auto" ? "自动 · " : "手动 · ";
    const arrow = state.effectiveDirection === "zh2en" ? "中 → 英" : "英 → 中";
    els.directionLabel.textContent = prefix + arrow;
    els.directionBtn.classList.toggle("is-en2zh", state.effectiveDirection === "en2zh");
  }

  function updateCounter() {
    const val = els.sourceInput.value;
    const trimmed = val.trim();
    const lines = trimmed ? trimmed.split(/\r?\n/).length : 0;
    const mdTag = trimmed && MD.isMarkdown(trimmed) ? " · Markdown" : "";
    els.charCounter.textContent = `${trimmed.length} 字 · ${lines} 行${mdTag}`;
    updateDirectionUI();
    if (state.sourcePreview) {
      renderSourcePreview();
    }
  }

  function renderSourcePreview() {
    const val = els.sourceInput.value.trim();
    if (!val) {
      els.sourcePreview.textContent = "暂无原文内容，切回编辑状态输入或拖入 .md 文件。";
      return;
    }
    MD.renderMarkdown(els.sourcePreview, val, {
      streaming: false,
      onCopyCode: handleCopyCodeBlock,
    });
  }

  function setSourcePreview(enabled) {
    state.sourcePreview = Boolean(enabled);
    els.sourcePreviewBtn.setAttribute("aria-pressed", String(state.sourcePreview));
    els.sourcePreviewBtn.textContent = state.sourcePreview ? "编辑" : "预览";
    els.sourceInput.hidden = state.sourcePreview;
    els.sourcePreview.hidden = !state.sourcePreview;
    if (state.sourcePreview) {
      renderSourcePreview();
    } else {
      els.sourceInput.focus();
    }
  }

  function setOutputView(mode) {
    state.outputView = mode === "raw" ? "raw" : "render";
    const isRender = state.outputView === "render";
    els.viewRenderBtn.classList.toggle("is-active", isRender);
    els.viewRawBtn.classList.toggle("is-active", !isRender);
    els.viewRenderBtn.setAttribute("aria-pressed", String(isRender));
    els.viewRawBtn.setAttribute("aria-pressed", String(!isRender));

    if (state.lastResult) {
      renderResult(state.lastResult);
    } else if (state.lastStreamRaw) {
      if (state.gear === 1) {
        renderContentBlock(els.gear1Prose, state.lastStreamRaw.split("NAMING:")[0].trim(), true);
      } else {
        const parsed = parseGear2Partial(state.lastStreamRaw);
        renderGear2Cards(parsed.variants, parsed.note, true);
      }
    }
  }

  function setGear(gear, rerunIfText = false) {
    state.gear = gear === 2 ? 2 : 1;
    els.gear1Btn.classList.toggle("is-active", state.gear === 1);
    els.gear2Btn.classList.toggle("is-active", state.gear === 2);
    els.gear1Btn.setAttribute("aria-pressed", String(state.gear === 1));
    els.gear2Btn.setAttribute("aria-pressed", String(state.gear === 2));
    els.modelTelemetry.textContent =
      state.gear === 1 ? `1档：${state.models.g1}` : `2档：${state.models.g2}`;
    if (rerunIfText && els.sourceInput.value.trim()) {
      runTranslate();
    }
  }

  function renderContentBlock(container, text, streaming = false) {
    if (state.outputView === "raw") {
      container.textContent = "";
      const pre = document.createElement("pre");
      pre.className = "md-raw-pre";
      pre.textContent = text;
      if (streaming) {
        const caret = document.createElement("span");
        caret.className = "streaming-cursor";
        caret.setAttribute("aria-hidden", "true");
        pre.appendChild(caret);
      }
      container.appendChild(pre);
      return;
    }
    MD.renderMarkdown(container, text, {
      streaming,
      onCopyCode: handleCopyCodeBlock,
    });
  }

  function parseGear2Partial(raw) {
    const lines = String(raw || "").replace(/\r\n/g, "\n").split("\n");
    const headerRe = /^\[(1|2|3|Note)\|([^\]]+)\]\s*$/;
    const fenceOpenRe = /^[ \t]{0,3}(`{3,}|~{3,})([^\n]*)$/;
    const sections = [];
    let inFence = false;
    let fenceChar = "";
    let fenceLen = 0;

    for (const line of lines) {
      if (!inFence) {
        const fm = fenceOpenRe.exec(line);
        if (fm && !(fm[1][0] === "`" && fm[2].includes("`"))) {
          inFence = true;
          fenceChar = fm[1][0];
          fenceLen = fm[1].length;
          if (sections.length) sections[sections.length - 1].lines.push(line);
          continue;
        }
        const hm = headerRe.exec(line);
        if (hm) {
          sections.push({ key: hm[1], label: hm[2].trim(), lines: [] });
          continue;
        }
        if (sections.length) sections[sections.length - 1].lines.push(line);
      } else {
        if (sections.length) sections[sections.length - 1].lines.push(line);
        const closeRe = new RegExp(`^[ \\t]{0,3}${fenceChar}{${fenceLen},}[ \\t]*$`);
        if (closeRe.test(line)) inFence = false;
      }
    }

    if (!sections.length) {
      return {
        variants: raw.trim() ? [{ index: "1", label: "三版精修生成中", text: raw.trim() }] : [],
        note: "",
      };
    }

    const variants = [];
    let note = "";
    for (const sec of sections) {
      const body = sec.lines.join("\n").trim();
      if (sec.key === "Note") {
        note = body;
      } else {
        variants.push({ index: sec.key, label: sec.label, text: body });
      }
    }
    return { variants, note };
  }

  function renderGear2Cards(variants, note, streaming = false) {
    els.variantList.textContent = "";
    const list = variants.length ? variants : [{ index: "1", label: "正在唤醒高阶模型", text: "" }];
    for (const v of list) {
      const card = document.createElement("article");
      card.className = "variant-card";
      card.dataset.index = String(v.index);

      const head = document.createElement("div");
      head.className = "variant-head";

      const titleGroup = document.createElement("div");
      titleGroup.className = "variant-title-group";
      const kbd = document.createElement("kbd");
      kbd.textContent = `Alt+${v.index}`;
      const h3 = document.createElement("h3");
      h3.className = "variant-title";
      h3.textContent = v.label;
      titleGroup.append(kbd, h3);

      const copyBtn = document.createElement("button");
      copyBtn.type = "button";
      copyBtn.className = "btn-subtle";
      copyBtn.textContent = "复制此版";
      copyBtn.addEventListener("click", () => copyToClipboard(v.text, `版本 ${v.index}`));

      head.append(titleGroup, copyBtn);

      const body = document.createElement("div");
      body.className = "variant-body md-root";
      renderContentBlock(
        body,
        v.text || (streaming ? "生成中…" : ""),
        streaming && v === list[list.length - 1]
      );

      card.append(head, body);
      els.variantList.appendChild(card);
    }

    if (note) {
      MD.renderMarkdown(els.gear2NoteText, note, { streaming: false });
      els.gear2NoteBox.hidden = false;
    } else {
      els.gear2NoteBox.hidden = true;
    }
  }

  function renderResult(res) {
    state.lastResult = res;
    state.lastStreamRaw = "";
    els.errorBanner.hidden = true;
    els.emptyState.hidden = true;
    els.copyPrimaryBtn.disabled = false;
    els.exportMdBtn.disabled = false;
    const mdBadge = res.is_markdown ? " · MD" : "";
    els.latencyBadge.textContent = res.cached
      ? `${res.gear}档${mdBadge} · 0ms 缓存命中`
      : `${res.gear}档${mdBadge} · ${(res.duration_ms / 1000).toFixed(2)}s`;
    els.modelTelemetry.textContent = `${res.gear}档：${res.model}`;
    els.copyPrimaryLabel.textContent = res.is_markdown ? "复制 Markdown" : "复制译文";

    if (res.gear === 1) {
      els.gear2View.hidden = true;
      els.gear1View.hidden = false;
      els.upgradeGear2Btn.hidden = false;
      renderContentBlock(els.gear1Prose, res.translation, false);

      els.namingList.textContent = "";
      if (res.naming_suggestions && res.naming_suggestions.length) {
        for (const name of res.naming_suggestions) {
          const li = document.createElement("li");
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = "naming-btn";
          btn.textContent = name;
          btn.addEventListener("click", () => copyToClipboard(name, `命名 ${name}`));
          li.appendChild(btn);
          els.namingList.appendChild(li);
        }
        els.namingStrip.hidden = false;
      } else {
        els.namingStrip.hidden = true;
      }
    } else {
      els.gear1View.hidden = true;
      els.gear2View.hidden = false;
      els.upgradeGear2Btn.hidden = true;
      renderGear2Cards(res.variants || [], res.note || "", false);
    }
  }

  async function runTranslate() {
    const text = els.sourceInput.value.trim();
    if (!text) {
      if (state.sourcePreview) setSourcePreview(false);
      els.sourceInput.focus();
      showToast("请先输入或粘贴待翻译文本");
      return;
    }

    if (state.abortController) {
      state.abortController.abort();
    }
    state.abortController = new AbortController();
    state.lastResult = null;
    state.lastStreamRaw = "";

    els.errorBanner.hidden = true;
    els.emptyState.hidden = true;
    els.outputLive.setAttribute("aria-busy", "true");
    els.submitBtn.disabled = true;
    els.submitLabel.textContent = state.gear === 1 ? "高速翻译中…" : "三版精修中…";
    els.latencyBadge.textContent = `${state.gear}档 · 流式响应中`;
    els.copyPrimaryBtn.disabled = true;
    els.exportMdBtn.disabled = true;

    if (state.gear === 1) {
      els.gear2View.hidden = true;
      els.gear1View.hidden = false;
      els.namingStrip.hidden = true;
      renderContentBlock(els.gear1Prose, "", true);
    } else {
      els.gear1View.hidden = true;
      els.gear2View.hidden = false;
      renderGear2Cards([], "", true);
    }

    try {
      const resp = await fetch("/api/translate/stream", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          text,
          gear: state.gear,
          direction: state.direction,
        }),
        signal: state.abortController.signal,
      });

      if (!resp.ok || !resp.body) {
        const errData = await resp.json().catch(() => ({}));
        throw new Error(errData.error || `HTTP ${resp.status}`);
      }

      const reader = resp.body.getReader();
      const decoder = new TextDecoder("utf-8");
      let buffer = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n");
        buffer = lines.pop() || "";
        for (const line of lines) {
          if (!line.trim()) continue;
          const ev = JSON.parse(line);
          if (ev.type === "delta") {
            state.lastStreamRaw = ev.text;
            if (ev.gear === 1) {
              const preview = ev.text.split("NAMING:")[0].trim();
              renderContentBlock(els.gear1Prose, preview, true);
            } else {
              const parsed = parseGear2Partial(ev.text);
              renderGear2Cards(parsed.variants, parsed.note, true);
            }
          } else if (ev.type === "result") {
            renderResult(ev.result);
            refreshHistory();
          } else if (ev.type === "error") {
            throw new Error(ev.error);
          }
        }
      }
    } catch (err) {
      if (err.name !== "AbortError") {
        els.errorBanner.textContent = `翻译失败：${err.message}`;
        els.errorBanner.hidden = false;
        els.latencyBadge.textContent = "▲ 异常";
      }
    } finally {
      els.outputLive.setAttribute("aria-busy", "false");
      els.submitBtn.disabled = false;
      els.submitLabel.textContent = "开始互译";
    }
  }

  function loadMarkdownFile(file) {
    if (!file) return;
    if (file.size > 500_000) {
      showToast("文件超过 500KB 限制，请分段翻译");
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      els.sourceInput.value = String(reader.result || "");
      state.direction = "auto";
      updateCounter();
      showToast(`✓ 已导入 ${file.name}`);
      if (state.sourcePreview) renderSourcePreview();
    };
    reader.readAsText(file, "utf-8");
  }

  function exportMarkdown() {
    if (!state.lastResult) return;
    const blob = new Blob([state.lastResult.translation], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "translatecraft-output.md";
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    showToast("✓ 已导出 translatecraft-output.md");
  }

  async function refreshStatus() {
    try {
      const resp = await fetch("/api/status");
      if (!resp.ok) return;
      const data = await resp.json();
      state.models.g1 = data.gear1_model || state.models.g1;
      state.models.g2 = data.gear2_model || state.models.g2;
      els.hotkeySummary.textContent = `桌面全局热键：${data.hotkey_selection} 选中即译 · ${data.hotkey_input} 输入互译`;

      const clsMap = {
        ready: "is-ready",
        warming: "is-warming",
        error: "is-error",
      };
      els.statusGlyph.className = `status-dot ${clsMap[data.state] || "is-warming"}`;
      els.statusText.textContent = data.detail || data.state;
    } catch {
      els.statusGlyph.className = "status-dot is-error";
      els.statusText.textContent = "本地服务断开";
    }
  }

  function renderGlossary() {
    const terms = state.glossary.terms || {};
    const dnt = state.glossary.do_not_translate || [];
    const entries = Object.entries(terms);
    els.glossaryCount.textContent = String(entries.length + dnt.length);

    els.termsList.textContent = "";
    if (!entries.length) {
      const li = document.createElement("li");
      li.className = "telemetry-text";
      li.textContent = "暂无固定术语，添加后保存即刻生效";
      els.termsList.appendChild(li);
    } else {
      for (const [src, tgt] of entries) {
        const li = document.createElement("li");
        li.className = "term-chip";
        const span = document.createElement("span");
        span.textContent = `${src} = ${tgt}`;
        const del = document.createElement("button");
        del.type = "button";
        del.className = "term-del";
        del.setAttribute("aria-label", `删除术语 ${src}`);
        del.innerHTML =
          '<svg width="12" height="12" viewBox="0 0 12 12" fill="none" aria-hidden="true" focusable="false"><path d="M2.5 2.5 9.5 9.5M9.5 2.5 2.5 9.5" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>';
        del.addEventListener("click", () => {
          const next = { ...terms };
          delete next[src];
          saveGlossary(next, dnt);
        });
        li.append(span, del);
        els.termsList.appendChild(li);
      }
    }

    els.dntList.textContent = "";
    for (const token of dnt) {
      const li = document.createElement("li");
      li.className = "term-chip";
      const span = document.createElement("span");
      span.textContent = token;
      const del = document.createElement("button");
      del.type = "button";
      del.className = "term-del";
      del.setAttribute("aria-label", `移除免译词 ${token}`);
      del.innerHTML =
        '<svg width="12" height="12" viewBox="0 0 12 12" fill="none" aria-hidden="true" focusable="false"><path d="M2.5 2.5 9.5 9.5M9.5 2.5 2.5 9.5" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>';
      del.addEventListener("click", () => {
        saveGlossary(terms, dnt.filter((x) => x !== token));
      });
      li.append(span, del);
      els.dntList.appendChild(li);
    }
  }

  async function refreshGlossary() {
    try {
      const resp = await fetch("/api/glossary");
      if (!resp.ok) return;
      state.glossary = await resp.json();
      renderGlossary();
    } catch {
      /* ignore transient */
    }
  }

  async function saveGlossary(terms, doNotTranslate) {
    const resp = await fetch("/api/glossary", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ terms, do_not_translate: doNotTranslate }),
    });
    if (resp.ok) {
      state.glossary = await resp.json();
      renderGlossary();
      showToast("✓ 术语表已热更新");
    }
  }

  async function refreshHistory() {
    try {
      const resp = await fetch("/api/history");
      if (!resp.ok) return;
      const data = await resp.json();
      const items = data.items || [];
      els.historyCount.textContent = String(items.length);
      els.historyList.textContent = "";

      if (!items.length) {
        const li = document.createElement("li");
        li.className = "telemetry-text";
        li.textContent = "暂无记录。每次悬浮窗或工作台互译后会自动沉淀在这里。";
        els.historyList.appendChild(li);
        return;
      }

      for (const item of items) {
        const li = document.createElement("li");
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "history-item-btn";

        const meta = document.createElement("div");
        meta.className = "history-meta";
        const dirText = item.direction === "zh2en" ? "中→英" : "英→中";
        const mdLabel = item.is_markdown ? " · MD" : "";
        meta.textContent = `${item.gear}档${mdLabel} · ${dirText} · ${item.cached ? "缓存" : `${(item.duration_ms / 1000).toFixed(2)}s`}`;

        const src = document.createElement("span");
        src.className = "history-src";
        src.textContent = item.source_text.replace(/\s+/g, " ").slice(0, 120);

        const dst = document.createElement("span");
        dst.className = "history-dst";
        dst.textContent = item.translation.replace(/\s+/g, " ").slice(0, 160);

        btn.append(meta, src, dst);
        btn.addEventListener("click", () => {
          els.sourceInput.value = item.source_text;
          updateCounter();
          setGear(item.gear, false);
          renderResult(item);
          if (!state.sourcePreview) els.sourceInput.focus();
        });
        li.appendChild(btn);
        els.historyList.appendChild(li);
      }
    } catch {
      /* ignore transient */
    }
  }

  function selectTab(tabName) {
    const isGlossary = tabName === "glossary";
    els.tabGlossary.classList.toggle("is-selected", isGlossary);
    els.tabHistory.classList.toggle("is-selected", !isGlossary);
    els.tabGlossary.setAttribute("aria-selected", String(isGlossary));
    els.tabHistory.setAttribute("aria-selected", String(!isGlossary));
    els.tabGlossary.tabIndex = isGlossary ? 0 : -1;
    els.tabHistory.tabIndex = isGlossary ? -1 : 0;
    els.panelGlossary.hidden = !isGlossary;
    els.panelHistory.hidden = isGlossary;
    if (!isGlossary) refreshHistory();
  }

  // Event bindings
  els.gear1Btn.addEventListener("click", () => setGear(1, true));
  els.gear2Btn.addEventListener("click", () => setGear(2, true));
  els.upgradeGear2Btn.addEventListener("click", () => setGear(2, true));
  els.submitBtn.addEventListener("click", () => runTranslate());
  els.sourceInput.addEventListener("input", updateCounter);
  els.sourcePreviewBtn.addEventListener("click", () => setSourcePreview(!state.sourcePreview));
  els.viewRenderBtn.addEventListener("click", () => setOutputView("render"));
  els.viewRawBtn.addEventListener("click", () => setOutputView("raw"));
  els.exportMdBtn.addEventListener("click", exportMarkdown);

  els.importMdBtn.addEventListener("click", () => els.mdFileInput.click());
  els.mdFileInput.addEventListener("change", (e) => {
    const file = e.target.files && e.target.files[0];
    loadMarkdownFile(file);
    els.mdFileInput.value = "";
  });

  // Drag-and-drop .md file support onto source sheet
  ["dragenter", "dragover"].forEach((evName) => {
    els.sourceSheet.addEventListener(evName, (e) => {
      e.preventDefault();
      els.sourceSheet.classList.add("is-dragover");
    });
  });
  ["dragleave", "drop"].forEach((evName) => {
    els.sourceSheet.addEventListener(evName, (e) => {
      e.preventDefault();
      els.sourceSheet.classList.remove("is-dragover");
    });
  });
  els.sourceSheet.addEventListener("drop", (e) => {
    const file = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
    if (file) loadMarkdownFile(file);
  });

  els.clearBtn.addEventListener("click", () => {
    els.sourceInput.value = "";
    state.direction = "auto";
    if (state.sourcePreview) setSourcePreview(false);
    updateCounter();
    els.sourceInput.focus();
  });

  els.directionBtn.addEventListener("click", () => {
    const src = els.sourceInput.value.trim();
    state.direction = state.effectiveDirection === "zh2en" ? "en2zh" : "zh2en";
    state.lockedForText = src;
    state.effectiveDirection = state.direction;
    updateDirectionUI();
    if (src) runTranslate();
  });

  els.copyPrimaryBtn.addEventListener("click", () => {
    if (!state.lastResult) return;
    const isMd = Boolean(state.lastResult.is_markdown);
    copyToClipboard(state.lastResult.translation, isMd ? " Markdown 源码" : "译文");
    els.copyPrimaryLabel.textContent = "已复制 ✓";
    setTimeout(() => {
      els.copyPrimaryLabel.textContent = isMd ? "复制 Markdown" : "复制译文";
    }, 1400);
  });

  els.rewarmBtn.addEventListener("click", async () => {
    await fetch("/api/warmup", { method: "POST" });
    showToast("已触发后台换血预热");
    refreshStatus();
  });

  document.querySelectorAll(".sample-chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      els.sourceInput.value = chip.dataset.sampleMd ? SAMPLE_MARKDOWN : chip.dataset.sample || "";
      state.direction = "auto";
      updateCounter();
      runTranslate();
    });
  });

  els.tabGlossary.addEventListener("click", () => selectTab("glossary"));
  els.tabHistory.addEventListener("click", () => selectTab("history"));

  [els.tabGlossary, els.tabHistory].forEach((tab) => {
    tab.addEventListener("keydown", (e) => {
      if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
        e.preventDefault();
        const next = tab === els.tabGlossary ? "history" : "glossary";
        selectTab(next);
        (next === "glossary" ? els.tabGlossary : els.tabHistory).focus();
      }
    });
  });

  els.glossaryForm.addEventListener("submit", (e) => {
    e.preventDefault();
    const src = els.glsSrc.value.trim();
    const tgt = els.glsTgt.value.trim();
    if (!src || !tgt) return;
    const nextTerms = { ...(state.glossary.terms || {}), [src]: tgt };
    saveGlossary(nextTerms, state.glossary.do_not_translate || []);
    els.glsSrc.value = "";
    els.glsTgt.value = "";
    els.glsSrc.focus();
  });

  els.dntForm.addEventListener("submit", (e) => {
    e.preventDefault();
    const word = els.dntInput.value.trim();
    if (!word) return;
    const nextDnt = [...(state.glossary.do_not_translate || []), word];
    saveGlossary(state.glossary.terms || {}, nextDnt);
    els.dntInput.value = "";
  });

  els.clearHistoryBtn.addEventListener("click", async () => {
    await fetch("/api/history", { method: "DELETE" });
    refreshHistory();
    showToast("已清空历史记录");
  });

  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault();
      runTranslate();
    } else if (e.altKey && (e.key === "d" || e.key === "D")) {
      e.preventDefault();
      els.directionBtn.click();
    } else if (e.altKey && (e.key === "g" || e.key === "G")) {
      e.preventDefault();
      setGear(state.gear === 1 ? 2 : 1, true);
    } else if (e.altKey && (e.key === "m" || e.key === "M")) {
      e.preventDefault();
      setOutputView(state.outputView === "render" ? "raw" : "render");
      showToast(state.outputView === "render" ? "已切换至 Markdown 渲染视图" : "已切换至 Markdown 源码视图");
    } else if (e.altKey && ["1", "2", "3"].includes(e.key) && state.lastResult?.gear === 2) {
      const target = (state.lastResult.variants || []).find((v) => String(v.index) === e.key);
      if (target) {
        e.preventDefault();
        copyToClipboard(target.text, `版本 ${e.key}`);
      }
    }
  });

  // Boot
  updateCounter();
  refreshStatus();
  refreshGlossary();
  refreshHistory();
  setInterval(refreshStatus, 4000);
})();
