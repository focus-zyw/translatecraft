"use strict";

const examNames = { cet4: "四级", cet6: "六级", ky: "考研", ielts: "雅思", toefl: "托福" };

function appendVocabulary(container, info, compact = false) {
  if (!info) return;
  const row = document.createElement("div");
  row.className = "word-profile";
  function badge(label, title, type) {
    const span = document.createElement("span");
    span.textContent = label;
    span.title = title;
    span.className = type;
    row.append(span);
  }
  if (info.lemma) badge("原形 " + info.lemma, "ECDICT 词形关联，具体词义需结合语境", "word-lemma");
  for (const tag of info.tags || []) {
    const inherited = info.inherited.includes(tag);
    badge(examNames[tag], "ECDICT 备考标签 · " + (inherited ? "来自原形 " + info.lemma : "当前词条"), "word-exam");
  }
  const freq = info.frequency;
  if (freq) badge(freq.level + (compact ? "" : " · " + freq.source + " #" + freq.rank.toLocaleString("en-US")),
    freq.word + " 在 " + freq.source + " 中的排名，数值越小越常用", "word-frequency");
  if (row.childElementCount) container.append(row);
  if (!compact && info.lemma_meaning) {
    const details = document.createElement("details");
    details.className = "word-base";
    const summary = document.createElement("summary");
    summary.textContent = "查看原形释义 · " + info.lemma;
    details.append(summary, info.lemma_meaning);
    container.append(details);
  }
}

