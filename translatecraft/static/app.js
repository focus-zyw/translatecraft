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
  let clearConfirmPending = false;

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
    if (els.regenerateBtn && els.outputLive.getAttribute("aria-busy") !== "true") {
      els.regenerateBtn.disabled = !trimmed && !state.lastResult;
    }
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
    syncTutorContext();
  }

  async function runTranslate(bypassCache = false) {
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
    state.userAborted = false;
    state.lastResult = null;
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
      const resp = await fetch("/api/translate/stream", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          text,
          gear: state.gear,
          direction: state.direction,
          bypass_cache: Boolean(bypassCache),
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
      if (err.name === "AbortError") {
        if (state.userAborted) {
          els.latencyBadge.textContent = "已中止";
          if (!state.lastResult && !state.lastStreamRaw) {
            els.gear1View.hidden = true;
            els.gear2View.hidden = true;
            els.emptyState.hidden = false;
          }
          showToast("已中止当前互译");
        }
      } else {
        els.errorBanner.textContent = `翻译失败：${err.message}`;
        els.errorBanner.hidden = false;
        els.latencyBadge.textContent = "异常";
      }
    } finally {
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
      const params = new URLSearchParams();
      if (state.historyQuery) params.set("q", state.historyQuery);
      if (state.historyStarredOnly) params.set("starred", "1");
      const qs = params.toString();
      const resp = await fetch(qs ? `/api/history?${qs}` : "/api/history");
      if (!resp.ok) return;
      const data = await resp.json();
      const items = data.items || [];
      els.historyCount.textContent = String(items.length);
      els.historyList.textContent = "";

      if (!items.length) {
        const li = document.createElement("li");
        li.className = "telemetry-text";
        li.textContent =
          state.historyQuery || state.historyStarredOnly
            ? "未找到匹配的互译记录。"
            : "暂无记录。每次悬浮窗或工作台互译后会自动持久化到这里。";
        els.historyList.appendChild(li);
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
        starBtn.className = `history-icon-btn history-star-btn${item.starred ? " is-starred" : ""}`;
        starBtn.setAttribute("aria-pressed", String(Boolean(item.starred)));
        starBtn.setAttribute("aria-label", item.starred ? "取消收藏此记录" : "收藏此记录");
        starBtn.title = item.starred ? "取消收藏" : "收藏此条";
        starBtn.innerHTML = `<svg width="15" height="15" viewBox="0 0 16 16" fill="${item.starred ? "currentColor" : "none"}" aria-hidden="true" focusable="false"><path d="M8 1.8l1.9 3.85 4.25.62-3.08 3 .73 4.23L8 11.5l-3.8 2 .73-4.23-3.08-3 4.25-.62L8 1.8z" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/></svg>`;
        starBtn.addEventListener("click", async () => {
          if (typeof item.id !== "number") return;
          const nextStar = !item.starred;
          const res = await fetch("/api/history/star", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ id: item.id, starred: nextStar }),
          });
          if (res.ok) {
            refreshHistory();
            showToast(nextStar ? "已加入收藏" : "已取消收藏");
          }
        });

        const delBtn = document.createElement("button");
        delBtn.type = "button";
        delBtn.className = "history-icon-btn history-del-btn";
        delBtn.setAttribute("aria-label", "删除此条记录");
        delBtn.title = "删除此条记录";
        delBtn.innerHTML =
          '<svg width="13" height="13" viewBox="0 0 12 12" fill="none" aria-hidden="true" focusable="false"><path d="M2.5 2.5 9.5 9.5M9.5 2.5 2.5 9.5" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>';
        delBtn.addEventListener("click", async () => {
          if (typeof item.id !== "number") return;
          const res = await fetch(`/api/history?id=${encodeURIComponent(item.id)}`, {
            method: "DELETE",
          });
          if (res.ok) {
            refreshHistory();
            showToast("已删除该条记录");
          }
        });

        actions.append(copyBtn, starBtn, delBtn);
        li.append(btn, actions);
        els.historyList.appendChild(li);
      }
    } catch {
      /* ignore transient */
    }
  }

  function readSettingsFormSnapshot() {
    return {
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
    els.settingsDirtyBadge.hidden = !dirty;
  }

  async function refreshSettings() {
    try {
      const resp = await fetch("/api/settings");
      if (!resp.ok) return;
      const cfg = await resp.json();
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

  function selectTab(tabName) {
    setShelfCollapsed(false, true);
    const tabs = [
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
    if (tabName === "settings") refreshSettings();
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
    showToast("已触发后台换血预热");
    refreshStatus();
  });

  document.querySelectorAll(".sample-chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      els.sourceInput.value = chip.dataset.sampleMd ? SAMPLE_MARKDOWN : chip.dataset.sample || "";
      state.direction = "auto";
      updateCounter();
      runTranslate(false);
    });
  });

  els.tabGlossary.addEventListener("click", () => selectTab("glossary"));
  els.tabHistory.addEventListener("click", () => selectTab("history"));
  if (els.tabSettings) {
    els.tabSettings.addEventListener("click", () => selectTab("settings"));
  }

  const tabOrder = [
    { key: "glossary", el: els.tabGlossary },
    { key: "history", el: els.tabHistory },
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
    els.settingsForm.addEventListener("input", updateSettingsDirtyState);
    els.settingsForm.addEventListener("change", updateSettingsDirtyState);
    els.settingsForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const payload = readSettingsFormSnapshot();
      try {
        const resp = await fetch("/api/settings", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok) {
          showToast(data.error || `保存失败 (HTTP ${resp.status})`, true);
          return;
        }
        state.models.g1 = payload.gear1_model || state.models.g1;
        state.models.g2 = payload.gear2_model || state.models.g2;
        state.savedSettings = { ...payload };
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

  function resetClearConfirm() {
    clearConfirmPending = false;
    clearTimeout(clearConfirmTimer);
    if (els.clearHistoryBtn) {
      els.clearHistoryBtn.textContent = "清空未收藏";
      els.clearHistoryBtn.classList.remove("is-danger-confirm");
    }
  }

  els.clearHistoryBtn.addEventListener("click", async () => {
    if (!clearConfirmPending) {
      clearConfirmPending = true;
      els.clearHistoryBtn.textContent = "确认清空未收藏？";
      els.clearHistoryBtn.classList.add("is-danger-confirm");
      clearTimeout(clearConfirmTimer);
      clearConfirmTimer = setTimeout(resetClearConfirm, 3200);
      return;
    }
    resetClearConfirm();
    await fetch("/api/history", { method: "DELETE" });
    refreshHistory();
    showToast("已清空未收藏的历史记录");
  });

  document.addEventListener("keydown", (e) => {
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
    history: [], // [{ q, a }]
    controller: null,
    userAborted: false,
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

  function syncTutorContext() {
    const { source, translation } = currentTutorContext();
    if (source !== tutor.contextKey) {
      // New source text: start a fresh conversation bound to it
      tutor.contextKey = source;
      tutor.history = [];
      tutorEls.thread.textContent = "";
      tutorEls.analysis.textContent = "";
      tutorEls.analysisCard.hidden = true;
      tutorEls.error.hidden = true;
    }
    if (!source) {
      tutorEls.context.textContent = "上下文：尚未输入原文。翻译后点「语法拆解」，或直接在下方就原文提问。";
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

  async function streamTutor(url, payload, onDelta) {
    if (tutor.controller) tutor.controller.abort();
    tutor.controller = new AbortController();
    tutor.userAborted = false;
    let result = null;
    try {
      const resp = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
        signal: tutor.controller.signal,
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
          if (ev.type === "delta") onDelta(ev.text || "");
          else if (ev.type === "result") result = ev.result;
          else if (ev.type === "error") throw new Error(ev.error);
        }
      }
      return result;
    } finally {
      tutor.controller = null;
    }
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
    renderSkeleton(tutorEls.analysis);
    setTutorBusy(true, "语法拆解中…");
    tutorEls.sheet.scrollIntoView({ behavior: "smooth", block: "start" });
    try {
      const res = await streamTutor(
        "/api/analyze/stream",
        { text: source, translation, direction: state.direction, bypass_cache: Boolean(bypassCache) },
        (partial) => MD.renderMarkdown(tutorEls.analysis, partial, { streaming: true, onCopyCode: handleCopyCodeBlock })
      );
      if (res) {
        MD.renderMarkdown(tutorEls.analysis, res.markdown, { streaming: false, onCopyCode: handleCopyCodeBlock });
        tutorEls.latency.textContent = `拆解 · ${formatTutorLatency(res)}`;
      }
    } catch (err) {
      if (err.name === "AbortError") {
        tutorEls.latency.textContent = "已中止";
      } else {
        showTutorError(`语法拆解失败：${err.message}`);
      }
    } finally {
      setTutorBusy(false);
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

  async function runTutorAsk(question) {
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
    tutorEls.question.value = "";
    appendTutorMessage("user", q);
    const answerBody = appendTutorMessage("ai", "");
    answerBody.scrollIntoView({ behavior: "smooth", block: "nearest" });
    setTutorBusy(true, "思考中…");

    let lastPartial = "";
    try {
      const res = await streamTutor(
        "/api/ask/stream",
        { context: source, translation, question: q, history: tutor.history.slice(-6) },
        (partial) => {
          lastPartial = partial;
          MD.renderMarkdown(answerBody, partial, { streaming: true, onCopyCode: handleCopyCodeBlock });
        }
      );
      const answer = res ? res.answer : lastPartial;
      MD.renderMarkdown(answerBody, answer, { streaming: false, onCopyCode: handleCopyCodeBlock });
      if (answer) tutor.history.push({ q, a: answer });
      tutorEls.latency.textContent = `回答 · ${formatTutorLatency(res)}`;
    } catch (err) {
      if (err.name === "AbortError") {
        if (lastPartial) {
          MD.renderMarkdown(answerBody, lastPartial, { streaming: false });
          tutor.history.push({ q, a: lastPartial });
        } else {
          answerBody.textContent = "（已中止）";
        }
        tutorEls.latency.textContent = "已中止";
      } else {
        answerBody.textContent = "（回答失败）";
        showTutorError(`提问失败：${err.message}`);
      }
    } finally {
      setTutorBusy(false);
    }
  }

  function abortTutor() {
    if (!tutor.controller) return;
    tutor.userAborted = true;
    tutor.controller.abort();
  }

  tutorEls.analyzeBtn.addEventListener("click", (e) => runTutorAnalyze(e.shiftKey));
  tutorEls.stopBtn.addEventListener("click", abortTutor);
  tutorEls.resetBtn.addEventListener("click", () => {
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
  els.sourceInput.addEventListener("input", () => {
    clearTimeout(tutor.syncTimer);
    tutor.syncTimer = setTimeout(syncTutorContext, 400);
  });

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
  refreshHistory();
  refreshSettings();
  setInterval(refreshStatus, 4000);
})();
