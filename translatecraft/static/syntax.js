// The API's half-open token ranges refer to the complete sentence, never the folded view.
function createSyntaxTree(grammar, source, showLevel) {
  const byId = id => document.getElementById("syntax-" + id);
  const toggle = byId("toggle"), panel = byId("panel"), picker = byId("sentence");
  const structure = byId("structure");
  const save = byId("save"), saveSentence = document.getElementById("grammar-save");
  const patterns = byId("patterns"), explanation = byId("explanation");
  const shortcuts = new Map(), treeButtons = new Map();
  const tree = byId("tree"), status = byId("status"), clauses = byId("clauses");
  const expand = byId("expand"), clear = byId("clear");
  const names = {
    S: "分句", SBAR: "从句", SBARQ: "特殊疑问句", SQ: "疑问句", SINV: "倒装句",
    NP: "名词短语", VP: "动词短语", PP: "介词短语", ADJP: "形容词短语",
    ADVP: "副词短语", WHNP: "关系 / 疑问词组", WHADVP: "关系 / 疑问副词",
    WHPP: "关系 / 疑问介词短语", PRN: "插入语", PRT: "小品词", QP: "数量短语",
  };
  const cache = new Map();
  let request, payload, selection, onlyClauses = false, teaching = false;

  function clearSelection() {
    patterns.querySelector('[aria-pressed="true"]')?.setAttribute("aria-pressed", "false");
    explanation.hidden = true;
    explanation.replaceChildren();
    tree.querySelector('[aria-pressed="true"]')?.setAttribute("aria-pressed", "false");
    grammar.text.querySelectorAll(".syntax-hit").forEach(el => el.classList.remove("syntax-hit"));
    if (selection && source.selectionStart === selection[0] && source.selectionEnd === selection[1]) {
      source.setSelectionRange(selection[0], selection[0]);
    }
    selection = null;
    clear.disabled = true;
    save.disabled = true;
    save.onclick = null;
  }

  function select(node, button, pattern, focus = button) {
    grammar.clearClause();
    const active = button.getAttribute("aria-pressed") === "true";
    clearSelection();
    if (active) return;
    if (grammar.level !== grammar.max) showLevel(grammar.max);
    const index = picker.selectedIndex;
    const line = grammar.text.children[index];
    const { offset, tokens } = grammar.sentences[index];
    for (let i = node.start; i < node.end; i++) line.children[i].classList.add("syntax-hit");
    const value = source.value;
    const base = value.length - value.trimStart().length + offset;
    // Only select inside the editor when it contains the English analysis target.
    if (value.slice(base, base + line.textContent.length) === line.textContent) {
      const start = base + tokens.slice(0, node.start).reduce((n, t) => n + t.text.length + t.space.length, 0);
      const end = start + phrase(tokens, node).length;
      // Chromium can restore the old caret when updating an unfocused editor.
      source.focus({ preventScroll: true });
      source.setSelectionRange(start, end);
      focus.focus({ preventScroll: true });
      selection = [start, end];
    }
    button.setAttribute("aria-pressed", "true");
    save.disabled = false;
    function capture(part, title, origin) {
      const parts = part.children.map(c => (teaching ? c.label : names[c.label] || c.label) + " · " + phrase(tokens, c));
      grammar.collect(tokens, origin + " · " + title + " · " + (part.start + 1) + "–" + part.end,
        [title, phrase(tokens, part), ...parts].join("\n"), pattern?.note || origin);
    }
    save.onclick = () => {
      const label = button.querySelector("strong").textContent;
      const title = pattern && pattern !== node ? pattern.label + " · " + label : label;
      capture(node, title, teaching ? "中文结构树" : "成分句法树");
    };
    if (pattern) {
      shortcuts.get(pattern)?.setAttribute("aria-pressed", "true");
      const title = document.createElement("strong");
      title.textContent = pattern.label;
      explanation.replaceChildren(title, pattern.note);
      const collect = document.createElement("button");
      collect.type = "button";
      collect.className = "btn-subtle save-study";
      collect.textContent = "句式加入语法本";
      collect.onclick = () => capture(pattern, pattern.label, "中文结构树");
      explanation.append(collect);
      explanation.hidden = false;
    }
    clear.disabled = false;
    line.children[node.start].scrollIntoView({ block: "nearest" });
  }

  function phrase(tokens, node) {
    return tokens.slice(node.start, node.end).map((t, i) =>
      t.text + (node.start + i + 1 < node.end ? t.space : "")).join("");
  }

  function render() {
    clearSelection();
    treeButtons.clear();
    tree.replaceChildren();
    const { tokens, structure: localTree } = grammar.sentences[picker.selectedIndex];
    const root = teaching ? localTree : cache.get(picker.selectedIndex);
    tree.classList.toggle("teaching-tree", teaching);
    let count = 0;
    function append(node, parent, depth, ancestor, pattern) {
      if (node.category) pattern = node;
      const clause = teaching ? node.clause : node !== root && (node.label === "SBAR" ||
        (node.label === "S" && ancestor !== "SBAR"));
      if (clause) count++;
      if (onlyClauses && node !== root && !clause) {
        node.children.forEach(child => append(child, parent, depth, node.label));
        return;
      }
      const row = document.createElement("div");
      row.className = "syntax-row";
      const children = document.createElement("div");
      children.className = "syntax-children";
      const label = teaching ? node.label : node === root ? "全句" : names[node.label] || "词性";
      const button = document.createElement("button");
      button.type = "button";
      button.className = "syntax-node";
      button.setAttribute("aria-pressed", "false");
      const tag = document.createElement("strong");
      tag.textContent = teaching ? label + (node.link ? " · 含引导词" : "") : label + " · " + node.label;
      if (teaching) tag.dataset.role = node.role;
      const text = document.createElement("span");
      text.textContent = phrase(tokens, node);
      text.lang = "en";
      button.append(tag, text);
      button.title = text.textContent;
      if (node.category) treeButtons.set(node, button);
      button.onclick = () => select(node, button, pattern);
      node.children.forEach(child => append(child, children, depth + 1, node.label, pattern));
      if (children.childElementCount) {
        const fold = document.createElement("button");
        fold.type = "button";
        fold.className = "syntax-fold";
        function open(visible) {
          children.hidden = !visible;
          fold.textContent = visible ? "▾" : "▸";
          fold.setAttribute("aria-expanded", String(visible));
          fold.setAttribute("aria-label", (visible ? "折叠" : "展开") + label);
        }
        open(teaching || onlyClauses || depth < 2 || clause);
        fold.onclick = () => {
          open(children.hidden);
          expand.textContent = tree.querySelector('.syntax-fold[aria-expanded="false"]') ? "全部展开" : "全部折叠";
        };
        row.append(fold);
      }
      row.append(button);
      parent.append(row);
      if (children.childElementCount) parent.append(children);
    }
    append(root, tree, 0, "");
    status.textContent = teaching ? "中文结构树 · 点击成分高亮原文，点击三角折叠分支。" : "点击节点定位原文，点击三角展开分支。";
    if (onlyClauses && !count) status.textContent = "本句没有单独标记的从句。";
    clauses.disabled = expand.disabled = false;
    clauses.setAttribute("aria-pressed", String(onlyClauses));
    expand.textContent = tree.querySelector('.syntax-fold[aria-expanded="false"]') ? "全部展开" : "全部折叠";
    tree.scrollTop = 0;
  }

  async function load() {
    request?.abort();
    clearSelection();
    tree.replaceChildren();
    const index = picker.selectedIndex;
    if (teaching || cache.has(index)) return render();
    clauses.disabled = expand.disabled = true;
    status.textContent = "正在解析第 " + (index + 1) + " 句，首次加载 benepar 需要一些时间…";
    request = new AbortController();
    const { signal } = request;
    try {
      const response = await fetch("/api/grammar", {
        method: "POST", signal, headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...payload, tree_index: index }),
      });
      const data = await response.json();
      if (signal.aborted) return;
      if (!response.ok || !data.tree) throw new Error(data.error || "句法树不可用");
      cache.set(index, data.tree);
      render();
    } catch (error) {
      if (!signal.aborted) status.textContent = error.message;
    }
  }

  function close() {
    request?.abort();
    clearSelection();
    panel.hidden = true;
    toggle.setAttribute("aria-expanded", "false");
    structure.setAttribute("aria-expanded", "false");
  }

  function openTree(local) {
    if (!panel.hidden && teaching === local) return close();
    teaching = local;
    panel.hidden = false;
    toggle.setAttribute("aria-expanded", String(!local));
    structure.setAttribute("aria-expanded", String(local));
    load();
  }
  toggle.onclick = () => openTree(false);
  structure.onclick = () => openTree(true);
  function addShortcuts(node, tokens, index) {
    if (node.category) {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "btn-subtle";
      chip.dataset.role = "pattern";
      chip.setAttribute("aria-pressed", "false");
      chip.setAttribute("aria-controls", "syntax-explanation syntax-panel");
      const prefix = grammar.sentences.length > 1 ? `第 ${index + 1} 句 · ` : "";
      chip.textContent = prefix + node.label;
      chip.title = node.category + " · " + phrase(tokens, node);
      chip.onclick = () => {
        if (chip.getAttribute("aria-pressed") === "true") return clearSelection();
        picker.selectedIndex = index;
        updateSentenceLabel();
        onlyClauses = false;
        if (panel.hidden || !teaching) openTree(true);
        else render();
        const button = treeButtons.get(node);
        select(node, button, node, chip);
        tree.scrollTop += button.getBoundingClientRect().top - tree.getBoundingClientRect().top - 40;
      };
      shortcuts.set(node, chip);
      patterns.append(chip);
    }
    node.children.forEach(child => addShortcuts(child, tokens, index));
  }
  function updateSentenceLabel() {
    saveSentence.textContent = picker.length > 1 ? "第 " + (picker.selectedIndex + 1) + " 句加入语法本" : "加入语法本";
  }
  picker.onchange = () => { updateSentenceLabel(); load(); };
  clear.onclick = clearSelection;
  clauses.onclick = () => {
    onlyClauses = !onlyClauses;
    render();
  };
  expand.onclick = () => {
    const open = expand.textContent === "全部展开";
    tree.querySelectorAll('.syntax-fold[aria-expanded="' + !open + '"]').forEach(btn => btn.click());
    expand.textContent = open ? "全部折叠" : "全部展开";
  };

  return {
    clearSelection,
    reset() {
      close();
      patterns.replaceChildren();
      patterns.hidden = true;
      shortcuts.clear();
      treeButtons.clear();
      cache.clear();
      picker.replaceChildren();
      tree.replaceChildren();
      onlyClauses = false;
      structure.disabled = toggle.disabled = true;
    },
    prepare(data) {
      payload = data;
      grammar.sentences.forEach((sentence, i) => picker.add(new Option("第 " + (i + 1) + " 句", i)));
      updateSentenceLabel();
      toggle.disabled = false;
      structure.disabled = !grammar.sentences.every(sentence => sentence.structure);
      if (!structure.disabled) grammar.sentences.forEach((sentence, i) =>
        addShortcuts(sentence.structure, sentence.tokens, i));
      patterns.hidden = !shortcuts.size;
    },
  };
}
