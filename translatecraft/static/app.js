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
    historyQuery: "",
    historyStarredOnly: false,
    abortController: null,
    userAborted: false,
    savedSettings: null,
    models: { g1: "gpt-6.2-sol", g2: "gpt-6.2-sol" },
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
    cancelBtn: document.getElementById("cancel-btn"),
    submitBtn: document.getElementById("submit-btn"),
    submitLabel: document.getElementById("submit-label"),
    latencyBadge: document.getElementById("latency-badge"),
    viewRenderBtn: document.getElementById("view-render-btn"),
    viewRawBtn: document.getElementById("view-raw-btn"),
    regenerateBtn: document.getElementById("regenerate-btn"),
    swapIoBtn: document.getElementById("swap-io-btn"),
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
    shelf: document.querySelector(".shelf"),
    shelfBody: document.getElementById("shelf-body"),
    toggleShelfBtn: document.getElementById("toggle-shelf-btn"),
    tabGlossary: document.getElementById("tab-glossary"),
    tabHistory: document.getElementById("tab-history"),
    tabSettings: document.getElementById("tab-settings"),
    shelfHint: document.getElementById("shelf-hint"),
    panelGlossary: document.getElementById("panel-glossary"),
    panelHistory: document.getElementById("panel-history"),
    panelSettings: document.getElementById("panel-settings"),
    glossaryCount: document.getElementById("glossary-count"),
    historyCount: document.getElementById("history-count"),
    glossaryForm: document.getElementById("glossary-form"),
    glsSrc: document.getElementById("gls-src"),
    glsTgt: document.getElementById("gls-tgt"),
    termsList: document.getElementById("terms-list"),
    dntList: document.getElementById("dnt-list"),
    dntForm: document.getElementById("dnt-form"),
    dntInput: document.getElementById("dnt-input"),
    historySearch: document.getElementById("history-search"),
    filterStarredBtn: document.getElementById("filter-starred-btn"),
    historyList: document.getElementById("history-list"),
    clearHistoryBtn: document.getElementById("clear-history-btn"),
    settingsForm: document.getElementById("settings-form"),
    fallbackEnabled: document.getElementById("fallback-enabled"),
    agyEnabled: document.getElementById("agy-enabled"),
    fallbackUrl: document.getElementById("fallback-url"),
    fallbackModel: document.getElementById("fallback-model"),
    fallbackKey: document.getElementById("fallback-key"),
    fallbackClear: document.getElementById("fallback-clear"),
    fallbackClearRow: document.getElementById("fallback-clear-row"),
    fallbackTest: document.getElementById("fallback-test"),
    fallbackResult: document.getElementById("fallback-test-result"),
    setHkSel: document.getElementById("set-hk-sel"),
    setHkInp: document.getElementById("set-hk-inp"),
    setG1Model: document.getElementById("set-g1-model"),
    setG2Model: document.getElementById("set-g2-model"),
    setAutoCopy: document.getElementById("set-auto-copy"),
    setLaunchStartup: document.getElementById("set-launch-startup"),
    settingsDirtyBadge: document.getElementById("settings-dirty-badge"),
    hotkeySummary: document.getElementById("hotkey-summary"),
    toast: document.getElementById("toast"),
  };

  let toastTimer = null;
  let historySearchTimer = null;
  let clearConfirmTimer = null;
  let clearConfirmGeneration = null;

  function showToast(message, isError = false) {
    els.toast.textContent = message;
    els.toast.classList.toggle("is-error", Boolean(isError));
    els.toast.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      els.toast.hidden = true;
    }, 2400);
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
    if (grammar.key && grammar.direction !== state.direction) clearGrammar();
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

  function discardActiveTranslation() {
    state.abortController?.abort();
    state.abortController = null;
    els.outputLive.setAttribute("aria-busy", "false");
    els.submitBtn.disabled = false;
    els.submitLabel.textContent = "开始互译";
    els.cancelBtn.hidden = true;
  }

  function updateCounter() {
    const val = els.sourceInput.value;
    const trimmed = val.trim();
    // Programmatic changes (clear, imports and history) do not fire an input event.
    if (trimmed !== tutor.contextKey) {
      syncTutorContext();
      discardActiveTranslation();
      state.lastResult = null;
      proof.resetResults();
      state.lastStreamRaw = "";
      els.gear1View.hidden = els.gear2View.hidden = true;
      els.upgradeGear2Btn.hidden = els.errorBanner.hidden = true;
      finals.reset();
      els.copyPrimaryBtn.disabled = els.swapIoBtn.disabled = els.exportMdBtn.disabled = true;
      els.emptyState.hidden = false;
      els.latencyBadge.textContent = "待命";
    }
    const lines = trimmed ? trimmed.split(/\r?\n/).length : 0;
    const mdTag = trimmed && MD.isMarkdown(trimmed) ? " · Markdown" : "";
    els.charCounter.textContent = `${trimmed.length} 字 · ${lines} 行${mdTag}`;
    if (els.regenerateBtn && els.outputLive.getAttribute("aria-busy") !== "true") {
      els.regenerateBtn.disabled = !trimmed && !state.lastResult;
    }
    updateDirectionUI();
    proof.checkInput();
    speech.stop();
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

  function renderSkeleton(container) {
    container.textContent = "";
    const wrap = document.createElement("div");
    wrap.className = "skeleton-lines";
    wrap.setAttribute("aria-hidden", "true");
    for (let i = 0; i < 3; i += 1) {
      const bar = document.createElement("div");
      bar.className = "skeleton-line";
      wrap.appendChild(bar);
    }
    container.appendChild(wrap);
  }

  function renderContentBlock(container, text, streaming = false) {
    if (streaming && !text) {
      renderSkeleton(container);
      return;
    }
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
      copyBtn.disabled = streaming || !v.text;
      copyBtn.addEventListener("click", () => copyToClipboard(v.text, `版本 ${v.index}`));

      head.append(titleGroup);
      if (!streaming && v.text) head.append(finals.variantButton(state.lastResult, v));
      head.append(copyBtn);

      const body = document.createElement("div");
      body.className = "variant-body md-root";
      renderContentBlock(
        body,
        v.text || (streaming ? "生成中…" : ""),
        streaming && v === list[list.length - 1]
      );

      card.append(head, body);
      if (!streaming) {
        const panel = document.createElement("div");
        panel.className = "proof-panel";
        panel.hidden = true;
        card.append(panel);
      }
      els.variantList.appendChild(card);
    }

    if (note) {
      MD.renderMarkdown(els.gear2NoteText, note, { streaming: false });
      els.gear2NoteBox.hidden = false;
    } else {
      els.gear2NoteBox.hidden = true;
    }
  }

  const finals = createMaterialLibrary(text => speech.speakWord(text), word => pronunciation.wordDetails(word),
    (container, markdown) => MD.renderMarkdown(container, markdown, { streaming: false, onCopyCode: handleCopyCodeBlock }),
    workbenchStatus);

  function renderResult(res) {
    proof.resetResults();
    state.lastResult = res;
    finals.bind(res);
    speech.sync();
    state.lastStreamRaw = "";
    els.errorBanner.hidden = true;
    els.emptyState.hidden = true;
    els.copyPrimaryBtn.disabled = false;
    els.exportMdBtn.disabled = false;
    if (els.regenerateBtn) els.regenerateBtn.disabled = false;
    if (els.swapIoBtn) els.swapIoBtn.disabled = false;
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
    proof.checkResults(res);
    syncTutorContext();
  }

  // An open tab can outlive its loopback listener. Never forward a draft to
  // another origin, even if a replacement service redirects the status probe.
  async function workbenchStatus(signal) {
    const timeout = AbortSignal.timeout(3000);
    try {
      const resp = await fetch("/api/status", {
        cache: "no-store", credentials: "omit", redirect: "error",
        signal: signal ? AbortSignal.any([signal, timeout]) : timeout,
      });
      const data = resp.ok && await resp.json();
      if (data?.protocol === "translatecraft-workbench/1" && data.port === Number(location.port || 80)) {
        return data;
      }
    } catch {
      signal?.throwIfAborted();
    }
    throw new DOMException("未确认本机工作台，未发送内容。请重启工作台后手动重试。若端口已变，请复制草稿并打开新地址。", "WorkbenchUnavailable");
  }

  async function verifiedPost(url, body, signal, { stillCurrent, keepalive = false } = {}) {
    await workbenchStatus(signal);
    signal?.throwIfAborted();
    if (stillCurrent && !stillCurrent()) throw new DOMException("请求已取消", "AbortError");
    return fetch(url, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body, signal, keepalive, credentials: "omit", redirect: "error",
    });
  }

  async function runTranslate(bypassCache = false) {
    const text = els.sourceInput.value.trim();
    if (!text) {
      if (state.sourcePreview) setSourcePreview(false);
      els.sourceInput.focus();
      showToast("请先输入或粘贴待翻译文本");
      return;
    }

    // File bytes can grow during UTF-8 conversion and JSON escaping. Bound serialization too.
    const request = { text, gear: state.gear, direction: state.direction, bypass_cache: Boolean(bypassCache) };
    const limit = 512000;
    const body = text.length <= limit ? JSON.stringify(request) : null;
    if (body === null || new Blob([body]).size > limit) {
      els.errorBanner.textContent = `翻译请求超过 ${limit} 字节（含 UTF-8 编码和 JSON 转义），请分段翻译。原文已保留。`;
      els.errorBanner.hidden = false;
      return;
    }

    if (state.abortController) {
      state.abortController.abort();
    }
    const controller = new AbortController();
    const workspace = els.sourceSheet.closest("main");
    const initialScroll = workspace.contains(document.activeElement) ? window.scrollY : null;
    const previous = state.lastResult;
    state.abortController = controller;
    state.userAborted = false;
    state.lastResult = null;
    pronunciation.sync();
    proof.resetResults();
    speech.stop();
    state.lastStreamRaw = "";

    els.errorBanner.hidden = true;
    els.emptyState.hidden = true;
    els.outputLive.setAttribute("aria-busy", "true");
    els.submitBtn.disabled = true;
    if (els.cancelBtn) els.cancelBtn.hidden = false;
    if (els.regenerateBtn) els.regenerateBtn.disabled = true;
    if (els.swapIoBtn) els.swapIoBtn.disabled = true;
    els.upgradeGear2Btn.hidden = true;
    els.submitLabel.textContent = state.gear === 1 ? "高速翻译中…" : "三版精修中…";
    els.latencyBadge.textContent = bypassCache ? `${state.gear}档 · 强制重译中` : `${state.gear}档 · 流式响应中`;
    els.copyPrimaryBtn.disabled = true;
    finals.reset();
    els.exportMdBtn.disabled = true;

    if (state.gear === 1) {
      els.gear2View.hidden = true;
      els.gear1View.hidden = false;
      els.namingStrip.hidden = true;
      renderSkeleton(els.gear1Prose);
    } else {
      els.gear1View.hidden = true;
      els.gear2View.hidden = false;
      renderGear2Cards([], "", true);
    }

    try {
      const resp = await verifiedPost("/api/translate/stream", body, controller.signal);
      const result = await readTranslationStream(resp, controller.signal, (ev) => {
        state.lastStreamRaw = ev.text;
        if (ev.gear === 1) {
          const preview = ev.text.split("NAMING:")[0].trim();
          renderContentBlock(els.gear1Prose, preview, true);
        } else {
          const parsed = parseGear2Partial(ev.text);
          renderGear2Cards(parsed.variants, parsed.note, true);
        }
      }, request);
      controller.signal.throwIfAborted();
      renderResult(result);
      refreshHistory();
    } catch (err) {
      if (state.abortController !== controller) return;
      // Only restore a completed result for the still-current source and mode.
      const restore = previous && previous.source_text === text && previous.gear === state.gear &&
        els.sourceInput.value.trim() === text &&
        (state.direction === "auto" || previous.direction === state.direction);
      if (restore) renderResult(previous);
      if (err.name === "AbortError") {
        if (state.userAborted) {
          els.latencyBadge.textContent = restore ? "已中止 · 保留上次译文" : "已中止";
          if (!state.lastResult && !state.lastStreamRaw) {
            els.gear1View.hidden = true;
            els.gear2View.hidden = true;
            els.emptyState.hidden = false;
          }
          syncTutorContext();
          showToast("已中止当前互译");
        }
      } else {
        showTranslationError(err.message);
        els.errorBanner.hidden = false;
        els.latencyBadge.textContent = restore ? "异常 · 保留上次译文" : "异常";
        // On a stacked layout, reveal the error if the user is still at the translation.
        const bounds = els.errorBanner.getBoundingClientRect();
        const focus = document.activeElement;
        if (initialScroll !== null && Math.abs(window.scrollY - initialScroll) < 1 &&
            (workspace.contains(focus) || focus === document.body) && !document.querySelector("dialog[open]") &&
            (bounds.top < 0 || bounds.bottom > window.innerHeight)) {
          els.errorBanner.scrollIntoView({block: "nearest", inline: "nearest"});
          els.errorBanner.focus({preventScroll: true});
        }
      }
    } finally {
      if (state.abortController !== controller) return;
      state.abortController = null;
      state.userAborted = false;
      els.outputLive.setAttribute("aria-busy", "false");
      els.submitBtn.disabled = false;
      if (els.cancelBtn) els.cancelBtn.hidden = true;
      if (els.regenerateBtn) {
        els.regenerateBtn.disabled = !els.sourceInput.value.trim() && !state.lastResult;
      }
      if (els.swapIoBtn) {
        els.swapIoBtn.disabled = !state.lastResult;
      }
      els.submitLabel.textContent = "开始互译";
    }
  }

  function showTranslationError(message) {
    const missingCli = /^(config\.json 中的 codex_path 无效：|未找到 Codex CLI。)/.test(message);
    const unauthorized = /^unexpected status 401 Unauthorized(?:[:\s]|$)/i.test(message);
    const forbidden = /^unexpected status 403 Forbidden(?:[:\s]|$)/i.test(message);
    const unavailableModel = /^The (?:requested )?model\b[^\r\n]* does not exist or you do not have access to it\b/i.test(message) ||
      (/^unexpected status 404 Not Found:/i.test(message) && /"code"\s*:\s*"model_not_found"/.test(message));
    let guidance;
    if (missingCli) {
      guidance = "找不到本机 Codex CLI。请安装并登录 Codex，或检查本机配置文件中的 codex_path。原文已保留。";
    } else if (unauthorized) {
      guidance = "Codex 登录验证失败（HTTP 401）。请在本机重新登录 Codex CLI，然后手动开始互译。原文已保留。";
    } else if (forbidden) {
      guidance = "Codex 拒绝访问（HTTP 403）。请检查当前账号和模型访问权限，然后手动开始互译。原文已保留。";
    } else if (unavailableModel) {
      guidance = "模型不可用或当前账号无权访问。请在运行设置中核对模型名称和账号权限。原文已保留。";
    }
    if (!guidance) {
      els.errorBanner.textContent = `翻译失败：${message}`;
      return;
    }
    els.errorBanner.textContent = guidance;
    const settings = document.createElement("button");
    settings.className = "btn-subtle";
    settings.type = "button";
    settings.textContent = "查看运行设置";
    settings.onclick = () => {
      selectTab("settings", !state.savedSettings);
      focusWorkbenchSection(els.tabSettings);
    };
    els.errorBanner.append(" ", settings);
  }

  function abortActiveTranslation() {
    if (!state.abortController || els.outputLive.getAttribute("aria-busy") !== "true") return;
    state.userAborted = true;
    state.abortController.abort();
  }

  function swapOutputToInput() {
    if (!state.lastResult) return;
    const primary =
      state.lastResult.gear === 2 && state.lastResult.variants && state.lastResult.variants.length
        ? state.lastResult.variants[0].text
        : state.lastResult.translation;
    const cleaned = String(primary || "").trim();
    if (!cleaned) return;
    const prevDir = state.lastResult.direction || state.effectiveDirection;
    const nextDir = prevDir === "zh2en" ? "en2zh" : "zh2en";
    if (state.sourcePreview) setSourcePreview(false);
    els.sourceInput.value = cleaned;
    state.direction = nextDir;
    state.lockedForText = cleaned;
    state.effectiveDirection = nextDir;
    updateCounter();
    runTranslate(false);
  }

  function loadMarkdownFile(file) {
    if (!file) return;
    if (file.size > 500_000) {
      showToast("文件超过 500KB 限制，请分段翻译");
      return;
    }
    const original = els.sourceInput.value;
    const reader = new FileReader();
    state.importReader = reader;
    reader.onerror = () => {
      if (state.importReader !== reader) return;
      state.importReader = null;
      showToast("文件读取失败，已保留原文");
    };
    reader.onload = () => {
      if (state.importReader !== reader) return;
      state.importReader = null;
      if (els.sourceInput.value !== original) {
        showToast("原文已修改，未导入文件。请确认后重新导入。");
        return;
      }
      const bytes = new Uint8Array(reader.result);
      // Keep FileReader's UTF-16 BOM support, but never silently replace invalid bytes.
      const encoding = bytes[0] === 0xff && bytes[1] === 0xfe ? "utf-16le"
        : bytes[0] === 0xfe && bytes[1] === 0xff ? "utf-16be" : "utf-8";
      try {
        els.sourceInput.value = new TextDecoder(encoding, { fatal: true }).decode(bytes);
      } catch {
        showToast("文件编码无效，已保留原文。请另存为 UTF-8 后重新导入。");
        return;
      }
      state.direction = "auto";
      updateCounter();
      showToast(`✓ 已导入 ${file.name}`);
      if (state.sourcePreview) renderSourcePreview();
    };
    reader.readAsArrayBuffer(file);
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
      const updateRate = speech.rateListener();
      const data = await workbenchStatus();
      updateRate(data.speech_rate);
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
    proof.refresh();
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
    const previous = state.glossary;
    try {
      const resp = await fetch("/api/glossary");
      const result = await resp.json();
      if (state.glossary !== previous) return;
      if (!resp.ok) return showToast(result.error || "无法读取术语表", true);
      if (result.warning) showToast(result.warning, true);
      state.glossary = result;
      renderGlossary();
    } catch {
      /* ignore transient */
    }
  }

  async function saveGlossary(terms, doNotTranslate) {
    if (state.glossarySaving) {
      showToast("术语表正在保存，请稍后重试");
      return false;
    }
    state.glossarySaving = true;
    try {
      const resp = await fetch("/api/glossary", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ terms, do_not_translate: doNotTranslate,
          fingerprint: state.glossary.fingerprint ?? "empty" }),
      });
      const result = await resp.json();
      if (!resp.ok) {
        if (resp.status === 409 && result.current) {
          state.glossary = result.current;
          renderGlossary();
        }
        showToast(result.error || "术语表保存失败");
        return false;
      }
      state.glossary = result;
      renderGlossary();
      showToast("✓ 术语表已热更新");
      return true;
    } catch {
      showToast("无法确认术语表是否保存，请刷新后检查");
      return false;
    } finally {
      state.glossarySaving = false;
    }
  }

  const review = document.getElementById("review");
  const reviewStart = document.getElementById("review-start");
  const reviewResume = document.getElementById("review-resume");
  const reviewSave = document.getElementById("review-save");
  const reviewAction = document.getElementById("review-action");
  const reviewAgain = document.getElementById("review-again");
  const reviewAnswer = document.getElementById("review-answer");
  const reviewProgress = document.getElementById("review-progress");
  let pageFavorites = [];
  let round = [];
  let retry = [];
  let cardIndex = 0;
  let savedRound = [];
  let persistent = false;
  let saveQueue = Promise.resolve();
  let reviewVersion = 0, reviewRevision;
  let reviewGeneration = null;
  let roundGeneration = null;
  let roundPersistent = false;
  let reviewSaveFailure = null;
  const reviewRestartMessage = "工作台服务已重启，请核对收藏后重新打开复习。";
  const guardedWriteUnavailable = "工作台服务版本不支持安全保存。请更新服务后刷新此页。";

  function readHistoryGeneration(data) {
    return typeof data.generation === "string" && /^[a-f0-9]{32}$/.test(data.generation) ? data.generation : null;
  }

  function guardedWriteUnsupported(response) {
    return [404, 405, 501].includes(response.status) || response.type === "opaqueredirect";
  }

  function postGuardedChange(path, payload, generation, timeout, keepalive = false) {
    return fetch(path, {
      method: "POST", headers: {
        "Content-Type": "application/json", "X-TranslateCraft-History-Generation": generation,
      },
      body: JSON.stringify(payload), keepalive, credentials: "omit",
      // Inspect a redirect as an unsupported route without ever following it.
      redirect: "manual", signal: AbortSignal.timeout(timeout),
    });
  }
  const listenOnly = document.getElementById("listen-only");
  const cardSource = document.getElementById("review-source");
  const speech = createSpeechPlayer(translated => {
    const item = review.open ? round[cardIndex] : state.lastResult;
    if (review.open && (!item || (translated && reviewAnswer.hidden))) return null;
    const text = translated ? item?.translation : review.open ? item.source_text : els.sourceInput.value.trim();
    if (!text) return null;
    const direction = item?.direction || state.effectiveDirection;
    const chinese = translated ? direction === "en2zh" : direction === "zh2en";
    return { text, lang: chinese ? "zh-CN" : "en-US" };
  }, () => {
    const next = round[cardIndex + 1];
    if (!review.open || !listenOnly.checked || !next) return null;
    return { text: next.source_text, lang: next.direction === "zh2en" ? "zh-CN" : "en-US" };
  }, verifiedPost);
  try { listenOnly.checked = localStorage.getItem("tc-listen-only") === "1"; } catch {}
  listenOnly.addEventListener("change", () => {
    try { localStorage.setItem("tc-listen-only", listenOnly.checked ? "1" : "0"); } catch {}
    showCard();
  });

  function updateResume(cards) {
    savedRound = cards;
    const left = cards.filter(c => c.grade === "pending").length;
    const practice = cards.filter(c => c.grade === "retry").length;
    reviewResume.hidden = !left && !practice;
    reviewResume.textContent = left ? `继续复习 · 剩 ${left} 条` : `重练 ${practice} 条`;
    reviewStart.title = reviewResume.hidden ? "复习当前页的收藏" : "开启新一轮将替换上次进度";
  }

  async function loadReview(acceptSnapshot = () => true) {
    const version = ++reviewVersion;
    await saveQueue;
    try {
      const resp = await fetch("/api/review", {
        cache: "no-store", credentials: "omit", redirect: "error", signal: AbortSignal.timeout(10000),
      });
      if (guardedWriteUnsupported(resp)) throw new Error("unsupported");
      if (!resp.ok) throw new Error();
      const data = await resp.json();
      if (version !== reviewVersion || review.open) return;
      if (!readHistoryGeneration(data)) throw new Error("unsupported");
      if (!Array.isArray(data.cards) || typeof data.persistent !== "boolean" ||
          !Number.isSafeInteger(data.revision) || data.revision < 0) throw new Error();
      if (!acceptSnapshot(data)) return;
      // A temporary round lives in this page even when the temporary service restarts.
      const keepPageRound = !persistent && !data.persistent;
      persistent = data.persistent;
      reviewSaveFailure = null;
      reviewGeneration = data.generation;
      reviewRevision = data.revision;
      if (!keepPageRound) updateResume(data.cards);
      return true;
    } catch (error) {
      if (version === reviewVersion) showToast(error.message === "unsupported"
        ? guardedWriteUnavailable : "复习进度读取失败，请刷新重试", true);
    }
  }

  function saveRound() {
    const cards = round.map((item, index) => ({
      ...item, grade: index >= cardIndex ? "pending" : retry.includes(item) ? "retry" : "known",
    }));
    const snapshot = cards.every(c => c.grade === "known") ? [] : cards;
    updateResume(snapshot);
    if (!roundPersistent) {
      reviewSave.textContent = "仅本次页面有效";
      return;
    }
    const version = ++reviewVersion;
    const generation = roundGeneration;
    // The store records the last grade before clearing a completed round.
    const grades = cards.map(({ id, grade }) => ({ id, grade }));
    reviewSave.textContent = "正在保存…";
    // Serialize quick successive grades so an older write cannot overwrite a newer one.
    saveQueue = saveQueue.then(async () => {
      // Each snapshot includes earlier grades. Never replay a failed one through a later snapshot.
      if (reviewSaveFailure) throw reviewSaveFailure;
      const requestId = crypto.randomUUID().replaceAll("-", "");
      const base = reviewRevision;
      let response;
      try {
        response = await postGuardedChange("/api/review/commit",
          { cards: grades, base, request_id: requestId }, generation, 10000, true);
        if (guardedWriteUnsupported(response)) throw new Error("unsupported");
        if (response.status === 409) {
          const conflict = await response.json().catch(() => null);
          throw new Error(conflict?.code === "history_restarted" ? "restart" : "conflict");
        }
        if (!response.ok) throw new Error();
        const result = await response.json();
        if (result.ok !== true || result.generation !== generation ||
            !Number.isSafeInteger(result.revision) || result.revision <= base) throw new Error();
        reviewRevision = result.revision;
        if (version === reviewVersion) reviewSave.textContent = "进度已保存到本机";
      } catch (error) {
        if (response && !response.ok &&
            (guardedWriteUnsupported(response) || (response.status < 500 && response.status !== 408))) throw error;
        // Only a matching receipt can identify our commit, even for an empty round.
        const check = await fetch("/api/review", {
          cache: "no-store", credentials: "omit", redirect: "error", signal: AbortSignal.timeout(10000),
        });
        if (!check.ok) throw error;
        const saved = await check.json();
        if (saved.generation !== generation) throw new Error("restart");
        if (saved.receipt !== requestId || !Number.isSafeInteger(saved.revision) ||
            saved.revision <= base) throw error;
        reviewRevision = saved.revision;
        if (version === reviewVersion) reviewSave.textContent = "已核对本机保存进度";
      }
    }).catch(error => {
      reviewSaveFailure = error;
      if (version !== reviewVersion) return;
      reviewAction.disabled = reviewAgain.disabled = true;
      if (error.message === "restart") reviewSave.textContent = reviewRestartMessage;
      else if (error.message === "unsupported") reviewSave.textContent = guardedWriteUnavailable;
      else if (error.message === "conflict") reviewSave.textContent = "其他窗口已更新收藏或进度，请关闭后重新打开复习。";
      else reviewSave.textContent = "进度未确认，已暂停保存。请关闭后重新打开复习。";
      // Keep the current round's base frozen while it is visible. The optimistic
      // Resume button must reflect the persisted round once this dialog closes.
      if (!review.open) {
        showToast(reviewSave.textContent);
        reloadReviewState();
      }
    });
  }

  function reloadReviewState() {
    loadReview();
    refreshHistory(historyPage);
  }

  function showCard() {
    reviewAction.disabled = reviewAgain.disabled = Boolean(reviewSaveFailure);
    const item = round[cardIndex];
    reviewProgress.max = round.length;
    reviewProgress.value = cardIndex;
    document.getElementById("review-status").textContent = item
      ? `第 ${cardIndex + 1} / ${round.length} 条 · ${item.direction === "zh2en" ? "中译英" : "英译中"} · ${item.gear} 档`
      : `本轮完成 · 记住了 ${round.length - retry.length} 条 · 还要练 ${retry.length} 条`;
    const listening = Boolean(item && listenOnly.checked);
    cardSource.classList.toggle("is-masked", listening);
    cardSource.textContent = item
      ? listening ? "听原文，想一想它的意思。可点「朗读原文」重听。" : item.source_text
      : retry.length ? "再练一次刚才没记住的内容。" : "本轮收藏已全部记住。";
    reviewAgain.hidden = reviewAnswer.hidden = true;
    reviewAnswer.textContent = "";
    document.getElementById("review-card").scrollTop = 0;
    reviewAction.textContent = item ? (listening ? "核对原文和译文" : "显示译文") : retry.length ? "重练未记住的条目" : "完成";
    document.getElementById("listen-mode").hidden = !item;
    document.getElementById("review-audio").hidden = !item;
    speech.move(true);
    if (listening) speech.speak();
    reviewAction.focus();
  }

  function beginRound(items) {
    round = items;
    retry = [];
    cardIndex = 0;
    saveRound();
    showCard();
  }

  function reviewStillCurrent(generation, currentGeneration = reviewGeneration) {
    if (generation && generation === currentGeneration) return true;
    showToast(reviewRestartMessage, true);
    refreshHistory(historyPage);
    return false;
  }

  reviewResume.addEventListener("click", async () => {
    if (reviewResume.hidden || review.open) return;
    const generation = reviewGeneration;
    if (persistent && (!await loadReview() || !reviewStillCurrent(generation))) return;
    if (reviewResume.hidden || review.open) return;
    roundGeneration = generation;
    roundPersistent = persistent;
    round = savedRound;
    retry = round.filter(c => c.grade === "retry");
    cardIndex = round.length - round.filter(c => c.grade === "pending").length;
    review.showModal();
    reviewSave.textContent = roundPersistent ? "已恢复上次进度" : "仅本次页面有效";
    if (cardIndex === round.length) beginRound(retry);
    else showCard();
  });
  reviewStart.addEventListener("click", async () => {
    if (review.open || !pageFavorites.length) return;
    const items = pageFavorites;
    const generation = historyGeneration;
    const loaded = await loadReview(data => {
      if (!reviewStillCurrent(generation, data.generation) || pageFavorites !== items) return false;
      const pageInProgress = !persistent && !reviewResume.hidden;
      const savedInProgress = data.cards.some(card => card.grade !== "known");
      return !(pageInProgress || savedInProgress) || window.confirm("开始新一轮会替换未完成的复习进度。继续吗？");
    });
    if (!loaded || review.open) return;
    roundGeneration = generation;
    roundPersistent = persistent;
    review.showModal();
    beginRound(items);
  });
  document.getElementById("review-close").addEventListener("click", () => review.close());
  review.addEventListener("close", () => {
    speech.move(false);
    if (reviewSaveFailure) reloadReviewState();
    round = [];
    retry = [];
    reviewAnswer.textContent = "";
    document.getElementById("review-source").textContent = "";
  });
  reviewAgain.addEventListener("click", () => {
    retry.push(round[cardIndex++]);
    saveRound();
    showCard();
  });
  reviewAction.addEventListener("click", () => {
    const item = round[cardIndex];
    if (!item) {
      if (retry.length) beginRound(retry);
      else review.close();
    } else if (reviewAnswer.hidden) {
      cardSource.classList.remove("is-masked");
      cardSource.textContent = item.source_text;
      reviewAnswer.textContent = item.translation;
      reviewAnswer.hidden = reviewAgain.hidden = false;
      speech.sync();
      reviewAction.textContent = "记住了";
      reviewAnswer.scrollIntoView({ block: "nearest" });
    } else {
      cardIndex++;
      saveRound();
      showCard();
    }
  });

  const historyPages = document.getElementById("history-pages");
  const historyPrev = document.getElementById("history-prev");
  const historyNext = document.getElementById("history-next");
  let historyPage = 1;
  let historyRequest = 0;
  let requestedHistoryPage = 1;
  let historyGeneration = null;
  let historyChanging = false;
  let historyNeedsRefresh = false;
  historyPrev.addEventListener("click", () => refreshHistory(historyPage - 1));
  historyNext.addEventListener("click", () => refreshHistory(historyPage + 1));

  function historyActionsBlocked() {
    return historyChanging || historyNeedsRefresh || els.historyList.getAttribute("aria-busy") === "true";
  }

  function updateHistoryActions() {
    const blocked = historyActionsBlocked();
    els.clearHistoryBtn.disabled = blocked;
    reviewStart.disabled = blocked || !historyGeneration || !pageFavorites.length;
    for (const button of els.historyList.querySelectorAll(".history-star-btn, .history-del-btn")) {
      button.disabled = blocked || !historyGeneration;
    }
  }

  async function changeHistory(payload, generation, message) {
    if (!generation || generation !== historyGeneration || historyActionsBlocked()) return;
    historyChanging = true;
    updateHistoryActions();
    resetClearConfirm();
    const request = historyRequest;
    try {
      const response = await postGuardedChange("/api/history/commit", payload, generation, 15000);
      if (guardedWriteUnsupported(response)) {
        showToast(guardedWriteUnavailable, true);
      } else if (response.status === 409) {
        showToast("工作台服务已重启，正在刷新历史记录。请核对后重试。", true);
      } else {
        if (!response.ok) throw new Error();
        const result = await response.json();
        if (result.generation !== generation || typeof result.ok !== "boolean") throw new Error();
        if (result.ok) showToast(message);
        else showToast("该记录已不存在，正在刷新历史记录。", true);
      }
    } catch {
      showToast("历史操作结果未确认，请核对记录。", true);
    } finally {
      // The latest search may have read before the mutation committed. Read again
      // before enabling writes, without replacing a newer page with the old one.
      historyNeedsRefresh = true;
      const page = payload.action === "clear_unstarred" && request === historyRequest ? 1 : requestedHistoryPage;
      await refreshHistory(page);
      historyChanging = false;
      updateHistoryActions();
      if (persistent && !review.open) loadReview();
    }
  }

  async function refreshHistory(page = 1, fallback = false) {
    const request = ++historyRequest;
    requestedHistoryPage = page;
    els.historyList.setAttribute("aria-busy", "true");
    updateHistoryActions();
    let rendered = false;
    let readingSnapshot = false;
    let generation = null;
    try {
      const params = new URLSearchParams();
      if (page > 1) params.set("page", String(page));
      if (state.historyQuery) params.set("q", state.historyQuery);
      if (state.historyStarredOnly) params.set("starred", "1");
      const qs = params.toString();
      const resp = await fetch(qs ? `/api/history?${qs}` : "/api/history", {
        cache: "no-store", credentials: "omit", redirect: "error", signal: AbortSignal.timeout(10000),
      });
      if (!resp.ok) throw new Error("History unavailable");
      readingSnapshot = true;
      const data = await resp.json();
      if (request !== historyRequest) return;
      const items = data.items;
      if (!Array.isArray(items) || items.some(item => !Number.isSafeInteger(item?.id) || item.id <= 0 ||
          typeof item.source_text !== "string" || typeof item.translation !== "string" ||
          typeof item.starred !== "boolean")) throw new Error("Invalid history list");
      const temporary = data.persistent === false;
      // A deletion may empty the last page. Keep the displayed page's generation
      // until the fallback page succeeds.
      if (!items.length && page > 1) return refreshHistory(fallback ? 1 : page - 1, true);
      generation = readHistoryGeneration(data);
      const storage = temporary
        ? "临时模式：记录、星标和翻译缓存仅在本次服务运行期间保留。跟读进度另存本机。"
        : data.persistent ? "SQLite 跨重启持久化，收藏项免于清理" : "";
      document.getElementById("history-storage").textContent = generation ? storage : `${storage} ${guardedWriteUnavailable}`.trim();
      historyPage = page;
      pageFavorites = items.filter(item => item.starred && item.translation);
      reviewStart.textContent = `复习本页收藏（${pageFavorites.length}）`;
      historyPages.hidden = page === 1 && !data.has_more;
      historyPrev.disabled = page === 1;
      historyNext.disabled = !data.has_more;
      document.getElementById("history-page").textContent = `第 ${page} 页 · 本页 ${items.length} 条`;
      const seen = (page - 1) * (data.page_size || items.length) + items.length;
      els.historyCount.textContent = data.has_more ? `${seen}+` : String(seen);
      els.historyList.textContent = "";

      if (!items.length) {
        const li = document.createElement("li");
        li.className = "telemetry-text";
        li.textContent =
          state.historyQuery || state.historyStarredOnly
            ? "未找到匹配的互译记录。"
            : "暂无记录。悬浮窗或工作台的互译结果将显示在这里。";
        els.historyList.appendChild(li);
        rendered = true;
        return;
      }

      for (const item of items) {
        const li = document.createElement("li");
        li.className = "history-row";

        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "history-item-btn";

        const meta = document.createElement("div");
        meta.className = "history-meta";
        const dirText = item.direction === "zh2en" ? "中→英" : "英→中";
        const mdLabel = item.is_markdown ? " · MD" : "";
        const starLabel = item.starred ? " · 已收藏" : "";
        meta.textContent = `${item.gear}档${mdLabel} · ${dirText} · ${item.cached ? "缓存" : `${(item.duration_ms / 1000).toFixed(2)}s`}${starLabel}`;

        const src = document.createElement("span");
        src.className = "history-src";
        src.textContent = item.source_text.replace(/\s+/g, " ").slice(0, 120);

        const dst = document.createElement("span");
        dst.className = "history-dst";
        dst.textContent = item.translation.replace(/\s+/g, " ").slice(0, 160);

        btn.append(meta, src, dst);
        btn.addEventListener("click", () => {
          discardActiveTranslation();
          els.sourceInput.value = item.source_text;
          updateCounter();
          setGear(item.gear, false);
          renderResult(item);
          if (!state.sourcePreview) els.sourceInput.focus();
        });

        const actions = document.createElement("div");
        actions.className = "history-actions";

        const copyBtn = document.createElement("button");
        copyBtn.type = "button";
        copyBtn.className = "history-icon-btn";
        copyBtn.setAttribute("aria-label", "复制此条译文");
        copyBtn.title = "复制此条译文";
        copyBtn.innerHTML =
          '<svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true" focusable="false"><rect x="5" y="5" width="8.5" height="9" rx="1.6" stroke="currentColor" stroke-width="1.5"/><path d="M3 10.5V3.6A1.6 1.6 0 0 1 4.6 2h6.4" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg>';
        copyBtn.addEventListener("click", () => copyToClipboard(item.translation, "历史译文"));

        const starBtn = document.createElement("button");
        starBtn.type = "button";
        starBtn.disabled = true;
        starBtn.className = `history-icon-btn history-star-btn${item.starred ? " is-starred" : ""}`;
        starBtn.setAttribute("aria-pressed", String(Boolean(item.starred)));
        starBtn.setAttribute("aria-label", item.starred ? "取消收藏此记录" : "收藏此记录");
        starBtn.title = item.starred ? "取消收藏" : "收藏此条";
        starBtn.innerHTML = `<svg width="15" height="15" viewBox="0 0 16 16" fill="${item.starred ? "currentColor" : "none"}" aria-hidden="true" focusable="false"><path d="M8 1.8l1.9 3.85 4.25.62-3.08 3 .73 4.23L8 11.5l-3.8 2 .73-4.23-3.08-3 4.25-.62L8 1.8z" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/></svg>`;
        starBtn.addEventListener("click", async () => {
          if (!generation || typeof item.id !== "number") return;
          const nextStar = !item.starred;
          await changeHistory({ action: "star", id: item.id, starred: nextStar }, generation,
            nextStar ? (temporary ? "已临时收藏，服务重启后失效" : "已加入收藏") : "已取消收藏");
        });

        const delBtn = document.createElement("button");
        delBtn.type = "button";
        delBtn.disabled = true;
        delBtn.className = "history-icon-btn history-del-btn";
        delBtn.setAttribute("aria-label", "删除此条记录");
        delBtn.title = "删除此条记录";
        delBtn.innerHTML =
          '<svg width="13" height="13" viewBox="0 0 12 12" fill="none" aria-hidden="true" focusable="false"><path d="M2.5 2.5 9.5 9.5M9.5 2.5 2.5 9.5" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>';
        delBtn.addEventListener("click", async () => {
          if (!generation || typeof item.id !== "number") return;
          await changeHistory({ action: "delete", id: item.id }, generation, "已删除该条记录");
        });

        actions.append(copyBtn, starBtn, delBtn);
        li.append(btn, actions);
        els.historyList.appendChild(li);
      }
      rendered = true;
    } catch {
      if (request === historyRequest) {
        // A bad snapshot may carry a new generation while the old rows are still visible.
        if (readingSnapshot) {
          historyNeedsRefresh = true;
          resetClearConfirm();
        }
        showToast(historyNeedsRefresh
          ? "互译记录加载失败。请重新打开当前列表后再操作。" : "互译记录加载失败，请重试");
      }
    } finally {
      if (request === historyRequest) {
        if (rendered) {
          if (historyGeneration !== generation) resetClearConfirm();
          historyGeneration = generation;
          historyNeedsRefresh = false;
        }
        els.historyList.removeAttribute("aria-busy");
        updateHistoryActions();
      }
    }
  }

  function readSettingsFormSnapshot() {
    return {
      fallback_enabled: els.fallbackEnabled.checked,
      antigravity_enabled: els.agyEnabled.checked,
      fallback_url: els.fallbackUrl.value.trim(),
      fallback_model: els.fallbackModel.value.trim(),
      fallback_clear_key: els.fallbackClear.checked,
      hotkey_selection: els.setHkSel ? els.setHkSel.value.trim() : "",
      hotkey_input: els.setHkInp ? els.setHkInp.value.trim() : "",
      gear1_model: els.setG1Model ? els.setG1Model.value.trim() : "",
      gear2_model: els.setG2Model ? els.setG2Model.value.trim() : "",
      auto_copy_gear1: Boolean(els.setAutoCopy && els.setAutoCopy.checked),
      launch_at_startup: Boolean(els.setLaunchStartup && els.setLaunchStartup.checked),
    };
  }

  function updateSettingsDirtyState() {
    if (!els.settingsDirtyBadge || !state.savedSettings) return;
    const cur = readSettingsFormSnapshot();
    const dirty = Object.keys(state.savedSettings).some((k) => cur[k] !== state.savedSettings[k]);
    els.settingsDirtyBadge.hidden = !dirty && !els.fallbackKey.value;
  }

  let testRevision = 0;
  function resetFallbackTest() {
    testRevision++;
    els.fallbackResult.textContent = "";
  }

  async function testFallback() {
    const revision = ++testRevision;
    const { fallback_url, fallback_model, fallback_clear_key } = readSettingsFormSnapshot();
    if (!fallback_url || !fallback_model) {
      els.fallbackResult.textContent = "请先填写 API 地址和模型名称";
      (!fallback_url ? els.fallbackUrl : els.fallbackModel).focus();
      return;
    }
    els.fallbackTest.disabled = true;
    els.fallbackTest.textContent = "测试中…";
    els.fallbackResult.textContent = "";
    try {
      const resp = await verifiedPost("/api/settings/test-fallback", JSON.stringify({
        fallback_url, fallback_model, fallback_clear_key, fallback_key: els.fallbackKey.value.trim(),
      }));
      const data = await resp.json();
      if (revision !== testRevision) return;
      els.fallbackResult.textContent = resp.ok && data.ok
        ? `连接成功 · ${fallback_model} · ${data.duration_ms} ms`
        : data.error || `测试失败 (HTTP ${resp.status})`;
    } catch {
      if (revision === testRevision) els.fallbackResult.textContent = "测试失败，请检查工作台服务是否运行";
    } finally {
      els.fallbackTest.disabled = false;
      els.fallbackTest.textContent = "测试连接";
    }
  }

  function showFallbackSettings(cfg) {
    resetFallbackTest();
    els.fallbackEnabled.checked = Boolean(cfg.fallback_enabled);
    els.agyEnabled.checked = Boolean(cfg.antigravity_enabled);
    els.fallbackUrl.value = cfg.fallback_url || "";
    els.fallbackModel.value = cfg.fallback_model || "";
    els.fallbackKey.value = "";
    els.fallbackKey.placeholder = cfg.fallback_has_key ? "已保存，留空保留" : "无需鉴权可留空";
    els.fallbackClearRow.hidden = !cfg.fallback_has_key;
    els.fallbackClear.checked = false;
  }

  async function refreshSettings() {
    try {
      const resp = await fetch("/api/settings");
      if (!resp.ok) return;
      const cfg = await resp.json();
      showFallbackSettings(cfg);
      if (els.setHkSel) els.setHkSel.value = cfg.hotkey_selection || "Alt+Q";
      if (els.setHkInp) els.setHkInp.value = cfg.hotkey_input || "Alt+Shift+Q";
      if (els.setG1Model) els.setG1Model.value = cfg.gear1_model || state.models.g1;
      if (els.setG2Model) els.setG2Model.value = cfg.gear2_model || state.models.g2;
      if (els.setAutoCopy) els.setAutoCopy.checked = Boolean(cfg.auto_copy_gear1);
      if (els.setLaunchStartup) els.setLaunchStartup.checked = Boolean(cfg.launch_at_startup);
      state.savedSettings = readSettingsFormSnapshot();
      updateSettingsDirtyState();
    } catch {
      /* ignore transient */
    }
  }

  function setShelfCollapsed(collapsed, persist = true) {
    const isCollapsed = Boolean(collapsed);
    if (els.shelf) els.shelf.classList.toggle("is-collapsed", isCollapsed);
    if (els.shelfBody) els.shelfBody.hidden = isCollapsed;
    if (els.toggleShelfBtn) {
      els.toggleShelfBtn.setAttribute("aria-expanded", String(!isCollapsed));
      els.toggleShelfBtn.textContent = isCollapsed ? "展开面板" : "收起面板";
    }
    if (persist) {
      try {
        window.localStorage.setItem("tc_shelf_collapsed", isCollapsed ? "1" : "0");
      } catch {
        /* ignore storage restrictions */
      }
    }
  }

  const learning = document.getElementById("panel-learning");
  const learn = key => document.getElementById("learn-" + key);
  let learnVersion = 0;
  let goalDirty = false;
  let savingGoal = false;
  async function refreshLearning(goal) {
    if (savingGoal) return;
    const version = ++learnVersion;
    const write = goal !== undefined;
    const input = learn("goal");
    if (write) savingGoal = input.disabled = true;
    try {
      const response = await fetch("/api/learning", write ? {
        method: "POST", headers: {"Content-Type":"application/json"}, body: JSON.stringify({goal})
      } : {cache: "no-store"});
      if (!response.ok) throw new Error();
      const data = await response.json();
      if (version !== learnVersion) return;
      const today = data.days.at(-1);
      if (write) goalDirty = false;
      if (!goalDirty && (write || document.activeElement !== input)) input.value = data.goal;
      learn("count").textContent = today.total + " / " + data.goal + " 项";
      learn("meter").max = data.goal;
      learn("meter").value = today.total;
      learn("detail").textContent = "跟读 " + today.practice + " · 记住了 " + today.known + " · 还要练 " + today.retry +
        " · 发音 " + (today.shadow || 0) + " · 盲听 " + (today.listening || 0) + " · 听写 " + (today.dictation || 0) + " · 复述 " + (today.recall || 0);
      const left = Math.max(0, data.goal - today.total);
      learn("status").textContent = (write ? "已保存 · " : "") + (left ? "今天还差 " + left + " 项" : "今日目标已达成");
      learn("stats").textContent = "连续学习 " + data.streak + " 天 · 累计 " + data.lifetime + " 项";
      learn("saved").textContent = "收藏 " + data.favorites + " 条 · 本轮待练 " + data.pending + " 条";
      learn("week").textContent = "近七天 · " + data.days.reduce((s,d) => s+d.total, 0) + " 项";
      const peak = Math.max(1, ...data.days.map(d => d.total));
      learn("chart").replaceChildren(...data.days.map((day, index) => {
        const col = document.createElement("div");
        const bar = document.createElement("i");
        bar.style.height = (day.total / peak * 76 + 2) + "px";
        col.title = day.day + " · 训练 " + (day.practice + (day.completed || 0)) + " · 复习 " + (day.known + day.retry);
        col.append(String(day.total), bar, index === 6 ? "今天" : day.day.slice(5).replace("-", "/"));
        return col;
      }));
    } catch {
      if (version === learnVersion) learn("status").textContent = write ? "目标未保存，请重试" : "无法读取学习记录";
    } finally {
      if (write) savingGoal = input.disabled = false;
    }
  }
  learn("goal").addEventListener("input", () => { goalDirty = true; });
  learn("form").addEventListener("submit", e => {
    e.preventDefault();
    refreshLearning(learn("goal").valueAsNumber);
  });
  learn("review").addEventListener("click", () => selectTab("history"));
  learn("train").addEventListener("click", () => {
    const panel = document.getElementById("practice");
    panel.open = true;
    panel.scrollIntoView({block:"center"});
  });
  setInterval(() => { if (!document.hidden && !learning.hidden) refreshLearning(); }, 5000);

  function selectTab(tabName, reloadSettings = true) {
    setShelfCollapsed(false, true);
    const tabs = [
      { key: "learning", tab: document.getElementById("tab-learning"), panel: learning, hint: "三端训练与收藏复习 · 本机统计" },
      { key: "glossary", tab: els.tabGlossary, panel: els.panelGlossary, hint: "改动直接写入 glossary.json，悬浮窗与工作台即时同步" },
      { key: "history", tab: els.tabHistory, panel: els.panelHistory, hint: "支持关键词检索与星标收藏，点击任意记录一键回填" },
      { key: "settings", tab: els.tabSettings, panel: els.panelSettings, hint: "直接持久化至 config.json，模型配置支持在线热切换" },
    ];
    for (const entry of tabs) {
      if (!entry.tab || !entry.panel) continue;
      const active = entry.key === tabName;
      entry.tab.classList.toggle("is-selected", active);
      entry.tab.setAttribute("aria-selected", String(active));
      entry.tab.tabIndex = active ? 0 : -1;
      entry.panel.hidden = !active;
      if (active && els.shelfHint) {
        els.shelfHint.textContent = entry.hint;
      }
    }
    if (tabName === "history") refreshHistory();
    if (tabName === "learning") refreshLearning();
    if (tabName === "settings" && reloadSettings) refreshSettings();
  }

  // Event bindings
  els.gear1Btn.addEventListener("click", () => setGear(1, true));
  els.gear2Btn.addEventListener("click", () => setGear(2, true));
  els.upgradeGear2Btn.addEventListener("click", () => setGear(2, true));
  els.submitBtn.addEventListener("click", () => runTranslate(false));
  if (els.cancelBtn) {
    els.cancelBtn.addEventListener("click", abortActiveTranslation);
  }
  if (els.regenerateBtn) {
    els.regenerateBtn.addEventListener("click", () => runTranslate(true));
  }
  if (els.swapIoBtn) {
    els.swapIoBtn.addEventListener("click", swapOutputToInput);
  }
  if (els.toggleShelfBtn) {
    els.toggleShelfBtn.addEventListener("click", () => {
      const next = !(els.shelf && els.shelf.classList.contains("is-collapsed"));
      setShelfCollapsed(next, true);
    });
  }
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
    proof.checkInput();
    if (src) runTranslate(false);
  });

  els.copyPrimaryBtn.addEventListener("click", () => {
    if (!state.lastResult) return;
    const isMd = Boolean(state.lastResult.is_markdown);
    copyToClipboard(state.lastResult.translation, isMd ? " Markdown 源码" : "译文");
    els.copyPrimaryLabel.textContent = "已复制";
    setTimeout(() => {
      els.copyPrimaryLabel.textContent = isMd ? "复制 Markdown" : "复制译文";
    }, 1400);
  });

  els.rewarmBtn.addEventListener("click", async () => {
    await fetch("/api/warmup", { method: "POST" });
    showToast("正在后台重新预热引擎");
    refreshStatus();
  });

  document.querySelectorAll("[data-sample], [data-sample-md]").forEach((chip) => {
    chip.addEventListener("click", () => {
      const markdown = Boolean(chip.dataset.sampleMd);
      const sample = markdown ? SAMPLE_MARKDOWN : chip.dataset.sample;
      const current = els.sourceInput.value;
      if (sample !== current) {
        if (current && !window.confirm("用示例替换当前原文和译文吗？")) return;
        els.sourceInput.value = sample;
        state.direction = "auto";
        updateCounter();
      }
      if (markdown !== state.sourcePreview) setSourcePreview(markdown);
      showToast("示例已填入。点击「开始互译」或按 Ctrl+Enter 翻译。");
    });
  });

  els.tabGlossary.addEventListener("click", () => { selectTab("glossary"); refreshGlossary(); });
  els.tabHistory.addEventListener("click", () => selectTab("history"));
  document.getElementById("tab-learning").addEventListener("click", () => selectTab("learning"));
  if (els.tabSettings) {
    els.tabSettings.addEventListener("click", () => selectTab("settings"));
  }

  function focusWorkbenchSection(target) {
    target.focus({preventScroll: true});
    target.scrollIntoView({block: "start"});
  }
  for (const id of ["nav-translate", "learn-lookup"]) {
    const link = document.getElementById(id);
    link.addEventListener("click", event => {
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      focusWorkbenchSection(document.getElementById(link.hash.slice(1)));
    });
  }
  document.getElementById("nav-learn").addEventListener("click", () => {
    selectTab("learning");
    focusWorkbenchSection(document.getElementById("tab-learning"));
  });

  const tabOrder = [
    { key: "glossary", el: els.tabGlossary },
    { key: "history", el: els.tabHistory },
    { key: "learning", el: document.getElementById("tab-learning") },
    { key: "settings", el: els.tabSettings },
  ].filter((t) => Boolean(t.el));

  tabOrder.forEach((item, idx) => {
    item.el.addEventListener("keydown", (e) => {
      if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
        e.preventDefault();
        const delta = e.key === "ArrowRight" ? 1 : -1;
        const nextIdx = (idx + delta + tabOrder.length) % tabOrder.length;
        const target = tabOrder[nextIdx];
        selectTab(target.key);
        target.el.focus();
      }
    });
  });

  if (els.historySearch) {
    els.historySearch.addEventListener("input", () => {
      clearTimeout(historySearchTimer);
      historySearchTimer = setTimeout(() => {
        state.historyQuery = els.historySearch.value.trim();
        refreshHistory();
      }, 140);
    });
  }

  if (els.filterStarredBtn) {
    els.filterStarredBtn.addEventListener("click", () => {
      state.historyStarredOnly = !state.historyStarredOnly;
      els.filterStarredBtn.setAttribute("aria-pressed", String(state.historyStarredOnly));
      refreshHistory();
    });
  }

  if (els.settingsForm) {
    els.fallbackTest.addEventListener("click", testFallback);
    for (const field of [els.fallbackUrl, els.fallbackModel, els.fallbackKey, els.fallbackClear]) {
      field.addEventListener("input", resetFallbackTest);
    }
    els.settingsForm.addEventListener("input", updateSettingsDirtyState);
    els.settingsForm.addEventListener("change", updateSettingsDirtyState);
    els.settingsForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const payload = readSettingsFormSnapshot();
      try {
        const resp = await verifiedPost("/api/settings", JSON.stringify({
          ...payload, fallback_key: els.fallbackKey.value.trim(),
        }));
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok) {
          showToast(data.error || `保存失败 (HTTP ${resp.status})`, true);
          return;
        }
        state.models.g1 = payload.gear1_model || state.models.g1;
        state.models.g2 = payload.gear2_model || state.models.g2;
        showFallbackSettings(data.settings);
        state.savedSettings = readSettingsFormSnapshot();
        updateSettingsDirtyState();
        els.modelTelemetry.textContent =
          state.gear === 1 ? `1档：${state.models.g1}` : `2档：${state.models.g2}`;
        els.hotkeySummary.textContent = `桌面全局热键：${payload.hotkey_selection} 选中即译 · ${payload.hotkey_input} 输入互译`;
        refreshStatus();
        showToast("运行设置已保存并热生效");
      } catch (err) {
        showToast(`保存失败：${err.message}`, true);
      }
    });
  }

  els.glossaryForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const src = els.glsSrc.value.trim();
    const tgt = els.glsTgt.value.trim();
    if (!src || !tgt) return;
    const nextTerms = { ...(state.glossary.terms || {}), [src]: tgt };
    if (!await saveGlossary(nextTerms, state.glossary.do_not_translate || [])) return;
    if (els.glsSrc.value.trim() !== src || els.glsTgt.value.trim() !== tgt) return;
    els.glsSrc.value = "";
    els.glsTgt.value = "";
    els.glsSrc.focus();
  });

  els.dntForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const word = els.dntInput.value.trim();
    if (!word) return;
    const nextDnt = [...(state.glossary.do_not_translate || []), word];
    if (!await saveGlossary(state.glossary.terms || {}, nextDnt)) return;
    if (els.dntInput.value.trim() !== word) return;
    els.dntInput.value = "";
  });

  function resetClearConfirm() {
    clearConfirmGeneration = null;
    clearTimeout(clearConfirmTimer);
    if (els.clearHistoryBtn) {
      els.clearHistoryBtn.textContent = "清空未收藏";
      els.clearHistoryBtn.classList.remove("is-danger-confirm");
    }
  }

  els.clearHistoryBtn.addEventListener("click", async () => {
    if (historyActionsBlocked()) return;
    if (!historyGeneration) {
      showToast("请先加载历史记录，再清空未收藏记录。", true);
      refreshHistory();
      return;
    }
    if (!clearConfirmGeneration) {
      clearConfirmGeneration = historyGeneration;
      els.clearHistoryBtn.textContent = "确认清空所有页未收藏记录？";
      els.clearHistoryBtn.classList.add("is-danger-confirm");
      clearTimeout(clearConfirmTimer);
      clearConfirmTimer = setTimeout(resetClearConfirm, 3200);
      return;
    }
    const generation = clearConfirmGeneration;
    resetClearConfirm();
    await changeHistory({ action: "clear_unstarred" }, generation, "已清空未收藏的历史记录");
  });

  document.addEventListener("keydown", (e) => {
    if (document.querySelector("dialog[open]")) return;
    if (e.key === "Escape" && tutor.controller) {
      e.preventDefault();
      abortTutor();
    } else if (e.altKey && (e.key === "a" || e.key === "A")) {
      e.preventDefault();
      runTutorAnalyze(false);
    } else if (e.key === "Escape" && els.outputLive.getAttribute("aria-busy") === "true") {
      e.preventDefault();
      abortActiveTranslation();
    } else if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault();
      runTranslate(false);
    } else if ((e.ctrlKey || e.metaKey) && e.shiftKey && (e.key === "r" || e.key === "R")) {
      e.preventDefault();
      runTranslate(true);
    } else if ((e.ctrlKey || e.metaKey) && e.shiftKey && (e.key === "s" || e.key === "S")) {
      if (state.lastResult) {
        e.preventDefault();
        swapOutputToInput();
      }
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

  // ---------------------------------------------------------------------------
  // Reading Tutor: manual grammar breakdown + context-grounded follow-up Q&A
  // ---------------------------------------------------------------------------
  const tutorEls = {
    sheet: document.getElementById("tutor-sheet"),
    latency: document.getElementById("tutor-latency"),
    analyzeBtn: document.getElementById("tutor-analyze-btn"),
    stopBtn: document.getElementById("tutor-stop-btn"),
    resetBtn: document.getElementById("tutor-reset-btn"),
    context: document.getElementById("tutor-context"),
    error: document.getElementById("tutor-error"),
    analysisCard: document.getElementById("tutor-analysis-card"),
    analysis: document.getElementById("tutor-analysis"),
    thread: document.getElementById("tutor-thread"),
    form: document.getElementById("tutor-form"),
    question: document.getElementById("tutor-question"),
    sendBtn: document.getElementById("tutor-send-btn"),
    quickChips: document.querySelectorAll("[data-ask]"),
  };

  const tutor = {
    contextKey: "",
    analysisTarget: "",
    analysisController: null,
    history: [], // [{ q, a }]
    controller: null,
  };

  function currentTutorContext() {
    const source = els.sourceInput.value.trim();
    let translation = "";
    const res = state.lastResult;
    if (res && String(res.source_text || "").trim() === source) {
      translation =
        res.gear === 2 && res.variants && res.variants.length
          ? String(res.variants[0].text || "")
          : String(res.translation || "");
    }
    return { source, translation: translation.trim() };
  }

  const grammar = {
    button: document.getElementById("grammar-btn"),
    panel: document.getElementById("grammar-panel"),
    status: document.getElementById("grammar-status"),
    text: document.getElementById("grammar-text"),
    legend: document.getElementById("grammar-legend"),
    core: document.getElementById("grammar-core"),
    next: document.getElementById("grammar-next"),
    all: document.getElementById("grammar-all"),
    sentences: [], level: 0, max: 0, key: "", controller: null,
  };
  const roleNames = {
    subject: "主语", verb: "谓语", object: "宾语", complement: "补语 / 表语",
    relative: "定语从句 / 后置定语", adverbial: "状语从句", modifier: "修饰语",
    nominal: "名词性从句", emphasis: "强调句后半部分",
  };

  const saveGrammar = document.getElementById("grammar-save");
  const saveAnalysis = document.getElementById("tutor-save");
  grammar.collect = (tokens, topic, content, context) => {
    const sentence = tokens.map(t => t.text + t.space).join("").trim();
    finals.collect("grammar", sentence, { topic, content, context });
  };
  saveGrammar.onclick = () => {
    const picker = document.getElementById("syntax-sentence");
    const { tokens, structure, clauses } = grammar.sentences[picker.selectedIndex];
    const lines = [];
    function outline(node, depth) {
      const phrase = tokens.slice(node.start, node.end).map(t => t.text + t.space).join("").trim();
      lines.push("  ".repeat(depth) + node.label + " · " + phrase);
      node.children.forEach(child => outline(child, depth + 1));
    }
    structure.children.forEach(child => outline(child, 0));
    grammar.collect(tokens, "本地结构分析", lines.join("\n"),
      ["中文语法结构树", ...clauses.map(c => c.label + " · " + c.role + " · " + c.omission)].join("\n"));
  };
  const syntax = createSyntaxTree(grammar, els.sourceInput, showGrammarLevel, verifiedPost);
  const clauseView = createClauseView(grammar, syntax);
  grammar.clearClause = clauseView.clear;

  function clearGrammar() {
    saveGrammar.disabled = true;
    clauseView.reset();
    syntax.reset();
    grammar.controller?.abort();
    grammar.controller = null;
    grammar.key = "";
    grammar.sentences = [];
    grammar.button.disabled = false;
    grammar.panel.hidden = true;
    grammar.text.replaceChildren();
    grammar.legend.replaceChildren();
  }

  function showGrammarLevel(level) {
    clauseView.reset();
    syntax.clearSelection();
    grammar.level = level;
    grammar.core.disabled = level === 0;
    grammar.next.disabled = grammar.all.disabled = level >= grammar.max;
    grammar.status.textContent = grammar.max === 0 ? "全文已是主干" :
      `${level === 0 ? "主干" : level === grammar.max ? "全文" : "部分展开"} · 已展开 ${level} / ${grammar.max} 层`;
    grammar.text.replaceChildren();
    grammar.legend.replaceChildren();
    const roles = new Set();
    for (const [index, sentence] of grammar.sentences.entries()) {
      const { tokens } = sentence;
      const line = document.createElement("p");
      const links = clauseView.prepare(sentence, index, line);
      let previous, skipped = false;
      for (const [i, token] of tokens.entries()) {
        if (token.level > level) {
          skipped = true;
          continue;
        }
        if (previous) {
          const gap = /^[,.;:!?%)]$/.test(token.text) ? "" : " ";
          line.append(skipped ? gap : previous.space);
        }
        skipped = false;
        const word = document.createElement("span");
        word.textContent = token.text;
        word.dataset.index = i;
        const link = links[i];
        const role = link?.kind || token.role;
        if (roleNames[role]) {
          roles.add(role);
          word.dataset.role = role;
          word.title = `${link?.label || roleNames[role]} · ${token.lemma} · ${token.pos} · ${token.dep} → ${token.head}`;
          if (link) {
            word.className = "clause-word";
            word.onclick = link.select;
          }
        }
        line.append(word);
        previous = token;
      }
      grammar.text.append(line);
    }
    for (const [role, name] of Object.entries(roleNames)) {
      if (!roles.has(role)) continue;
      const label = document.createElement("span");
      label.dataset.role = role;
      label.textContent = name;
      grammar.legend.append(label);
    }
  }

  grammar.core.onclick = () => showGrammarLevel(0);
  grammar.next.onclick = () => showGrammarLevel(grammar.level + 1);
  grammar.all.onclick = () => showGrammarLevel(grammar.max);
  grammar.button.onclick = async () => {
    const { source, translation } = syncTutorContext();
    if (!source) {
      els.sourceInput.focus();
      showToast("请先输入英文，或将中文译成英文");
      return;
    }
    clearGrammar();
    const controller = new AbortController();
    grammar.controller = controller;
    grammar.direction = state.direction;
    grammar.key = JSON.stringify([source, translation, state.direction]);
    grammar.panel.hidden = false;
    grammar.button.disabled = grammar.core.disabled = grammar.next.disabled = grammar.all.disabled = true;
    grammar.status.textContent = "正在本地分析，首次加载模型可能需要几秒…";
    try {
      const response = await verifiedPost("/api/grammar",
        JSON.stringify({ text: source, translation, direction: state.direction }), controller.signal);
      const data = await response.json();
      if (controller.signal.aborted) return;
      if (!response.ok || !data.sentences?.length) throw new Error(data.error || "未识别到英文句子");
      grammar.sentences = data.sentences;
      grammar.max = Math.max(...data.sentences.flatMap(s => s.tokens.map(t => t.level)));
      showGrammarLevel(grammar.max);
      syntax.prepare({ text: source, translation, direction: state.direction });
      saveGrammar.disabled = false;
    } catch (error) {
      if (!controller.signal.aborted) grammar.status.textContent = error.message;
    } finally {
      if (grammar.controller === controller) grammar.button.disabled = false;
    }
  };

  function syncTutorContext() {
    pronunciation.sync();
    const { source, translation } = currentTutorContext();
    if (grammar.key && grammar.key !== JSON.stringify([source, translation, state.direction])) clearGrammar();
    const target = state.effectiveDirection === "zh2en" && translation ? translation : source;
    if (tutor.analysisTarget && (source !== tutor.contextKey || tutor.analysisTarget !== target)) {
      if (tutor.controller && tutor.controller === tutor.analysisController) {
        tutor.controller.abort();
        tutor.controller = null;
        setTutorBusy(false);
      }
      tutor.analysisTarget = "";
      tutor.analysisController = null;
      tutorEls.analysisCard.hidden = saveAnalysis.hidden = true;
      tutorEls.analysis.textContent = "";
      saveAnalysis.onclick = null;
      if (!tutor.controller) tutorEls.latency.textContent = "手动触发";
    }
    if (source !== tutor.contextKey) {
      if (tutor.controller) {
        tutor.controller.abort();
        tutor.controller = null;
        setTutorBusy(false);
      }
      // New source text: start a fresh conversation bound to it
      tutor.contextKey = source;
      tutorEls.latency.textContent = "手动触发";
      tutor.history = [];
      tutorEls.thread.textContent = "";
      tutorEls.analysis.textContent = "";
      tutorEls.analysisCard.hidden = true;
      tutorEls.error.hidden = true;
    }
    if (!source) {
      tutorEls.context.textContent = "输入英文或翻译中文后，可进行本地结构分析或 AI 精讲。";
    } else {
      const flat = source.replace(/\s+/g, " ");
      const preview = flat.length > 160 ? `${flat.slice(0, 157)}…` : flat;
      tutorEls.context.textContent = `上下文：${preview}${translation ? " · 已附带译文" : ""}`;
    }
    return { source, translation };
  }

  function setTutorBusy(busy, label = "") {
    tutorEls.analyzeBtn.disabled = busy;
    tutorEls.sendBtn.disabled = busy;
    tutorEls.stopBtn.hidden = !busy;
    tutorEls.quickChips.forEach((chip) => {
      chip.disabled = busy;
    });
    if (label) tutorEls.latency.textContent = label;
  }

  function showTutorError(message) {
    tutorEls.error.textContent = message;
    tutorEls.error.hidden = false;
    tutorEls.latency.textContent = "异常";
  }

  async function streamTutor(url, payload, controller, onDelta) {
    const resp = await verifiedPost(url, JSON.stringify(payload), controller.signal);
    return readTranslationStream(resp, controller.signal, (ev) => onDelta(ev.text || ""));
  }

  function startTutorRequest() {
    if (tutor.controller) tutor.controller.abort();
    tutor.controller = new AbortController();
    return tutor.controller;
  }

  function formatTutorLatency(res) {
    if (!res) return "完成";
    if (res.cached) return "0ms 缓存命中";
    return `${((res.duration_ms || 0) / 1000).toFixed(2)}s`;
  }

  async function runTutorAnalyze(bypassCache = false) {
    const { source, translation } = syncTutorContext();
    if (!source) {
      els.sourceInput.focus();
      showToast("请先输入或粘贴要解读的英文句子");
      return;
    }
    tutorEls.error.hidden = true;
    tutorEls.analysisCard.hidden = false;
    saveAnalysis.hidden = true;
    renderSkeleton(tutorEls.analysis);
    setTutorBusy(true, "语法拆解中…");
    tutorEls.sheet.scrollIntoView({ behavior: "smooth", block: "start" });
    const controller = startTutorRequest();
    tutor.analysisController = controller;
    tutor.analysisTarget = state.effectiveDirection === "zh2en" && translation ? translation : source;
    try {
      const res = await streamTutor(
        "/api/analyze/stream",
        { text: source, translation, direction: state.direction, bypass_cache: Boolean(bypassCache) },
        controller,
        (partial) => MD.renderMarkdown(tutorEls.analysis, partial, { streaming: true, onCopyCode: handleCopyCodeBlock })
      );
      if (tutor.controller !== controller) return;
      if (res) {
        MD.renderMarkdown(tutorEls.analysis, res.markdown, { streaming: false, onCopyCode: handleCopyCodeBlock });
        saveAnalysis.hidden = !res.markdown || !/[a-z]/i.test(res.target_text || "");
        saveAnalysis.onclick = () => finals.collect("grammar", res.target_text, {
          topic: "AI 语法精讲", content: "长难句拆解", context: "AI 语法精讲",
          generated: res.markdown, model: res.model,
        });
        tutorEls.latency.textContent = `拆解 · ${formatTutorLatency(res)}`;
      }
    } catch (err) {
      if (tutor.controller !== controller) return;
      if (err.name === "AbortError") {
        tutorEls.latency.textContent = "已中止";
      } else {
        showTutorError(`语法拆解失败：${err.message}`);
      }
    } finally {
      if (tutor.controller === controller) {
        tutor.controller = null;
        setTutorBusy(false);
      }
    }
  }

  function appendTutorMessage(role, text) {
    const li = document.createElement("li");
    li.className = `tutor-msg ${role === "user" ? "is-user" : "is-ai"}`;
    const tag = document.createElement("span");
    tag.className = "tutor-msg-role";
    tag.textContent = role === "user" ? "你" : "AI 助教";
    const body = document.createElement("div");
    if (role === "user") {
      body.textContent = text;
    } else {
      body.className = "md-root";
      renderSkeleton(body);
    }
    li.append(tag, body);
    tutorEls.thread.appendChild(li);
    return body;
  }

  async function runTutorAsk(question, proofText = "", mistake = null) {
    const q = String(question || "").trim();
    if (!q) {
      tutorEls.question.focus();
      return;
    }
    const { source, translation } = syncTutorContext();
    if (!source) {
      els.sourceInput.focus();
      showToast("请先在原文框输入要提问的文本");
      return;
    }
    tutorEls.error.hidden = true;
    const english = state.effectiveDirection === "zh2en" && translation ? translation : source;
    if (!proofText) tutorEls.question.value = "";
    appendTutorMessage("user", q);
    const answerBody = appendTutorMessage("ai", "");
    answerBody.scrollIntoView({ behavior: "smooth", block: "nearest" });
    setTutorBusy(true, "思考中…");

    let lastPartial = "";
    const controller = startTutorRequest();
    try {
      const res = await streamTutor(
        "/api/ask/stream",
        { context: proofText || source, translation: proofText ? "" : translation,
          question: q, history: proofText ? [] : tutor.history.slice(-6) },
        controller,
        (partial) => {
          lastPartial = partial;
          MD.renderMarkdown(answerBody, partial, { streaming: true, onCopyCode: handleCopyCodeBlock });
        }
      );
      if (tutor.controller !== controller) return;
      const answer = res.answer;
      MD.renderMarkdown(answerBody, answer, { streaming: false, onCopyCode: handleCopyCodeBlock });
      if (answer && (mistake || /[a-z]/i.test(english))) {
        const save = document.createElement("button");
        save.type = "button";
        save.className = "btn-subtle save-study";
        save.setAttribute("aria-haspopup", "dialog");
        save.textContent = mistake ? "连同解释加入错题本" : "问答加入语法本";
        save.onclick = () => {
          const ai = { generated: answer, model: res.model };
          if (mistake) finals.collect("mistake", mistake.source, { ...mistake.details, ...ai });
          else finals.collect("grammar", english, { ...ai, topic: "AI 追问 · " + q, content: q, context: "AI 助教问答" });
        };
        answerBody.after(save);
      }
      if (answer) tutor.history.push({ q, a: answer });
      tutorEls.latency.textContent = `回答 · ${formatTutorLatency(res)}`;
    } catch (err) {
      if (tutor.controller !== controller) return;
      if (err.name === "AbortError") {
        if (lastPartial) {
          MD.renderMarkdown(answerBody, lastPartial, { streaming: false });
          answerBody.append("（已中止）");
        } else {
          answerBody.textContent = "（已中止）";
        }
        tutorEls.latency.textContent = "已中止";
      } else {
        answerBody.textContent = "（回答失败）";
        showTutorError(`提问失败：${err.message}`);
      }
    } finally {
      if (tutor.controller === controller) {
        tutor.controller = null;
        setTutorBusy(false);
      }
    }
  }

  function abortTutor() {
    if (!tutor.controller) return;
    tutor.controller.abort();
  }

  tutorEls.analyzeBtn.addEventListener("click", (e) => runTutorAnalyze(e.shiftKey));
  tutorEls.stopBtn.addEventListener("click", abortTutor);
  tutorEls.resetBtn.addEventListener("click", () => {
    clearGrammar();
    abortTutor();
    tutor.contextKey = "\u0000";
    syncTutorContext();
    tutorEls.latency.textContent = "手动触发";
    showToast("已清空解读与对话");
  });
  tutorEls.form.addEventListener("submit", (e) => {
    e.preventDefault();
    runTutorAsk(tutorEls.question.value);
  });
  tutorEls.question.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing && !e.ctrlKey && !e.metaKey) {
      e.preventDefault();
      runTutorAsk(tutorEls.question.value);
    }
  });
  tutorEls.quickChips.forEach((chip) => {
    chip.addEventListener("click", () => runTutorAsk(chip.dataset.ask));
  });

  const proof = createProofreader({
    input: els.sourceInput, state, renderResult, showToast,
    collect: finals.collect,
    explain(question, excerpt, mistake) {
      if (tutor.controller) return showToast("请等待当前 AI 回答完成，或先停止回答");
      runTutorAsk(question, excerpt, mistake);
    },
  });

  const pronunciation = setupPronunciation(speech, () => {
    const { source, translation } = currentTutorContext();
    return detectClientDirection(source) === "zh2en" ? translation : source;
  }, finals.collect, verifiedPost);

  function collectEnglish(kind) {
    const { source, translation } = currentTutorContext();
    const englishSource = state.effectiveDirection === "en2zh";
    const english = englishSource ? source : translation;
    const chinese = englishSource ? translation : source;
    const selection = window.getSelection();
    const region = selection?.anchorNode?.parentElement?.closest("#grammar-text, .variant-body, #gear1-prose, #source-preview, .syntax-node span");
    const input = els.sourceInput;
    const excerpt = region && region.contains(selection.focusNode) ? selection.toString().trim() :
      englishSource ? input.value.slice(input.selectionStart, input.selectionEnd).trim() : "";
    const text = excerpt || english;
    if (!text || !/[a-z]/i.test(text)) return finals.collect(kind, "");
    if (kind === "word" && /\s/.test(text)) {
      if (excerpt) return showToast("请选择一个英文单词，短语可用「收录表达」");
      return finals.collect(kind, "");
    }
    const context = kind !== "sentence" && excerpt && excerpt !== english ? (region?.textContent || english) : "";
    finals.collect(kind, text, {
      content: text === english ? chinese : "",
      context: context.length <= 10000 ? context : "",
    });
  }
  for (const kind of ["word", "sentence", "expression"]) {
    const button = document.getElementById("material-" + kind);
    button.onmousedown = e => e.preventDefault();
    button.onclick = () => collectEnglish(kind);
  }

  // Boot
  try {
    if (window.localStorage.getItem("tc_shelf_collapsed") === "1") {
      setShelfCollapsed(true, false);
    }
  } catch {
    /* ignore */
  }
  updateCounter();
  syncTutorContext();
  refreshStatus();
  refreshGlossary();
  loadReview();
  refreshHistory();
  refreshSettings();
  window.chrome?.webview?.addEventListener("message", ({data}) => {
    if (typeof data?.source !== "string") return;
    if ((els.sourceInput.value || state.lastResult || state.abortController) &&
        !window.confirm("桌面工作台发来了内容。替换当前原文和译文吗？")) return;
    discardActiveTranslation();
    els.sourceInput.value = data.source;
    updateCounter();
    const normalize = text => text.trim().replace(/\r\n?/g, "\n");
    if (typeof data.answer?.source_text === "string" &&
        normalize(data.answer.source_text) === normalize(data.source)) {
      if (data.answer.gear === 2 && typeof data.answer.variants?.[0]?.text === "string")
        data.answer.translation = data.answer.variants[0].text;
      setGear(data.answer.gear, false);
      renderResult(data.answer);
    }
  });
  setInterval(refreshStatus, 4000);
})();
