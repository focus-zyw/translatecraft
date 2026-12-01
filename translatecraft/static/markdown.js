/* Zero-dependency, XSS-safe GFM Markdown parser & DOM renderer for TranslateCraft.
 * Builds every element via createElement / textContent (never raw innerHTML).
 */
((globalScope) => {
  "use strict";

  const FENCE_OPEN_RE = /^[ \t]{0,3}(`{3,}|~{3,})([^\n]*)$/;
  const HEADING_RE = /^[ \t]{0,3}(#{1,6})[ \t]+(.+?)(?:[ \t]+#+[ \t]*)?$/;
  const HR_RE = /^[ \t]{0,3}(?:(?:\*[ \t]*){3,}|(?:-[ \t]*){3,}|(?:_[ \t]*){3,})$/;
  const QUOTE_RE = /^[ \t]{0,3}> ?(.*)$/;
  const LIST_ITEM_RE = /^([ \t]*)([-*+]|(\d+)\.)[ \t]+(.*)$/;
  const TASK_RE = /^\[([ xX])\][ \t]+(.*)$/;
  const TABLE_SEP_RE = /^[ \t]*\|?[ \t]*:?-{3,}:?[ \t]*(?:\|[ \t]*:?-{3,}:?[ \t]*)+\|?[ \t]*$/;
  const ALERT_RE = /^\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\][ \t]*$/i;

  const ALERT_LABELS = {
    note: "说明",
    tip: "提示",
    important: "重要",
    warning: "警告",
    caution: "注意",
  };

  function isSafeUrl(rawUrl) {
    if (!rawUrl || typeof rawUrl !== "string") return false;
    const trimmed = rawUrl.trim();
    if (!trimmed) return false;
    if (trimmed.startsWith("#")) return true;
    try {
      const parsed = new URL(trimmed, "https://example.invalid");
      // Reject relative URLs that were not explicit #anchors unless safe scheme was given
      if (!/^[a-zA-Z][a-zA-Z0-9+.-]*:/.test(trimmed)) return false;
      return ["http:", "https:", "mailto:"].includes(parsed.protocol.toLowerCase());
    } catch {
      return false;
    }
  }

  function isMarkdown(text) {
    if (!text || !text.trim()) return false;
    const lines = text.replace(/\r\n/g, "\n").split("\n");
    for (let i = 0; i < lines.length; i++) {
      const line = lines[i];
      if (HEADING_RE.test(line) || QUOTE_RE.test(line) || LIST_ITEM_RE.test(line) || HR_RE.test(line)) {
        return true;
      }
      const fm = FENCE_OPEN_RE.exec(line);
      if (fm && !(fm[1][0] === "`" && fm[2].includes("`"))) {
        return true;
      }
      if (i > 0 && TABLE_SEP_RE.test(line) && lines[i - 1].includes("|")) {
        return true;
      }
    }
    return /(\*\*[^*\n]+\*\*|__[^_\n]+__|~~[^~\n]+~~|!?\[[^\]\n]+\]\([^)\n]+\)|`[^`\n]+`)/.test(text);
  }

  function splitTableCells(line) {
    let s = line.trim();
    if (s.startsWith("|")) s = s.slice(1);
    if (s.endsWith("|") && !s.endsWith("\\|")) s = s.slice(0, -1);
    const cells = [];
    let cur = "";
    for (let i = 0; i < s.length; i++) {
      if (s[i] === "\\" && i + 1 < s.length && s[i + 1] === "|") {
        cur += "|";
        i++;
      } else if (s[i] === "|") {
        cells.push(cur.trim());
        cur = "";
      } else {
        cur += s[i];
      }
    }
    cells.push(cur.trim());
    return cells;
  }

  function parseTableAlignments(sepLine) {
    return splitTableCells(sepLine).map((cell) => {
      const c = cell.trim();
      if (c.startsWith(":") && c.endsWith(":")) return "center";
      if (c.endsWith(":")) return "right";
      return "left";
    });
  }

  function isBlockBoundary(lines, i) {
    const line = lines[i];
    if (!line.trim()) return true;
    const fm = FENCE_OPEN_RE.exec(line);
    if (fm && !(fm[1][0] === "`" && fm[2].includes("`"))) return true;
    if (HEADING_RE.test(line) || HR_RE.test(line) || QUOTE_RE.test(line) || LIST_ITEM_RE.test(line)) {
      return true;
    }
    if (i + 1 < lines.length && line.includes("|") && TABLE_SEP_RE.test(lines[i + 1])) {
      return true;
    }
    return false;
  }

  function parseList(lines, startIdx) {
    const first = LIST_ITEM_RE.exec(lines[startIdx]);
    const baseIndent = first[1].replace(/\t/g, "  ").length;
    const ordered = Boolean(first[3]);
    const startNum = ordered ? parseInt(first[3], 10) : 1;
    const items = [];
    let i = startIdx;

    while (i < lines.length) {
      const line = lines[i];
      if (!line.trim()) {
        // Peek ahead: keep list alive only if next non-empty line continues same list level
        let next = i + 1;
        while (next < lines.length && !lines[next].trim()) next++;
        if (next < lines.length) {
          const nm = LIST_ITEM_RE.exec(lines[next]);
          if (nm) {
            const nIndent = nm[1].replace(/\t/g, "  ").length;
            const nOrdered = Boolean(nm[3]);
            if (nIndent === baseIndent && nOrdered === ordered) {
              i = next;
              continue;
            }
          }
        }
        break;
      }

      const m = LIST_ITEM_RE.exec(line);
      if (!m) break;
      const indent = m[1].replace(/\t/g, "  ").length;
      const itemOrdered = Boolean(m[3]);

      if (indent < baseIndent || (indent === baseIndent && itemOrdered !== ordered)) {
        break;
      }
      if (indent > baseIndent) {
        const nested = parseList(lines, i);
        if (items.length) {
          items[items.length - 1].children.push(nested.node);
        }
        i = nested.nextIndex;
        continue;
      }

      let rawBody = m[4];
      let task = null;
      const tm = TASK_RE.exec(rawBody);
      if (tm) {
        task = tm[1].toLowerCase() === "x" ? "checked" : "unchecked";
        rawBody = tm[2];
      }

      const itemLines = [rawBody];
      i++;
      while (i < lines.length) {
        const cont = lines[i];
        if (!cont.trim()) break;
        if (LIST_ITEM_RE.test(cont)) {
          const nextIndent = LIST_ITEM_RE.exec(cont)[1].replace(/\t/g, "  ").length;
          if (nextIndent <= baseIndent) break;
          break; // nested list handled on next outer iteration
        }
        if (isBlockBoundary(lines, i)) break;
        const contIndent = cont.match(/^([ \t]*)/)[1].replace(/\t/g, "  ").length;
        if (contIndent >= baseIndent + 2) {
          itemLines.push(cont.trim());
          i++;
        } else {
          break;
        }
      }

      items.push({
        text: itemLines.join("\n"),
        task,
        children: [],
      });
    }

    return {
      node: { type: "list", ordered, start: startNum, items },
      nextIndex: i,
    };
  }

  function parseBlocks(markdown) {
    const normalized = String(markdown || "").replace(/\r\n/g, "\n");
    const lines = normalized.split("\n");
    const blocks = [];
    let i = 0;

    while (i < lines.length) {
      const line = lines[i];
      if (!line.trim()) {
        i++;
        continue;
      }

      // Fenced code block (supports streaming unclosed fences)
      const fm = FENCE_OPEN_RE.exec(line);
      if (fm && !(fm[1][0] === "`" && fm[2].includes("`"))) {
        const fenceChar = fm[1][0];
        const fenceLen = fm[1].length;
        const lang = fm[2].trim().split(/\s+/)[0] || "";
        const closeRe = new RegExp(`^[ \\t]{0,3}${fenceChar}{${fenceLen},}[ \\t]*$`);
        const codeLines = [];
        let closed = false;
        i++;
        while (i < lines.length) {
          if (closeRe.test(lines[i])) {
            closed = true;
            i++;
            break;
          }
          codeLines.push(lines[i]);
          i++;
        }
        blocks.push({ type: "code", lang, content: codeLines.join("\n"), closed });
        continue;
      }

      // Heading
      const hm = HEADING_RE.exec(line);
      if (hm) {
        blocks.push({ type: "heading", level: hm[1].length, text: hm[2].trim() });
        i++;
        continue;
      }

      // Horizontal rule
      if (HR_RE.test(line)) {
        blocks.push({ type: "hr" });
        i++;
        continue;
      }

      // GFM Pipe Table
      if (i + 1 < lines.length && line.includes("|") && TABLE_SEP_RE.test(lines[i + 1])) {
        const headers = splitTableCells(line);
        const alignments = parseTableAlignments(lines[i + 1]);
        const rows = [];
        i += 2;
        while (i < lines.length && lines[i].trim() && lines[i].includes("|")) {
          if (FENCE_OPEN_RE.test(lines[i]) || HEADING_RE.test(lines[i])) break;
          rows.push(splitTableCells(lines[i]));
          i++;
        }
        blocks.push({ type: "table", headers, alignments, rows });
        continue;
      }

      // Blockquote (including GitHub Alerts [!NOTE], [!TIP], [!IMPORTANT], [!WARNING], [!CAUTION])
      if (QUOTE_RE.test(line)) {
        const qLines = [];
        while (i < lines.length && QUOTE_RE.test(lines[i])) {
          qLines.push(QUOTE_RE.exec(lines[i])[1]);
          i++;
        }
        let alertType = null;
        if (qLines.length && ALERT_RE.test(qLines[0].trim())) {
          alertType = ALERT_RE.exec(qLines[0].trim())[1].toLowerCase();
          qLines.shift();
        }
        blocks.push({
          type: "blockquote",
          alertType,
          children: parseBlocks(qLines.join("\n")),
        });
        continue;
      }

      // Lists (unordered / ordered / nested / task)
      if (LIST_ITEM_RE.test(line)) {
        const parsed = parseList(lines, i);
        blocks.push(parsed.node);
        i = parsed.nextIndex;
        continue;
      }

      // Paragraph
      const pLines = [line];
      i++;
      while (i < lines.length && !isBlockBoundary(lines, i)) {
        pLines.push(lines[i]);
        i++;
      }
      blocks.push({ type: "paragraph", text: pLines.join("\n") });
    }

    return blocks;
  }

  function renderInline(parent, text, doc) {
    let i = 0;
    let plain = "";

    const flushPlain = () => {
      if (!plain) return;
      const parts = plain.split("\n");
      parts.forEach((part, idx) => {
        if (idx > 0) parent.appendChild(doc.createElement("br"));
        if (part) parent.appendChild(doc.createTextNode(part));
      });
      plain = "";
    };

    while (i < text.length) {
      const ch = text[i];

      // Backslash escape
      if (ch === "\\" && i + 1 < text.length && /[\\`*_{}[\]()#+\-.!~|>]/.test(text[i + 1])) {
        plain += text[i + 1];
        i += 2;
        continue;
      }

      // Inline code span (`...` or ``...``)
      if (ch === "`") {
        let ticks = 1;
        while (i + ticks < text.length && text[i + ticks] === "`") ticks++;
        const delim = "`".repeat(ticks);
        const end = text.indexOf(delim, i + ticks);
        if (end !== -1 && !text.slice(i + ticks, end).includes("\n")) {
          flushPlain();
          const code = doc.createElement("code");
          code.className = "md-inline-code";
          code.textContent = text.slice(i + ticks, end).trim();
          parent.appendChild(code);
          i = end + ticks;
          continue;
        }
      }

      // Image ![alt](url)
      if (ch === "!" && text[i + 1] === "[") {
        const closeBracket = text.indexOf("]", i + 2);
        if (closeBracket !== -1 && text[closeBracket + 1] === "(") {
          const closeParen = text.indexOf(")", closeBracket + 2);
          if (closeParen !== -1) {
            const alt = text.slice(i + 2, closeBracket);
            const url = text.slice(closeBracket + 2, closeParen).trim().split(/\s+/)[0];
            flushPlain();
            if (isSafeUrl(url) && /^https?:\/\//i.test(url)) {
              const img = doc.createElement("img");
              img.className = "md-img";
              img.setAttribute("src", url);
              img.setAttribute("alt", alt || "图片");
              img.setAttribute("loading", "lazy");
              parent.appendChild(img);
            } else {
              const badge = doc.createElement("span");
              badge.className = "md-inline-code";
              badge.textContent = `[图片: ${alt || url}]`;
              parent.appendChild(badge);
            }
            i = closeParen + 1;
            continue;
          }
        }
      }

      // Link [label](url)
      if (ch === "[") {
        const closeBracket = text.indexOf("]", i + 1);
        if (closeBracket !== -1 && text[closeBracket + 1] === "(") {
          const closeParen = text.indexOf(")", closeBracket + 2);
          if (closeParen !== -1) {
            const label = text.slice(i + 1, closeBracket);
            const url = text.slice(closeBracket + 2, closeParen).trim().split(/\s+/)[0];
            flushPlain();
            if (isSafeUrl(url)) {
              const a = doc.createElement("a");
              a.className = "md-link";
              a.setAttribute("href", url);
              if (!url.startsWith("#")) {
                a.setAttribute("target", "_blank");
                a.setAttribute("rel", "noopener noreferrer");
              }
              renderInline(a, label || url, doc);
              parent.appendChild(a);
            } else {
              // Unsafe scheme (e.g. javascript:, data:) neutralized to inert text
              renderInline(parent, label, doc);
            }
            i = closeParen + 1;
            continue;
          }
        }
      }

      // Bold + Italic ***...***
      if (text.startsWith("***", i)) {
        const end = text.indexOf("***", i + 3);
        if (end !== -1 && end > i + 3) {
          flushPlain();
          const strong = doc.createElement("strong");
          const em = doc.createElement("em");
          renderInline(em, text.slice(i + 3, end), doc);
          strong.appendChild(em);
          parent.appendChild(strong);
          i = end + 3;
          continue;
        }
      }

      // Bold **...** or __...__
      if (text.startsWith("**", i) || text.startsWith("__", i)) {
        const marker = text.slice(i, i + 2);
        const end = text.indexOf(marker, i + 2);
        if (end !== -1 && end > i + 2) {
          flushPlain();
          const strong = doc.createElement("strong");
          renderInline(strong, text.slice(i + 2, end), doc);
          parent.appendChild(strong);
          i = end + 2;
          continue;
        }
      }

      // Strikethrough ~~...~~
      if (text.startsWith("~~", i)) {
        const end = text.indexOf("~~", i + 2);
        if (end !== -1 && end > i + 2) {
          flushPlain();
          const del = doc.createElement("del");
          renderInline(del, text.slice(i + 2, end), doc);
          parent.appendChild(del);
          i = end + 2;
          continue;
        }
      }

      // Italic *...* (avoid breaking snake_case words with _)
      if (ch === "*" && text[i + 1] !== " " && text[i + 1] !== "*") {
        const end = text.indexOf("*", i + 1);
        if (end !== -1 && end > i + 1 && text[end - 1] !== " ") {
          flushPlain();
          const em = doc.createElement("em");
          renderInline(em, text.slice(i + 1, end), doc);
          parent.appendChild(em);
          i = end + 1;
          continue;
        }
      }

      // Bare http(s) autolink
      if (ch === "h" && (text.startsWith("https://", i) || text.startsWith("http://", i))) {
        const m = /^https?:\/\/[^\s<>"')]+/.exec(text.slice(i));
        if (m) {
          let url = m[0];
          while (/[.,;:!?]$/.test(url)) url = url.slice(0, -1);
          flushPlain();
          const a = doc.createElement("a");
          a.className = "md-link";
          a.setAttribute("href", url);
          a.setAttribute("target", "_blank");
          a.setAttribute("rel", "noopener noreferrer");
          a.textContent = url;
          parent.appendChild(a);
          i += url.length;
          continue;
        }
      }

      plain += ch;
      i++;
    }

    flushPlain();
  }

  function renderBlocks(parent, blocks, doc, options) {
    for (const block of blocks) {
      if (block.type === "heading") {
        // Rendered as styled visual heading <p> so app H1/H2/H3 outline stays WCAG 2.2 AA clean
        const p = doc.createElement("p");
        p.className = `md-heading md-h${Math.min(6, Math.max(1, block.level))}`;
        renderInline(p, block.text, doc);
        parent.appendChild(p);
      } else if (block.type === "paragraph") {
        const p = doc.createElement("p");
        p.className = "md-p";
        renderInline(p, block.text, doc);
        parent.appendChild(p);
      } else if (block.type === "hr") {
        const hr = doc.createElement("hr");
        hr.className = "md-hr";
        parent.appendChild(hr);
      } else if (block.type === "code") {
        const wrap = doc.createElement("div");
        wrap.className = "md-codeblock";

        const head = doc.createElement("div");
        head.className = "md-code-head";
        const lang = doc.createElement("span");
        lang.className = "md-code-lang";
        lang.textContent = block.lang || "code";
        head.appendChild(lang);

        if (options.onCopyCode) {
          const btn = doc.createElement("button");
          btn.type = "button";
          btn.className = "md-code-copy";
          btn.textContent = "复制代码";
          btn.addEventListener("click", () => options.onCopyCode(block.content, btn));
          head.appendChild(btn);
        }

        const pre = doc.createElement("pre");
        const code = doc.createElement("code");
        code.textContent = block.content;
        pre.appendChild(code);

        wrap.append(head, pre);
        parent.appendChild(wrap);
      } else if (block.type === "table") {
        const wrap = doc.createElement("div");
        wrap.className = "md-table-wrap";
        const table = doc.createElement("table");
        table.className = "md-table";

        const thead = doc.createElement("thead");
        const headRow = doc.createElement("tr");
        block.headers.forEach((cell, idx) => {
          const th = doc.createElement("th");
          th.setAttribute("scope", "col");
          const align = block.alignments[idx] || "left";
          if (align !== "left") th.style.textAlign = align;
          renderInline(th, cell, doc);
          headRow.appendChild(th);
        });
        thead.appendChild(headRow);
        table.appendChild(thead);

        if (block.rows.length) {
          const tbody = doc.createElement("tbody");
          for (const row of block.rows) {
            const tr = doc.createElement("tr");
            const colCount = Math.max(block.headers.length, row.length);
            for (let c = 0; c < colCount; c++) {
              const td = doc.createElement("td");
              const align = block.alignments[c] || "left";
              if (align !== "left") td.style.textAlign = align;
              renderInline(td, row[c] || "", doc);
              tr.appendChild(td);
            }
            tbody.appendChild(tr);
          }
          table.appendChild(tbody);
        }

        wrap.appendChild(table);
        parent.appendChild(wrap);
      } else if (block.type === "blockquote") {
        const bq = doc.createElement("blockquote");
        bq.className = block.alertType
          ? `md-blockquote md-alert md-alert-${block.alertType}`
          : "md-blockquote";
        if (block.alertType) {
          const badge = doc.createElement("p");
          badge.className = "md-alert-title";
          badge.textContent = ALERT_LABELS[block.alertType] || block.alertType.toUpperCase();
          bq.appendChild(badge);
        }
        renderBlocks(bq, block.children, doc, options);
        parent.appendChild(bq);
      } else if (block.type === "list") {
        const listEl = doc.createElement(block.ordered ? "ol" : "ul");
        listEl.className = block.ordered ? "md-list md-ol" : "md-list md-ul";
        if (block.ordered && block.start > 1) {
          listEl.setAttribute("start", String(block.start));
        }
        for (const item of block.items) {
          const li = doc.createElement("li");
          li.className = item.task ? "md-task-item" : "md-list-item";
          if (item.task) {
            const box = doc.createElement("span");
            box.className = item.task === "checked" ? "md-task-box is-checked" : "md-task-box";
            box.setAttribute("aria-hidden", "true");
            const sr = doc.createElement("span");
            sr.className = "sr-only";
            sr.textContent = item.task === "checked" ? "已完成：" : "未完成：";
            li.append(box, sr);
          }
          const span = doc.createElement("span");
          renderInline(span, item.text, doc);
          li.appendChild(span);
          if (item.children && item.children.length) {
            renderBlocks(li, item.children, doc, options);
          }
          listEl.appendChild(li);
        }
        parent.appendChild(listEl);
      }
    }
  }

  function renderMarkdown(container, text, options = {}) {
    const doc = options.doc || container.ownerDocument || document;
    container.textContent = "";
    const blocks = parseBlocks(text);
    renderBlocks(container, blocks, doc, options);
    if (options.streaming) {
      const caret = doc.createElement("span");
      caret.className = "streaming-cursor";
      caret.setAttribute("aria-hidden", "true");
      container.appendChild(caret);
    }
  }

  const api = { isMarkdown, isSafeUrl, parseBlocks, renderInline, renderMarkdown };
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
  if (globalScope) {
    globalScope.TranslateCraftMarkdown = api;
  }
})(typeof window !== "undefined" ? window : globalThis);
