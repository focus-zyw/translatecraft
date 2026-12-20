function createClauseView(grammar, syntax) {
  const panel = document.getElementById("clause-panel");
  const list = document.getElementById("clause-list");
  const card = document.getElementById("clause-card");

  function clear() {
    list.querySelector('[aria-pressed="true"]')?.setAttribute("aria-pressed", "false");
    grammar.text.querySelectorAll("[data-focus]").forEach(el => delete el.dataset.focus);
    card.hidden = true;
    card.replaceChildren();
  }

  function reset() {
    clear();
    panel.hidden = true;
    list.replaceChildren();
  }

  function element(tag, text) {
    const el = document.createElement(tag);
    el.textContent = text;
    return el;
  }

  function prepare({ tokens, clauses = [] }, index, line) {
    const links = new Array(tokens.length);
    const phrase = (a, b) => tokens.slice(a, b).map((t, i) =>
      t.text + (a + i + 1 < b ? t.space : "")).join("");
    // Outer ranges come first. Inner clauses take precedence for word clicks.
    for (const clause of clauses) {
      const { start, end, kind, label, linkEnd, antecedent } = clause;
      if (tokens[start].level > grammar.level) continue;
      panel.hidden = false;
      const marker = phrase(start, linkEnd) || "无显式引导词";
      const prefix = grammar.sentences.length > 1 ? `第 ${index + 1} 句 · ` : "";
      const button = element("button", prefix + label + " · " + marker);
      button.type = "button";
      button.className = "btn-subtle";
      button.dataset.role = kind;
      button.title = phrase(start, end);
      button.setAttribute("aria-pressed", "false");
      button.setAttribute("aria-controls", "clause-card");
      function select() {
        const active = button.getAttribute("aria-pressed") === "true";
        syntax.clearSelection();
        clear();
        if (active) return;
        button.setAttribute("aria-pressed", "true");
        for (const word of line.children) {
          const i = Number(word.dataset.index);
          if (antecedent && i >= antecedent[0] && i < antecedent[1]) word.dataset.focus = "antecedent";
          if (i >= start && i < end) word.dataset.focus = i < linkEnd ? "link" : "clause";
        }
        card.hidden = false;
        const title = element("strong", label);
        title.dataset.role = kind;
        const quote = element("p", phrase(start, end));
        quote.lang = "en";
        const fields = document.createElement("dl");
        const details = [];
        function row(name, value) {
          details.push(name + " · " + value);
          fields.append(element("dt", name), element("dd", value));
        }
        if (antecedent) row(kind === "relative" ? "先行词" : "说明对象", phrase(...antecedent));
        else row("关联词", clause.head);
        row("引导词", marker + " · " + clause.role);
        row("谓语中心", clause.predicate);
        row("省略判断", clause.omission);
        card.append(title, quote, fields);
        if (clause.note) card.append(element("small", clause.note));
        const save = element("button", "从句加入语法本");
        save.type = "button";
        save.className = "btn-subtle save-study";
        save.setAttribute("aria-haspopup", "dialog");
        save.onclick = () => grammar.collect(tokens, label + " · 第 " + (start + 1) + " 词",
          [label, quote.textContent, ...details, clause.note].filter(Boolean).join("\n"), "本地从句分析");
        card.append(save);
        if (grammar.level < grammar.max) card.append(element("small", "原文已折叠，卡片显示完整从句。"));
      }
      button.onclick = select;
      list.append(button);
      links.fill({ kind, label, select }, start, end);
    }
    return links;
  }
  return { prepare, clear, reset };
}