function setupPronunciation(speech, getEnglish, collect, verifiedPost) {
  const byId = id => document.getElementById(id);
  const card = byId("ipa-card"), result = byId("ipa-result");
  const field = byId("ipa-word"), hover = byId("ipa-hover");
  const input = byId("source-input");
  const preference = byId("proof-dialect"), dialect = byId("ipa-dialect");
  const sentence = byId("ipa-sentence"), toggle = byId("ipa-sentence-btn");
  const names = { us: "美", uk: "英" };
  dialect.value = preference.value;
  const order = () => dialect.value === "uk" ? ["uk", "us"] : ["us", "uk"];
  const normalize = text => text.trim().replace(/\s+/g, " ");
  const contexts = new Map();
  let activeText = "", activeTokens = null, selected = null, sentenceId = 0;
  const dictionary = createIpaDictionary(() => {
    hide();
    if (activeTokens) renderSentence();
    if (selected?.data && !result.hidden) {
      render(result, selected.data, selected.token, selected.message, selected.contextual);
    }
  });
  function sourceLabel(source) {
    return source.replace("eSpeak NG", "eSpeak NG（推测）");
  }
  const regions = "#source-input, #source-preview, #gear1-prose, .variant-body, #grammar-text, #tutor-analysis, .syntax-node span";
  const cache = new Map();
  let timer, dismissTimer, hoverId = 0, queryId = 0;
  try { hover.checked = localStorage.getItem("tc_ipa_hover") !== "off"; } catch {}

  async function lookup(word, stillCurrent) {
    if (cache.has(word)) return cache.get(word);
    const response = await verifiedPost("/api/pronunciation", JSON.stringify({ word }), undefined, { stillCurrent });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "音标查询失败");
    if (cache.size >= 300) cache.delete(cache.keys().next().value);
    cache.set(word, data);
    return data;
  }

  function analyze(text, stillCurrent) {
    if (!contexts.has(text)) {
      const request = verifiedPost("/api/phonetics", JSON.stringify({ text }), undefined, { stillCurrent })
        .then(async response => {
          const data = await response.json();
          if (!response.ok) throw new Error(data.error || "无法生成整句音标");
          return data.tokens;
        }).catch(error => {
          if (contexts.get(text) === request) contexts.delete(text);
          throw error;
        });
      if (contexts.size >= 30) contexts.delete(contexts.keys().next().value);
      contexts.set(text, request);
    }
    return contexts.get(text);
  }

  function renderWordHeader(container, head) {
    const previous = container === result && container.firstElementChild;
    if (!previous) {
      container.replaceChildren(head);
      return;
    }
    // Keep keyboard focus and the dialog opener when delayed phonetics enrich the same word.
    const controls = Array.from(head.children);
    controls.forEach((control, index) => {
      const old = previous.children[index];
      if (!old) previous.append(control);
      else if (old.tagName === control.tagName && old.textContent === control.textContent) old.onclick = control.onclick;
      else old.replaceWith(control);
    });
    while (previous.children.length > controls.length) previous.lastElementChild.remove();
    for (const child of Array.from(container.children).slice(1)) {
      if (!child.classList.contains("ipa-meaning")) child.remove();
    }
  }

  function render(container, { word, readings, meaning, vocabulary }, token, message = "", contextual = false, context = "") {
    const head = document.createElement("div");
    head.className = "sheet-controls";
    const title = document.createElement("strong");
    title.lang = "en";
    title.textContent = word;
    head.append(title);
    for (const key of order()) {
      const play = document.createElement("button");
      play.type = "button";
      play.className = "btn-subtle";
      play.textContent = names[key] + "式朗读";
      play.title = "使用当前朗读服务和语速，读音由语音引擎决定";
      const spoken = token?.parts?.map(p => p.text).join(" ") || word;
      play.onclick = () => speech.speakWord(spoken, key === "uk" ? "en-GB" : "en-US");
      head.append(play);
    }
    const close = document.createElement("button");
    close.type = "button";
    close.className = "btn-ghost";
    close.textContent = "×";
    close.setAttribute("aria-label", "关闭音标");
    close.onclick = () => {
      if (container === card) hide();
      else { clearWord(); field.focus(); }
    };
    head.append(close);
    const edit = document.createElement("button");
    edit.type = "button";
    edit.className = "btn-ghost ipa-custom";
    edit.textContent = dictionary.has(word) ? "编辑个人发音" : "自定义发音";
    edit.onclick = () => { hide(); dictionary.open(word); };
    const current = token || { text: word, us: readings[0]?.ipa, sources: { us: readings.length ? "CMUdict" : null } };
    const save = document.createElement("button");
    save.type = "button";
    save.className = "btn-subtle ipa-save-word";
    save.textContent = "加入生词本";
    save.setAttribute("aria-haspopup", "dialog");
    save.onclick = () => {
      hide();
      collect("word", word, { content: meaning || "", context: context || (contextual ? getEnglish() : ""),
        us: dictionary.resolve(current, "us").ipa || "", uk: dictionary.resolve(current, "uk").ipa || "" });
    };
    head.insertBefore(save, container === result && !contextual ? title.nextSibling : close);
    if (vocabulary?.lemma) {
      const saveBase = document.createElement("button");
      saveBase.type = "button";
      saveBase.className = "btn-ghost ipa-save-base";
      saveBase.textContent = "收录原形 " + vocabulary.lemma;
      saveBase.onclick = () => {
        hide();
        collect("word", vocabulary.lemma, { content: vocabulary.lemma_meaning,
          context: context || (contextual ? getEnglish() : "") });
      };
      head.insertBefore(saveBase, close);
    }
    renderWordHeader(container, head);
    if (meaning && !container.querySelector(".ipa-meaning")) {
      const definition = document.createElement("div");
      definition.className = "ipa-meaning";
      definition.textContent = meaning;
      definition.title = "ECDICT 本地词典";
      container.append(definition);
    }
    appendVocabulary(container, vocabulary);
    if (token?.parts) {
      const split = document.createElement("div");
      split.className = "ipa-parts";
      split.textContent = token.parts.map(part => part.text).join(" · ");
      container.append(split);
    }
    if (token || dictionary.has(word)) {
      const compare = document.createElement("div");
      compare.className = "ipa-pair";
      for (const key of order()) {
        const { ipa, source } = dictionary.resolve(current, key);
        const item = document.createElement("span");
        item.dataset.dialect = key;
        item.textContent = names[key] + "  " + (ipa ? "/" + ipa + "/" : "—");
        const badge = document.createElement("small");
        badge.className = "ipa-source";
        badge.textContent = sourceLabel(source);
        item.append(badge);
        compare.append(item);
      }
      const caption = document.createElement("div");
      caption.className = "ipa-note";
      const role = { VB: "动词原形", VBN: "过去分词", VBD: "过去式", VBP: "动词现在时",
        VBZ: "动词现在时", NN: "名词", NNS: "复数名词", NNP: "专有名词", NNPS: "复数专有名词",
        JJ: "形容词", RB: "副词" };
      const contextualReading = contextual && order().some(key =>
        dictionary.resolve(current, key).source === "Misaki");
      caption.textContent = token?.parts ? "技术词拆分" : contextualReading
        ? "语境选音 · " + (role[token.tag] || token.tag) : "单词参考读音";
      caption.append(edit);
      container.append(compare, caption);
      if (token?.parts) {
        const breakdown = document.createElement("details");
        breakdown.className = "ipa-breakdown";
        const summary = document.createElement("summary");
        summary.textContent = "查看分段读音与来源";
        breakdown.append(summary);
        for (const part of token.parts) {
          const row = document.createElement("div");
          row.className = "ipa-part";
          const name = document.createElement("strong");
          name.textContent = part.text;
          row.append(name);
          for (const key of order()) {
            const reading = dictionary.resolve(part, key);
            const text = document.createElement("span");
            text.dataset.dialect = key;
            text.textContent = names[key] + " " + (reading.ipa || "—") + " · " + sourceLabel(reading.source);
            row.append(text);
          }
          if (/^[a-z]/i.test(part.text)) {
            const customize = document.createElement("button");
            customize.type = "button";
            customize.className = "btn-ghost";
            customize.textContent = "编辑 " + part.text;
            customize.onclick = () => { hide(); dictionary.open(part.text); };
            row.append(customize);
          }
          breakdown.append(row);
        }
        container.append(breakdown);
      }
    } else {
      container.append(edit);
    }
    if (message) {
      const info = document.createElement("div");
      info.className = "ipa-note";
      info.textContent = message;
      container.append(info);
    }
    const more = document.createElement("details");
    const summary = document.createElement("summary");
    summary.textContent = "美式词典与重音 · CMUdict";
    more.append(summary);
    more.open = !token || readings.length <= 1;
    for (const { ipa, stress } of readings) {
      const row = document.createElement("div");
      row.className = "ipa-reading";
      const transcription = document.createElement("span");
      transcription.lang = "en-fonipa";
      transcription.textContent = "/" + ipa + "/";
      const hint = document.createElement("small");
      const labels = [];
      for (const [degree, name] of [[1, "主重音"], [2, "次重音"]]) {
        const numbers = stress.flatMap((s, i) => s === degree ? [i + 1] : []);
        if (numbers.length) labels.push(name + "第 " + numbers.join("、") + " 音节");
      }
      hint.textContent = stress.length === 1 ? "单音节" : labels.join(" · ");
      row.append(transcription, hint);
      more.append(row);
    }
    if (readings.length) container.append(more);
    else if (!token?.us && !token?.uk && !dictionary.has(word) && !message) {
      container.append("未收录此词读音，仍可尝试语音朗读。");
    }
  }

  function clearWord() {
    queryId++;
    selected = null;
    result.hidden = true;
    sentence.querySelector('[aria-pressed="true"]')?.setAttribute("aria-pressed", "false");
  }

  async function showWord(word, token = null) {
    hide();
    if (!token) clearWord();
    const original = getEnglish();
    const id = ++queryId;
    if (token) selected = { token, contextual: true, text: original };
    result.hidden = false;
    result.textContent = "正在查询…";
    try {
      const data = await lookup(word);
      if (id !== queryId) return;
      if (token && original !== getEnglish()) return clearWord();
      selected = { data, token, contextual: Boolean(token), text: original };
      if (!token) {
        render(result, data, null, "正在加载英美读音…");
        try {
          const tokens = await analyze(word);
          if (id !== queryId) return;
          selected.token = tokens.length === 1 ? tokens[0] : null;
        } catch (error) {
          if (id !== queryId) return;
          selected.message = error.message;
        }
      }
      render(result, data, selected.token, selected.message, selected.contextual);
    } catch (error) {
      if (id === queryId) result.textContent = error.message;
    }
  }
  const form = byId("ipa-form");
  form.onsubmit = event => {
    event.preventDefault();
    showWord(field.value.trim());
    // Bring the form and the new result into view before any delayed response.
    form.scrollIntoView({block: "start", inline: "nearest"});
  };
  field.oninput = clearWord;

  function renderSentence() {
    const legend = document.createElement("div");
    legend.className = "ipa-note";
    legend.textContent = order().map((key, i) => "第 " + (i + 1) + " 行 · " + names[key] + "式").join("　") +
      "　≈ 表示 eSpeak NG 推测，★ 表示个人发音，— 表示未识别。点击单词查看来源。";
    const line = document.createElement("div");
    line.className = "ipa-line";
    for (const token of activeTokens) {
      const clickable = /^[a-z][a-z0-9]*(?:['’-][a-z0-9]+)*$/i.test(token.text) && token.text.length <= 100;
      const cell = document.createElement(clickable ? "button" : "span");
      cell.className = "ipa-cell";
      cell.lang = "en";
      cell.textContent = token.text;
      if (clickable) {
        cell.type = "button";
        cell.setAttribute("aria-pressed", String(selected?.token === token && !result.hidden));
        cell.onclick = () => {
          line.querySelector('[aria-pressed="true"]')?.setAttribute("aria-pressed", "false");
          cell.setAttribute("aria-pressed", "true");
          field.value = token.text;
          showWord(token.text, token);
          result.scrollIntoView({ block: "nearest" });
        };
      }
      if (!token.punct) {
        for (const key of order()) {
          const reading = dictionary.resolve(token, key);
          const ipa = document.createElement("span");
          ipa.dataset.dialect = key;
          ipa.title = names[key] + "式 · " + sourceLabel(reading.source);
          ipa.textContent = reading.ipa || "—";
          if (reading.source.includes("eSpeak NG")) ipa.classList.add("ipa-predicted");
          if (reading.source.includes("个人词典")) ipa.classList.add("ipa-personal");
          cell.append(ipa);
        }
      }
      line.append(cell);
      if (/^[.!?]$/.test(token.text) && token !== activeTokens.at(-1)) {
        const br = document.createElement("span");
        br.className = "ipa-break";
        line.append(br);
      }
    }
    sentence.replaceChildren(legend, line);
  }

  function closeSentence() {
    sentenceId++;
    activeText = "";
    activeTokens = null;
    sentence.hidden = true;
    sentence.replaceChildren();
    toggle.setAttribute("aria-expanded", "false");
  }
  toggle.onclick = async () => {
    if (!sentence.hidden) return closeSentence();
    const id = ++sentenceId;
    const text = normalize(getEnglish());
    toggle.setAttribute("aria-expanded", "true");
    sentence.hidden = false;
    activeText = text;
    if (!text) {
      sentence.textContent = "请先输入英文或将中文译成英文。";
      return;
    }
    sentence.textContent = "正在本地分析语境，首次加载可能需要几秒…";
    try {
      const tokens = await analyze(text);
      if (id !== sentenceId) return;
      activeTokens = tokens;
      renderSentence();
    } catch (error) {
      if (id === sentenceId) sentence.textContent = error.message;
    }
  };
  dialect.onchange = () => {
    preference.value = dialect.value;
    preference.dispatchEvent(new Event("change", { bubbles: true }));
  };
  function syncDialect() {
    dialect.value = preference.value;
    hide();
    if (activeTokens) renderSentence();
    if (selected?.data && !result.hidden) {
      render(result, selected.data, selected.token, selected.message, selected.contextual);
    }
  }
  preference.addEventListener("change", syncDialect);
  preference.addEventListener("proof-dialect-sync", () => {
    if (dialect.value !== preference.value) syncDialect();
  });

  function hide() {
    clearTimeout(timer);
    clearTimeout(dismissTimer);
    hoverId++;
    card.hidden = true;
  }

  // Textareas don't expose glyph ranges. Measure a temporary mirror with the
  // same wrapping and scroll offset, without changing the selection or focus.
  function wordAt(region, x, y) {
    let mirror;
    if (region === input) {
      const box = input.getBoundingClientRect();
      mirror = document.createElement("div");
      mirror.className = "source-textarea";
      mirror.setAttribute("aria-hidden", "true");
      Object.assign(mirror.style, {
        position: "fixed", left: box.left + "px", top: box.top + "px",
        width: input.clientWidth + 2 + "px", height: input.clientHeight + 2 + "px",
        minHeight: "0", overflow: "hidden", whiteSpace: "pre-wrap", overflowWrap: "break-word",
        opacity: "0", zIndex: "9999",
      });
      mirror.textContent = input.value + "\n";
      document.body.append(mirror);
      mirror.scrollTop = input.scrollTop;
      mirror.scrollLeft = input.scrollLeft;
      region = mirror;
    }
    try {
      const point = document.caretPositionFromPoint?.(x, y) || document.caretRangeFromPoint?.(x, y);
      const node = point?.offsetNode || point?.startContainer;
      if (node?.nodeType !== Node.TEXT_NODE || !region.contains(node)) return;
      const offset = point.offset ?? point.startOffset;
      const start = Math.max(0, offset - 102);
      const near = node.data.slice(start, offset + 102);
      for (const match of near.matchAll(/[a-z][a-z0-9]*(?:['’-][a-z0-9]+)*/gi)) {
        const left = start + match.index, right = left + match[0].length;
        if (offset < left || offset > right || match[0].length > 100) continue;
        const range = document.createRange();
        range.setStart(node, left);
        range.setEnd(node, right);
        for (const rect of range.getClientRects()) {
          if (x >= rect.left && x <= rect.right && y >= rect.top && y <= rect.bottom) {
            // Count the visible prefix, including sibling spans inserted by Harper.
            const scope = mirror || node.parentElement.closest("p, li, .syntax-node span") || region;
            const prefix = document.createRange();
            prefix.selectNodeContents(scope);
            prefix.setEnd(node, left);
            const text = scope.textContent;
            const offset = prefix.toString().length;
            const begin = Math.max(0, offset - 600);
            const before = text.slice(begin, offset).split(/[.!?;\n]/).pop();
            const after = text.slice(offset, offset + 600).split(/[.!?;\n]/)[0];
            const context = normalize(before + after);
            if (activeTokens && normalize(text) === activeText) {
              return { word: match[0], rect, context: activeText,
                start: text.slice(0, offset).trimStart().replace(/\s+/g, " ").length };
            }
            return { word: match[0], rect, context,
              start: before.trimStart().replace(/\s+/g, " ").length };
          }
        }
      }
    } finally {
      mirror?.remove();
    }
  }

  document.addEventListener("pointermove", event => {
    if (card.contains(event.target)) {
      clearTimeout(dismissTimer);
      clearTimeout(timer);
      return;
    }
    clearTimeout(timer);
    const id = ++hoverId;
    if (!card.hidden) {
      clearTimeout(dismissTimer);
      dismissTimer = setTimeout(() => { card.hidden = true; }, 280);
    }
    if (!hover.checked || event.pointerType === "touch" || event.buttons) return;
    const region = event.target.closest(regions);
    if (!region || event.target.closest("pre, a")) return;
    const { clientX: x, clientY: y } = event;
    timer = setTimeout(async () => {
      const hit = wordAt(region, x, y);
      if (!hit) return;
      const readText = () => region === input ? input.value : region.textContent;
      const original = readText();
      function stillCurrent() {
        if (id !== hoverId) return false;
        if (region.isConnected && readText() === original) return true;
        hide();
        return false;
      }
      try {
        const data = await lookup(hit.word, stillCurrent);
        if (!stillCurrent()) return;
        function show(token, message) {
          if (!stillCurrent()) return;
          render(card, data, token, message, hit.context !== hit.word, hit.context === hit.word ? "" : hit.context);
          card.hidden = false;
          const below = hit.rect.bottom + 6;
          card.style.left = Math.max(8, Math.min(x - 30, innerWidth - card.offsetWidth - 8)) + "px";
          card.style.top = (below + card.offsetHeight < innerHeight ? below :
            Math.max(8, hit.rect.top - card.offsetHeight - 6)) + "px";
        }
        show(null, "正在分析语境…");
        try {
          const tokens = await analyze(hit.context, stillCurrent);
          let cursor = 0;
          const token = tokens.find(t => {
            const match = cursor === hit.start && t.text === hit.word;
            cursor += t.text.length + t.space.length;
            return match;
          });
          show(token, token ? "" : "未能对齐句中读音");
        } catch (error) { show(null, error.message); }
      } catch {
        // The explicit search form reports lookup failures without interrupting typing.
      }
    }, 420);
  });
  document.documentElement.addEventListener("pointerleave", hide);
  hover.onchange = () => {
    hide();
    try { localStorage.setItem("tc_ipa_hover", hover.checked ? "on" : "off"); } catch {}
  };
  document.addEventListener("pointerdown", e => { if (!card.contains(e.target)) hide(); });
  document.addEventListener("scroll", e => { if (e.target !== card) hide(); }, true);
  document.addEventListener("keydown", e => { if (e.key === "Escape") hide(); });
  input.addEventListener("input", hide);
  window.addEventListener("resize", hide);
  return {
    async wordDetails(word) {
      const data = await lookup(word);
      let token = { text: word, us: data.readings[0]?.ipa };
      try {
        const tokens = await analyze(word);
        if (tokens.length === 1) token = tokens[0];
      } catch { /* The local dictionary also works without sentence phonetics. */ }
      return { content: data.meaning || "", us: dictionary.resolve(token, "us").ipa || "",
        uk: dictionary.resolve(token, "uk").ipa || "" };
    },
    sync() {
      if (!sentence.hidden && activeText !== normalize(getEnglish())) closeSentence();
      if (selected?.contextual && selected.text !== getEnglish()) {
        clearWord();
      }
    },
  };
}
