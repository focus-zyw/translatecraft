// Harper lives in a lazy module worker. A panel only accepts its latest request.
function createProofreader({ input, state, renderResult, explain, showToast, collect }) {
  const source = document.getElementById("proof-source");
  const mirror = document.getElementById("proof-overlay");
  const enabled = document.getElementById("set-proof");
  const dialect = document.getElementById("proof-dialect");
  const wordInput = document.getElementById("proof-word");
  const wordList = document.getElementById("proof-words");
  const validWord = /^[a-zA-Z]+(?:[-'’][a-zA-Z]+)*$/;
  const words = new Map();
  const histories = new WeakMap();
  // A sibling edit redraws every panel, but an unchanged alternative is still the same check.
  let dismissed = new WeakMap();
  let lastPreferences;
  function loadPreferences(value) {
    const prefs = JSON.parse(value || "{}") || {};
    lastPreferences = value;
    words.clear();
    dialect.value = prefs.dialect === "uk" ? "uk" : "us";
    if (Array.isArray(prefs.words)) {
      for (const word of prefs.words) {
        if (typeof word === "string" && validWord.test(word)) words.set(word.toLowerCase(), word);
      }
    }
  }
  try {
    enabled.checked = localStorage.getItem("tc_proof") !== "off";
    loadPreferences(localStorage.getItem("tc_proof_preferences"));
  } catch { /* Allow checking without persistent browser storage. */ }
  function savePreferences(change, draft) {
    // A storage event may still be queued when another tab starts editing.
    function commit() {
      let readable = false;
      try {
        const latest = localStorage.getItem("tc_proof_preferences");
        if (latest !== lastPreferences) loadPreferences(latest);
        readable = true;
      } catch { /* Continue with the current session when storage is unavailable. */ }
      if (change() === false) {
        renderWords();
        return;
      }
      try {
        // Never replace a dictionary we couldn't read with a stale snapshot.
        if (!readable) throw new Error("Preferences unavailable");
        const value = JSON.stringify({ dialect: dialect.value, words: Array.from(words.values()) });
        localStorage.setItem("tc_proof_preferences", value);
        lastPreferences = value;
        if (draft && wordInput.value.trim() === draft) wordInput.value = "";
      } catch {
        // Roll back the whole form so a later save cannot replay a failed change.
        // lastPreferences was parsed successfully or written by this page.
        loadPreferences(lastPreferences);
        showToast(draft ? "无法保存单词，请稍后重试" : "无法保存偏好，已恢复上次设置，请稍后重试");
      }
      renderWords();
      refresh();
    }
    if (!navigator.locks) return commit();
    let started = false;
    navigator.locks.request("tc_proof_preferences", () => {
      started = true;
      commit();
    }).catch(error => {
      if (started) throw error;
      commit();
    });
  }
  function renderWords() {
    // Notify dependent views after storage sync or rollback without triggering another save.
    dialect.dispatchEvent(new Event("proof-dialect-sync"));
    wordList.replaceChildren();
    if (!words.size) wordList.textContent = "还没有词条，也可以在拼写建议中加入单词。";
    for (const [key, word] of words) {
      const remove = button(word + " ×", () => {
        savePreferences(() => { words.delete(key); });
      });
      remove.setAttribute("aria-label", "移除 " + word);
      wordList.append(remove);
    }
  }
  function addWord(word, submitted) {
    if (!validWord.test(word)) return showToast("请一次输入一个英文单词，可含连字符或撇号");
    const key = word.toLowerCase();
    savePreferences(() => {
      if (words.has(key)) {
        showToast("个人词典已有该单词");
        return false;
      }
      words.set(key, word);
    }, submitted ? word : null);
  }
  dialect.onchange = () => {
    const selected = dialect.value;
    savePreferences(() => { dialect.value = selected; });
  };
  document.getElementById("proof-add").onsubmit = event => {
    event.preventDefault();
    addWord(wordInput.value.trim(), true);
  };
  renderWords();
  enabled.onchange = () => {
    try {
      localStorage.setItem("tc_proof", enabled.checked ? "on" : "off");
    } catch {
      enabled.checked = !enabled.checked;
      showToast("无法保存英文检查开关，已恢复原设置，请稍后重试");
      return;
    }
    applyEnabled();
  };
  function applyEnabled() {
    if (!enabled.checked) {
      worker?.terminate();
      worker = null;
    }
    refresh();
  }
  window.addEventListener("storage", event => {
    if (event.storageArea !== localStorage) return;
    if (event.key === "tc_proof_preferences" || event.key === null) {
      try {
        loadPreferences(localStorage.getItem("tc_proof_preferences"));
      } catch { return; }
      renderWords();
      if (event.key !== null) return refresh();
    }
    if (event.key === "tc_proof" || event.key === null) {
      enabled.checked = localStorage.getItem("tc_proof") !== "off";
      applyEnabled();
    }
  });
  const pending = new Map();
  const labels = {
    Spelling: "拼写", Agreement: "主谓一致", Repetition: "重复用词", Grammar: "语法",
    Capitalization: "大小写", Style: "表达", Punctuation: "标点", WordChoice: "用词",
    Redundancy: "冗余", Typo: "拼写", Formatting: "格式", Usage: "用法",
  };
  let worker, timer, serial = 0, inputIssues = [], showInputIssue;

  function syncMirror() {
    mirror.style.width = (input.clientWidth + 2) + "px";
    mirror.style.height = (input.clientHeight + 2) + "px";
    mirror.scrollTop = input.scrollTop;
    mirror.scrollLeft = input.scrollLeft;
  }
  new ResizeObserver(syncMirror).observe(input);
  input.addEventListener("scroll", syncMirror);
  input.addEventListener("click", () => {
    if (input.selectionStart !== input.selectionEnd) return;
    const issue = inputIssues.find(i => i.start <= input.selectionStart && input.selectionStart <= i.end);
    if (issue) showInputIssue(issue);
  });

  function button(title, action) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn-subtle";
    btn.textContent = title;
    btn.onclick = action;
    return btn;
  }

  function underline(text, issues, select) {
    inputIssues = issues;
    showInputIssue = select;
    mirror.replaceChildren();
    mirror.hidden = !issues.length;
    if (mirror.hidden) return;
    let cursor = 0;
    for (const issue of issues) {
      mirror.append(text.slice(cursor, issue.start));
      const mark = document.createElement("span");
      mark.className = "proof-mark";
      mark.textContent = text.slice(issue.start, issue.end);
      mirror.append(mark);
      cursor = issue.end;
    }
    mirror.append(text.slice(cursor) + "\n");
    syncMirror();
  }

  // Only decorate intact text nodes; Markdown syntax, code and links stay intact.
  function markResult(body, text, issues, select) {
    const walker = document.createTreeWalker(body, NodeFilter.SHOW_TEXT);
    let cursor = 0;
    const nodes = [];
    for (let node = walker.nextNode(); node; node = walker.nextNode()) nodes.push(node);
    for (const node of nodes) {
      if (!node.data.trim() || node.parentElement.closest("button")) continue;
      const start = text.indexOf(node.data, cursor);
      if (start < 0) continue;
      cursor = start + node.length;
      if (node.parentElement.closest("code, a")) continue;
      const matches = issues.filter(i => start <= i.start && i.end <= cursor);
      for (const issue of matches.reverse()) {
        const word = node.splitText(issue.start - start);
        word.splitText(issue.end - issue.start);
        const mark = document.createElement("span");
        mark.className = "proof-mark";
        mark.onclick = () => select(issue);
        word.replaceWith(mark);
        mark.append(word);
      }
    }
  }

  // All ranges refer to the same, unedited string. Commit one snapshot per action.
  function edit(job, changes) {
    if (!job.current()) return;
    let cursor = 0, edited = "";
    const caret = job.owner === input ? input.selectionEnd : 0;
    let nextCaret = caret;
    for (const { start, end, fix } of changes) {
      if (start < cursor || fix === undefined) continue;
      if (caret >= end) nextCaret += fix.length - (end - start);
      else if (caret > start) nextCaret += start + fix.length - caret;
      edited += job.text.slice(cursor, start) + fix;
      cursor = end;
    }
    edited += job.text.slice(cursor);
    if (edited === job.text) return;
    const stack = histories.get(job.owner) || [];
    stack.push({ before: job.text, after: edited, caret });
    if (stack.length > 20) stack.shift();
    histories.set(job.owner, stack);
    job.write(edited, nextCaret);
  }

  function undoButton(job) {
    const stack = histories.get(job.owner);
    if (stack?.at(-1)?.after !== job.text) return null;
    return button("撤销修改", () => {
      if (!job.current() || stack.at(-1)?.after !== job.text) return;
      const { before, caret } = stack.pop();
      job.write(before, caret);
    });
  }

  function display(job, issues) {
    const { panel, text, body } = job;
    const summary = document.createElement("span");
    summary.className = "proof-summary";
    summary.textContent = issues.length ? "英文检查 · " + issues.length + " 处建议" : "英文检查 · 未发现明显问题";
    const list = document.createElement("div");
    list.className = "proof-list";
    list.append(summary);
    const edits = [];
    for (const issue of issues) {
      if (issue.fixes.length && issue.start >= (edits.at(-1)?.end ?? 0)) {
        edits.push({ start: issue.start, end: issue.end, fix: issue.fixes[0] });
      }
    }
    if (edits.length) {
      const accept = button("全部接受（" + edits.length + "）", () => edit(job, edits));
      accept.title = "应用本栏各处的首选建议，可一次撤销";
      list.append(accept);
    }
    const undo = undoButton(job);
    if (undo) list.append(undo);
    const detail = document.createElement("div");
    detail.className = "proof-detail";
    detail.hidden = true;
    const chips = new Map();
    function select(issue) {
      for (const [entry, chip] of chips) chip.setAttribute("aria-pressed", String(entry === issue));
      const problem = text.slice(issue.start, issue.end);
      const note = document.createElement("p");
      note.textContent = (labels[issue.kind] || "写作建议") + " · " + issue.message;
      const actions = document.createElement("div");
      actions.className = "sheet-controls";
      for (const fix of issue.fixes) {
        const title = !fix ? "删除" : !fix.trim() ? "替换为空格" : "改为 " + fix;
        actions.append(button(title, () => edit(job, [{ ...issue, fix }])));
      }
      if (issue.kind === "Spelling" && validWord.test(problem) && !words.has(problem.toLowerCase())) {
        actions.append(button("加入个人词典", () => addWord(problem)));
      }
      // Capture the reviewed sentence and only this issue, before any edits.
      const mistake = mistakeSnapshot(text, issue, note.textContent);
      actions.append(button("加入错题本", () => collect("mistake", mistake.source, mistake.details)));
      actions.append(button("AI 中文解释", () => {
        const excerpt = text.slice(Math.max(0, issue.start - 500), issue.end + 500);
        const fixes = issue.fixes.map(f => f || "删除").join(" / ");
        const question = "请用中文解释英文检查提示，结合上下文判断是否误报，给出正确写法和简短理由。问题片段：" +
          problem.slice(0, 250) + "。提示：" + issue.message.slice(0, 450) +
          (fixes ? "。候选修改：" + fixes.slice(0, 350) : "");
        explain(question, excerpt.slice(0, 5000), mistake);
      }));
      actions.append(button("忽略", () => {
        if (body) removeMarks(body);
        const remaining = issues.filter(i => i !== issue);
        if (body && job.owner !== input) dismissed.set(job.owner, { text, remaining });
        display(job, remaining);
      }));
      detail.replaceChildren(note, actions);
      detail.hidden = false;
    }
    for (const issue of issues) {
      const chip = button(text.slice(issue.start, issue.end).trim() || labels[issue.kind] || "格式", () => select(issue));
      chip.className = "proof-chip";
      chip.title = issue.message;
      chip.setAttribute("aria-pressed", "false");
      chips.set(issue, chip);
      list.append(chip);
    }
    panel.replaceChildren(list, detail);
    if (body) markResult(body, text, issues, select);
    else underline(text, issues, select);
  }

  function mistakeSnapshot(text, issue, message) {
    const { start, end, fixes } = issue;
    let from = Math.max(0, start - 1000), to = Math.min(text.length, end + 1000);
    if (typeof Intl.Segmenter === "function") {
      const sentence = new Intl.Segmenter("en", { granularity: "sentence" }).segment(text).containing(start);
      if (sentence && sentence.index + sentence.segment.length >= end) {
        from = Math.max(from, sentence.index);
        to = Math.min(to, sentence.index + sentence.segment.length);
      }
    }
    while (from < start && /\s/.test(text[from])) from++;
    while (to > end && /\s/.test(text[to - 1])) to--;
    const source = text.slice(from, to);
    const problem = text.slice(start, end);
    const content = fixes.length ? text.slice(from, start) + fixes[0] + text.slice(end, to) : "";
    const options = fixes.map(f => f === "" ? "删除" : !f.trim() ? "空格" : f);
    const topic = ["Harper", labels[issue.kind] || issue.kind, problem.trim().slice(0, 60) || "格式",
      "位置 " + (start - from + 1)].join(" · ");
    const context = ["问题片段 · " + (problem || "插入位置"), message,
      options.length ? "候选修改 · " + options.join(" / ") : "暂无自动替换，请手动填写。"].join("\n");
    return { source, details: { topic, content, context } };
  }

  function removeMarks(body) {
    body.querySelectorAll(".proof-mark").forEach(mark => mark.replaceWith(mark.textContent));
    body.normalize();
  }

  function status(job, message) {
    const undo = undoButton(job);
    job.panel.hidden = !message && !undo;
    job.panel.replaceChildren(message);
    if (undo) job.panel.append(undo);
  }

  function fail() {
    worker?.terminate();
    worker = null;
    for (const job of pending.values()) status(job, "英文检查暂不可用，仍可正常翻译。");
    pending.clear();
  }

  function submit(job) {
    const { panel, text } = job;
    if (!enabled.checked || !/[a-z]/i.test(text)) return status(job, "");
    const prior = dismissed.get(job.owner);
    if (prior?.text === text) {
      panel.hidden = false;
      return display(job, prior.remaining);
    }
    status(job, "正在本地检查英文…");
    const id = ++serial;
    pending.set(panel, { ...job, id });
    try {
      if (!worker) {
        worker = new Worker("/static/proof-worker.js", { type: "module" });
        worker.onerror = fail;
        worker.onmessage = ({ data }) => {
          const current = Array.from(pending.values()).find(item => item.id === data.id);
          if (!current) return;
          pending.delete(current.panel);
          if (data.error) status(current, "本次英文检查失败，仍可正常翻译。");
          else display(current, data.issues);
        };
      }
      const { terms = {}, do_not_translate = [] } = state.glossary;
      const protectedTerms = [...Object.keys(terms), ...Object.values(terms), ...do_not_translate];
      worker.postMessage({ id, text, terms: [...new Set(protectedTerms)],
        dialect: dialect.value, words: Array.from(words.values()) });
    } catch {
      fail();
    }
  }

  function checkInput() {
    clearTimeout(timer);
    pending.delete(source);
    source.hidden = true;
    source.replaceChildren();
    underline("", [], null);
    const text = input.value;
    if (histories.get(input)?.at(-1)?.after !== text) histories.delete(input);
    const job = {
      panel: source, text, owner: input,
      current: () => input.value === text,
      write(edited, caret) {
        const scroll = input.scrollTop;
        input.value = edited;
        input.setSelectionRange(caret, caret);
        input.scrollTop = scroll;
        input.dispatchEvent(new Event("input", { bubbles: true }));
        if (!input.hidden) input.focus({ preventScroll: true });
      },
    };
    status(job, "");
    if (!enabled.checked || state.effectiveDirection !== "en2zh" || !/[a-z]/i.test(text)) return;
    timer = setTimeout(() => submit(job), 400);
  }

  function resetResults() {
    for (const panel of pending.keys()) if (panel !== source) pending.delete(panel);
    document.querySelectorAll(".sheet-output .proof-panel").forEach(panel => {
      panel.hidden = true;
      panel.replaceChildren();
    });
    document.querySelectorAll(".variant-body, #gear1-prose").forEach(removeMarks);
  }

  function checkResults(res) {
    if (res?.direction !== "zh2en") return;
    const panels = res.gear === 1 ? [document.getElementById("proof-result")] :
      document.querySelectorAll(".variant-card .proof-panel");
    panels.forEach((panel, index) => {
      const variant = res.gear === 2 ? res.variants[index] : null;
      const text = variant ? variant.text : res.translation;
      submit({
        panel, text, body: panel.previousElementSibling,
        owner: variant || res,
        current: () => state.lastResult === res && (variant ? variant.text : res.translation) === text,
        write(edited) {
          dismissed.delete(variant || res);
          if (variant) variant.text = edited;
          if (index === 0) res.translation = edited;
          renderResult(res);
          showToast("译文已修改，仅更新当前工作台");
        },
      });
    });
  }

  function refresh() {
    dismissed = new WeakMap();
    checkInput();
    resetResults();
    checkResults(state.lastResult);
  }
  return { checkInput, checkResults, resetResults, refresh };
}
