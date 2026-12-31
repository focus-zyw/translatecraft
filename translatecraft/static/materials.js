// The generated snapshot survives Harper's in-place edits and view changes.
function createMaterialLibrary(speak, wordDetails, renderMarkdown, workbenchStatus) {
  const el = name => document.getElementById("final-" + name);
  const dialog = el("dialog"), editor = el("editor"), library = el("library");
  const daily = key => document.getElementById("daily-" + key);
  const shelf = key => document.getElementById("books-" + key);
  const versions = el("versions"), editorActions = el("editor-actions");
  let pendingRead, wakeTimer, wakeAt, retries = 0;
  const retryDelays = [5000, 15000, 60000];
  function retryReview() {
    if (retries >= retryDelays.length) return;
    const delay = retryDelays[retries++];
    wakeAt = Date.now() + delay;
    wakeTimer = setTimeout(wakeReview, delay);
  }
  function wakeReview() {
    if (dialog.open && !daily("panel").hidden && Date.now() >= wakeAt) reviewDaily(null, true);
  }
  function leaveDaily() {
    pendingRead?.abort();
    clearTimeout(wakeTimer);
    wakeAt = undefined;
    daily("panel").hidden = true;
  }
  const field = el("text"), left = el("left"), right = el("right");
  const originals = new WeakMap();
  let current, candidate, editorBinding, editorWriteBlocked, initial = "", busy = false, page = 0, queryTimer, diffTimer;
  let generation = 0, comparison;
  const book = name => document.getElementById("material-" + name);
  const exam = book("exam");
  for (const [code, name] of Object.entries(examNames)) exam.add(new Option(name, code));
  exam.onchange = () => search();
  const books = {
    final: ["个人定稿", "定稿", "最终译文"],
    word: ["生词本", "生词", "中文释义"],
    sentence: ["例句本", "例句", "中文译文"],
    expression: ["表达库", "表达", "含义与用法"],
    grammar: ["语法本", "语法点", "语法要点"],
    mistake: ["错题本", "错题", "建议改写（可核对后修改）"],
  };
  let kind = "final";
  const editedFields = new Set();
  const fields = ["content", "us", "uk", "context", "notes"];
  const input = key => key === "content" ? field : el(key);
  const values = () => Object.fromEntries(fields.map(key => [key, input(key).value]));
  const snapshot = () => JSON.stringify(values());
  const isFinal = () => kind === "final";
  const study = () => kind === "grammar" || kind === "mistake";
  const contextName = () => ({ grammar: "分析依据与来源", mistake: "问题片段与修改依据",
    sentence: "来源与场景", word: "来源例句" })[kind] || "使用场景与例句";
  function describe(v) {
    if (isFinal()) return v.content;
    return [v.content, v.us && "美 /" + v.us + "/", v.uk && "英 /" + v.uk + "/",
      v.context && contextName() + " · " + v.context, v.notes && "笔记 · " + v.notes,
      study() && v.generated && "AI 讲解 · " + v.generated].filter(Boolean).join("\n");
  }

  function status(message, error = false) {
    el("status").textContent = message;
    el("status").classList.toggle("final-error", error);
  }
  function dirty() {
    return !editor.hidden && snapshot() !== initial;
  }
  function setEditorVisible(visible) {
    editor.hidden = editorActions.hidden = !visible;
    if (!visible) stopComparison();
  }
  function canLeave() {
    return !busy && (!dirty() || confirm("放弃尚未保存的修改？"));
  }
  dialog.oncancel = event => { if (!canLeave()) event.preventDefault(); };
  el("close").onclick = () => { if (canLeave()) dialog.close(); };
  dialog.onclose = () => {
    stopComparison();
    leaveDaily();
    shelf("panel").hidden = true;
    generation++;
    clearTimeout(queryTimer);
  };
  window.addEventListener("beforeunload", event => {
    if (dialog.open && (dirty() || busy)) {
      event.preventDefault();
      event.returnValue = true;
    }
  });

  const reviewUpgrade = "工作台版本不兼容，请更新并重启服务后刷新复习队列。";
  const bookUpgrade = "本机服务不支持安全修改词书，请更新服务后刷新词书。";
  const editorUpgrade = "本机服务不支持安全编辑材料，请更新服务后重新打开。";
  async function request(payload, done, write = false, onFailure) {
    if (busy) return;
    clearTimeout(queryTimer);
    const token = ++generation;
    pendingRead?.abort();
    const controller = ["daily", "rate", "save", "restore", "delete", "get", "mastery", "book_save", "wordbooks"].includes(payload.action) ? new AbortController() : null;
    pendingRead = write ? null : controller;
    const timeout = controller && setTimeout(() => controller.abort(), 15000);
    if (!dialog.open) dialog.showModal();
    status(write ? "正在写入本机…" : "正在读取材料…");
    busy = write;
    if (write) editorActions.inert = editor.inert = daily("panel").inert = shelf("panel").inert = true;
    let awaitingResponse = false, responseStatus;
    try {
      const body = JSON.stringify({ ...payload, kind });
      const limit = payload.action === "save" ? 2000000 : 512000;
      if (new Blob([body]).size > limit) {
        throw new Error(`材料请求超过 ${limit} 字节，请缩短内容或分段保存。已保留编辑内容。`);
      }
      // A new entry and its read-only verification both carry the source text.
      // A failed probe means no write was attempted, so don't offer reconciliation.
      if (payload.action === "save" || payload.source_text !== undefined) {
        await workbenchStatus(controller?.signal);
        if (token !== generation) return;
        controller?.signal.throwIfAborted();
      }
      awaitingResponse = true;
      // Older servers accept an unguarded rate on /api/materials. Never fall back to it.
      const grading = payload.action === "rate";
      const bookWrite = payload.action === "mastery" || payload.action === "book_save";
      const boundEditor = payload.id !== undefined && payload.generation && ["get", "save", "restore", "delete"].includes(payload.action);
      const path = grading ? "/api/materials/rate" : bookWrite ? "/api/materials/wordbooks" :
        boundEditor ? "/api/materials/edit" : "/api/materials";
      const response = await fetch(path, {
        method: "POST", headers: { "Content-Type": "application/json" }, body, signal: controller?.signal,
        credentials: "omit", redirect: "error",
      });
      responseStatus = response.status;
      if ((grading || bookWrite || boundEditor) && [404, 405].includes(response.status)) {
        awaitingResponse = false;
        throw new Error(grading ? reviewUpgrade : bookWrite ? bookUpgrade : editorUpgrade);
      }
      const data = await response.json();
      if (token !== generation) return;
      controller?.signal.throwIfAborted();
      if (grading && response.ok && (data.generation !== payload.generation || !Number.isSafeInteger(data.scheduled))) {
        throw new Error("评分结果未确认");
      }
      // A malformed success after a guarded write is still an unconfirmed write.
      if (!(bookWrite || (boundEditor && write)) || (!response.ok && response.status < 500)) awaitingResponse = false;
      if (!response.ok) throw new Error(data.error || "操作失败");
      done(data);
    } catch (error) {
      if (token === generation) {
        status(controller?.signal.aborted ? "材料请求超时，请稍后核对。" : error.message, true);
        onFailure?.(awaitingResponse, responseStatus);
      }
    } finally {
      if (controller) clearTimeout(timeout);
      if (pendingRead === controller) pendingRead = null;
      if (token === generation && !shelf("panel").hidden) shelf("list").inert = false;
      if (write) {
        editorActions.inert = editor.inert = daily("panel").inert = shelf("panel").inert = false;
        busy = false;
      }
    }
  }

  const direction = item => item.direction === "zh2en" ? "中 → 英" : "英 → 中";
  const date = value => new Date(value).toLocaleString("zh-CN", { hour12: false });
  const sourceNames = { web: "工作台", hud: "悬浮窗", extension: "浏览器扩展" };
  const origins = channels => channels.map(key => sourceNames[key]).filter(Boolean).join(" / ");
  function search(next = 0) {
    leaveDaily();
    shelf("panel").hidden = true;
    setEditorVisible(false);
    el("back").hidden = true;
    library.hidden = false;
    el("title").textContent = "个人材料库";
    const name = books[kind][1];
    book("kinds").querySelectorAll("[data-kind]").forEach(b => b.setAttribute("aria-pressed", String(b.dataset.kind === kind)));
    book("add").hidden = isFinal();
    exam.hidden = kind !== "word";
    book("key").maxLength = kind === "word" ? 200 : 10000;
    book("key").placeholder = study() ? "输入英文原句，回车后补充详情" : "输入英文" + name + "，回车后补充详情";
    el("query").placeholder = isFinal() ? "搜索原文、生成稿或历次定稿…" :
      study() ? "搜索原句、类型、分析、AI 讲解或笔记…" : "搜索" + name + "、释义、例句或笔记…";
    el("list").replaceChildren();
    el("prev").disabled = el("next").disabled = true;
    if (kind === "word") el("query").placeholder = "搜索生词、原形、释义、例句或笔记…";
    const query = el("query").value;
    request({ action: "search", query, exam: exam.hidden ? "" : exam.value, offset: next * 20 }, data => {
      if (!data || !Array.isArray(data.items) || typeof data.has_more !== "boolean" || data.items.some(item =>
        !item || !Number.isSafeInteger(item.id) || item.id <= 0 ||
        !Number.isSafeInteger(item.current_version) || item.current_version <= 0 ||
        typeof item.source_text !== "string" || typeof item.direction !== "string" || typeof item.topic !== "string" ||
        typeof item.content !== "string")) throw new Error("材料列表不完整，请刷新。");
      const backend = instanceId(data.generation) ? data.generation : null;
      page = next;
      el("prev").disabled = !page;
      el("next").disabled = !data.has_more;
      el("page").textContent = "第 " + (page + 1) + " 页";
      status(data.items.length ? "按最近修改排序 · 清理互译记录不会删除个人材料" :
        el("query").value || (!exam.hidden && exam.value) ? "未找到匹配的" + name : isFinal() ? "还没有定稿。翻译完成后，点击「保存定稿」即可收录。" :
        "还没有" + name + "。可在下方新建，也可从工作台直接收录。");
      for (const item of data.items) {
        const button = document.createElement("button");
        button.type = "button";
        const meta = document.createElement("small");
        meta.textContent = [isFinal() ? direction(item) : item.topic || name, origins((item.channels || "").split(",")),
          "V" + item.current_version, date(item.updated_at)].filter(Boolean).join(" · ");
        const source = document.createElement("span");
        source.textContent = item.source_text;
        const text = document.createElement("strong");
        text.textContent = item.content;
        button.append(meta, source);
        appendVocabulary(button, item.vocabulary, true);
        button.append(text);
        const supported = backend && revisionToken(item.revision_token);
        button.disabled = !supported;
        button.onclick = () => {
          if (busy || library.hidden || button.parentElement !== el("list") || !supported) return;
          openEditor({ id: item.id }, null, query.trim(), { item, generation: backend });
        };
        el("list").append(button);
      }
      if (data.items.length && (!backend || data.items.some(item => !revisionToken(item.revision_token))))
        status("部分材料缺少可核对的标识，请刷新列表或更新本机服务。", true);
    });
  }
  function browse(type) {
    kind = type;
    el("query").value = book("key").value = "";
    search();
    el("query").focus();
  }
  el("open").onclick = () => browse("final");
  book("open").onclick = document.getElementById("nav-library").onclick = () => browse("word");
  const ratingNames = { again: "忘了", hard: "困难", good: "记住了", easy: "轻松" };
  const dueDate = seconds => new Date(seconds * 1000).toLocaleString("zh-CN", {
    month: "long", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false,
  });
  function reviewDaily(score = null, automatic = false) {
    if (busy) return;
    clearTimeout(wakeTimer);
    wakeAt = undefined;
    setEditorVisible(false);
    library.hidden = true;
    daily("panel").hidden = el("back").hidden = false;
    el("title").textContent = "每日复习";
    el("back").textContent = "返回材料库";
    if (!automatic) retries = 0;
    if (!score && !automatic) daily("card").hidden = daily("empty").hidden = true;
    request(score || { action: "daily" }, data => {
      const { card, due, new: fresh, reviewed, scheduled, upcoming, generation: backend } = data;
      if (card && !(typeof backend === "string" && /^[a-f0-9]{32}$/.test(backend))) {
        daily("card").hidden = daily("empty").hidden = true;
        status(reviewUpgrade, true);
        return;
      }
      status(scheduled ? "已评分 · 上一条下次复习时间为 " + dueDate(scheduled)
        : "优先复习到期材料，每天最多加入 " + data.limit + " 条新材料。");
      daily("count").textContent = "今日已练 " + reviewed + " 条 · 到期 " + due + " · 新材料 " + fresh;
      daily("card").hidden = !card;
      daily("empty").hidden = !!card;
      if (!card) {
        daily("empty").textContent = upcoming ? "当前队列已完成。下次复习时间为 " + dueDate(upcoming)
          : "还没有材料。返回材料库添加第一条，或从浏览器和悬浮窗收藏英文。";
        const midnight = new Date(data.now * 1000).setHours(24, 0, 0, 0);
        wakeAt = upcoming ? Math.min(midnight, upcoming * 1000) : midnight;
        const delay = wakeAt - Date.now();
        if (delay <= 0) {
          wakeAt = undefined;
          retryReview();
          return;
        }
        retries = 0;
        wakeTimer = setTimeout(wakeReview, delay);
        return;
      }
      const prompt = { word: "回忆释义和读音", sentence: "试着翻译这句话", expression: "回忆含义与用法",
        grammar: "分析句子结构", mistake: "找出问题并尝试修改", final: "试着翻译原文" };
      daily("prompt").textContent = [books[card.kind][0], card.attempts ? "到期" : "新材料", prompt[card.kind]].join(" · ");
      daily("source").textContent = card.source_text;
      daily("source").scrollTop = 0;
      daily("answer").hidden = daily("ratings").hidden = true;
      daily("reveal").hidden = false;
      daily("edit").onclick = () => {
        leaveDaily();
        kind = card.kind;
        openEditor({ id: card.id });
      };
      daily("reveal").onclick = () => {
        daily("text").textContent = [card.topic, card.content || "尚未填写答案，可在材料中补充。",
          card.us && "美 /" + card.us + "/", card.uk && "英 /" + card.uk + "/", card.context,
          card.notes && "笔记 · " + card.notes].filter(Boolean).join("\n");
        daily("ai").replaceChildren();
        if (card.explanation) renderMarkdown(daily("ai"), card.explanation);
        daily("reveal").hidden = true;
        daily("answer").hidden = daily("ratings").hidden = false;
        daily("answer").scrollTop = 0;
        daily("ratings").replaceChildren(...Object.entries(ratingNames).map(([rating, name]) => {
          const button = document.createElement("button"), hint = document.createElement("small");
          const days = card.intervals[rating];
          hint.textContent = days ? days + " 天后" : "10 分钟后";
          button.type = "button";
          button.className = rating === "good" ? "btn-primary" : "btn-subtle";
          button.dataset.rating = rating;
          button.append(name, hint);
          button.onclick = () => reviewDaily({ action: "rate", generation: backend, id: card.id, base: card.current_version,
            attempts: card.attempts, rating });
          return button;
        }));
      };
      queueMicrotask(() => daily("reveal").focus());
    }, !!score, automatic ? retryReview : score ? gradeFailed : undefined);
  }
  function gradeFailed(uncertain) {
    // A timeout can follow a committed grade. Require a fresh queue before rating again.
    daily("ratings").hidden = true;
    if (uncertain) status("评分结果未确认，请刷新队列核对进度。", true);
    queueMicrotask(() => daily("refresh").focus());
  }
  book("daily").onclick = document.getElementById("learn-daily").onclick = daily("refresh").onclick = () => reviewDaily();
  el("study-word").onclick = () => {
    if (!canLeave()) return;
    reviewDaily();
    daily("refresh").focus();
  };
  const bookNames = { all: "全部词汇", ...examNames };
  let selectedBook = "all", bookPage = 1, bookSnapshot = null;
  function wordRow(item, snapshot) {
    const row = document.createElement("article");
    const main = document.createElement("div"), actions = document.createElement("div");
    const word = document.createElement("strong"), meaning = document.createElement("div");
    word.lang = "en";
    word.textContent = item.word;
    meaning.textContent = item.meaning;
    main.append(word);
    appendVocabulary(main, { tags: item.tags, inherited: [], frequency: item.rank ? {
      word: item.word, source: item.source, rank: item.rank, level: item.source + " #" + item.rank.toLocaleString("en-US")
    } : null }, true);
    main.append(meaning);
    actions.className = "final-bar";
    function action(label, handler) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "btn-subtle";
      button.textContent = label;
      button.onclick = handler;
      actions.append(button);
      return button;
    }
    action("朗读", () => speak(item.word));
    const target = item.kind === "expression" ? "表达库" : "生词本";
    const save = action((item.saved ? "已加入" : "加入") + target,
      () => loadBooks(snapshot.query.page, { action: "book_save", word: item.word }, snapshot));
    save.dataset.bookWrite = "";
    save.disabled = !snapshot.generation || item.saved;
    const mark = action(item.known ? "✓ 已掌握" : "标为掌握",
      () => loadBooks(snapshot.query.page, { action: "mastery", word: item.word, known: !item.known }, snapshot));
    mark.dataset.bookWrite = "";
    mark.disabled = !snapshot.generation;
    mark.setAttribute("aria-pressed", String(item.known));
    mark.title = item.known ? "取消掌握标记" : "同步标记所有词书中的这个词";
    row.append(main, actions);
    return row;
  }
  function resetBookResults() {
    bookSnapshot = null;
    bookPage = 1;
    shelf("verify").hidden = true;
    shelf("list").replaceChildren();
    shelf("page").textContent = "";
    shelf("prev").disabled = shelf("next").disabled = true;
    shelf("jump").inert = true;
  }
  function validBookPage(data, state) {
    const count = n => Number.isSafeInteger(n) && n >= 0;
    return data && count(data.count) && count(data.page) && count(data.pages) && data.page > 0 && data.page <= data.pages &&
      Array.isArray(data.items) && data.items.length <= data.count && (data.items.length > 0) === (data.count > 0) &&
      Object.keys(bookNames).every(code => {
        const stats = data.stats?.[code];
        return stats && count(stats.total) && count(stats.known) && stats.known <= stats.total;
      }) && data.items.every(row => row &&
        typeof row.word === "string" && row.word.length > 0 && typeof row.meaning === "string" &&
        typeof row.known === "boolean" && typeof row.saved === "boolean" &&
        (state === "all" || row.known === (state === "known")) && ["word", "expression"].includes(row.kind) && count(row.rank) && typeof row.source === "string" &&
        Array.isArray(row.tags) && row.tags.every(tag => typeof tag === "string"));
  }
  function loadBooks(next = 1, change = null, source = null) {
    if (busy || shelf("panel").hidden || (change && (!source?.generation || source !== bookSnapshot))) return;
    const list = shelf("list");
    bookSnapshot = null;
    for (const button of list.querySelectorAll("[data-book-write]")) button.disabled = true;
    shelf("verify").hidden = true;
    const scroll = change ? list.scrollTop : 0;
    list.inert = true;
    const query = source?.query || { exam: selectedBook, query: shelf("query").value,
      state: shelf("state").value, order: shelf("order").value, page: next };
    const payload = change ? { ...query, ...change, generation: source.generation } : { ...query, action: "wordbooks" };
    request(payload, data => {
      if (!validBookPage(data, query.state)) throw new Error("词书结果不完整，请刷新词书。");
      const identity = typeof data.generation === "string" && /^[a-f0-9]{32}$/.test(data.generation) ? data.generation : null;
      if (change) {
        const updated = data.items.find(row => row.word === change.word);
        const matches = updated ? (change.action === "mastery" ? updated.known === change.known : updated.saved)
          : query.state !== "all";
        if (identity !== source.generation || !matches) throw new Error("词书回执未确认");
      }
      const snapshot = { generation: identity, query: { ...query, page: data.page } };
      const rows = data.items.map(item => wordRow(item, snapshot));
      bookPage = data.page;
      for (const button of shelf("stats").children) {
        const code = button.dataset.exam, { known, total } = data.stats[code];
        const percent = total ? known * 100 / total : 0;
        button.setAttribute("aria-pressed", String(query.exam === code));
        button.querySelector("progress").max = total;
        button.querySelector("progress").value = known;
        button.querySelector("small").textContent = known.toLocaleString("en-US") + " / " + total.toLocaleString("en-US");
        button.querySelector("b").textContent = percent > 0 && percent < .01 ? "<0.01%" :
          Math.floor(percent * 100) / 100 + "%";
      }
      list.replaceChildren(...rows);
      bookSnapshot = snapshot;
      if (!data.count) list.textContent = "没有匹配的词条，试试其他关键词或掌握状态。";
      list.scrollTop = scroll;
      shelf("page").textContent = data.count + " 条 · 第 " + data.page + " / " + data.pages + " 页";
      shelf("jump").inert = false;
      shelf("number").max = data.pages;
      shelf("number").value = bookPage;
      shelf("prev").disabled = bookPage <= 1;
      shelf("next").disabled = bookPage >= data.pages;
      shelf("verify").hidden = !!identity;
      status(!identity ? bookUpgrade : change ? change.word + (change.action === "book_save" ? " 已收藏" :
        change.known ? " 已标为掌握" : " 已取消掌握标记") : "ECDICT · " + bookNames[query.exam] + " · 备考参考词表", !identity);
    }, !!change, uncertain => {
      shelf("verify").hidden = false;
      if (change && uncertain)
        status(change.word + " 的保存结果未确认，请核对本机状态后再操作。当前显示写入前的词书。", true);
      else if (list.childElementCount)
        status(el("status").textContent + " 当前显示上次读取的词书。", true);
    });
  }
  shelf("verify").onclick = () => loadBooks(bookPage);
  for (const [code, name] of Object.entries(bookNames)) {
    const button = document.createElement("button");
    button.type = "button";
    button.dataset.exam = code;
    const meter = document.createElement("progress");
    meter.setAttribute("aria-label", name + "覆盖率");
    button.append(name, document.createElement("b"), meter, document.createElement("small"));
    button.onclick = () => {
      if (busy) return;
      if (selectedBook !== code) resetBookResults();
      selectedBook = code;
      loadBooks();
    };
    shelf("stats").append(button);
  }
  shelf("query").oninput = () => {
    if (busy) return;
    resetBookResults();
    generation++;
    clearTimeout(queryTimer);
    queryTimer = setTimeout(() => loadBooks(), 180);
  };
  shelf("state").onchange = shelf("order").onchange = () => {
    if (busy) return;
    resetBookResults();
    loadBooks();
  };
  shelf("prev").onclick = () => loadBooks(bookPage - 1);
  shelf("next").onclick = () => loadBooks(bookPage + 1);
  shelf("jump").onsubmit = event => {
    event.preventDefault();
    loadBooks(shelf("number").valueAsNumber);
  };
  book("books").onclick = document.getElementById("learn-books").onclick = () => {
    leaveDaily();
    setEditorVisible(false);
    library.hidden = true;
    el("back").hidden = shelf("panel").hidden = false;
    el("title").textContent = "词书中心";
    el("back").textContent = "返回材料库";
    loadBooks(bookPage);
  };
  if (location.hash === "#materials") browse("sentence");
  window.addEventListener("focus", () => {
    wakeReview();
    if (dialog.open && !library.hidden && !busy && !el("query").matches(":focus")) search(page);
  });
  book("refresh").onclick = () => search();
  for (const button of book("kinds").querySelectorAll("[data-kind]")) button.onclick = () => browse(button.dataset.kind);
  book("add").onsubmit = event => {
    event.preventDefault();
    collect(kind, book("key").value);
  };
  function collect(type, source, details = {}) {
    if (!source.trim()) {
      browse(type);
      book("key").focus();
      return;
    }
    kind = type;
    el("query").value = book("key").value = "";
    openEditor({ source_text: study() ? source : source.trim().replace(/\s+/g, " "),
      direction: "en2zh", topic: details.topic || "" }, { content: "", ...details });
  }
  book("speak").onclick = () => speak(current.source_text);
  for (const button of book("extract").querySelectorAll("button")) {
    button.onmousedown = e => e.preventDefault();
    button.onclick = () => {
      if (dirty()) return status("请先保存例句的修改。", true);
      const selection = window.getSelection();
      const text = selection.toString().trim();
      if (!/[a-z]/i.test(text) || !el("source").contains(selection.anchorNode) ||
          !el("source").contains(selection.focusNode)) return status("请先在例句中选中英文。", true);
      if (button.dataset.extract === "word" && /\s/.test(text)) return status("请选择一个词，短语可用「摘录表达」。", true);
      collect(button.dataset.extract, text, { context: current.source_text });
    };
  }
  book("collect").onclick = () => {
    if (dirty()) return status("请先保存修改，再收录例句。", true);
    const en = current.direction === "en2zh";
    collect("sentence", en ? current.source_text : field.value, {
      content: en ? field.value : current.source_text, context: "个人定稿 · V" + current.current_version,
    });
  };
  el("prev").onclick = () => search(page - 1);
  el("next").onclick = () => search(page + 1);
  el("back").onclick = () => { if (canLeave()) browse(kind); };
  el("query").oninput = () => {
    // Old rows and page controls must not act on the new query during debounce.
    page = 0;
    el("list").replaceChildren();
    el("prev").disabled = el("next").disabled = true;
    el("page").textContent = "";
    generation++;
    clearTimeout(queryTimer);
    queryTimer = setTimeout(() => search(), 180);
  };

  function openEditor(identity, proposal = null, query = "", selection = null) {
    el("back").textContent = "返回" + books[kind][0];
    if (!selection) {
      setEditorVisible(false);
      library.hidden = true;
      el("back").hidden = false;
    }
    const bind = selection ? {
      generation: selection.generation, base_token: selection.item.revision_token, base: selection.item.current_version,
    } : {};
    request({ action: "get", ...identity, ...bind, editor_view: true, query }, data => {
      if (selection) {
        const { material, generation: backend } = data;
        const item = selection.item;
        if (backend !== selection.generation) throw new Error("无法确认材料来源，请刷新列表。");
        if (material === null) throw new Error("材料已被删除，请刷新列表。");
        const mismatched = "材料与列表所选条目不一致，请刷新列表。";
        if (!validEditorMaterial(material, item.id) || material.current_version < item.current_version ||
          material.versions[0].material_id !== item.id || listPreview(material.source_text) !== item.source_text ||
          material.direction !== item.direction || material.topic !== item.topic) throw new Error(mismatched);
        const token = material.revision_token;
        const same = material.current_version === item.current_version;
        if (same ? token !== item.revision_token || listPreview(material.versions[0].content) !== item.content :
          !instanceId(token) || token === item.revision_token) throw new Error(mismatched);
      }
      if (data.material === null && !proposal) throw new Error("材料已被删除，请返回列表。");
      if (data.material !== null && !validEditorMaterial(data.material, identity.id))
        throw new Error("材料记录不完整，请重新打开。");
      if (!isFinal() && data.material && proposal) {
        if (study() && proposal.generated && proposal.generated !== data.material.versions[0].generated) {
          show(data.material, { ...data.material.versions[0], generated: proposal.generated, model: proposal.model || "" },
            "已带入新的 AI 讲解，保留原有内容与笔记。确认保存后才会追加版本。", data.generation);
          return;
        }
        show(data.material, null, "已收录，已打开原条目。修改后可保存新版本。", data.generation);
        return;
      }
      show(data.material || { ...identity, vocabulary: data.vocabulary, current_version: 0, versions: [] },
        proposal, undefined, data.generation);
      if (kind === "word" && !data.material && !proposal.us && !proposal.uk) {
        const token = generation;
        status("正在本地查询释义和音标，也可直接填写。");
        wordDetails(identity.source_text).then(details => {
          if (generation !== token) return;
          const unchanged = !dirty();
          for (const key of ["us", "uk", "content"]) {
            if (!editedFields.has(key) && !input(key).value) input(key).value = details[key];
          }
          if (unchanged) initial = snapshot();
          status("可核对释义和音标，补充语境后保存。");
        }).catch(() => {
          if (generation === token) status("未能自动查词，可手动填写。");
        });
      }
      if (query) {
        const matches = text => text.toLowerCase().includes(query.toLowerCase());
        if (matches(current.source_text) || matches(current.topic || "") || matches(describe(draftValues()))) return;
        // Keep the current edit base. The extra match belongs to this same snapshot.
        if (data.match && data.match.material_id === current.id &&
            current.version_index?.some(v => v.version === data.match.version)) {
          current.versions.push(data.match);
        }
        const match = current.versions.find(v => matches(describe(v)) || matches(v.generated));
        if (match) {
          const generated = isFinal() && !matches(match.content);
          left.value = generated ? "generated" : String(current.current_version);
          right.value = String(match.version);
          if (versions.open) compare();
          else versions.open = true;
          status("关键词命中 V" + match.version + (generated ? " 的生成稿" : "") + "，编辑框保留最新版。");
        }
      }
    });
  }
  function lockEditorWrites(locked) {
    for (const action of ["save", "restore", "delete"]) el(action).disabled = locked;
  }
  const instanceId = value => typeof value === "string" && /^[a-f0-9]{32}$/.test(value);
  const revisionToken = value => value === "" || instanceId(value);
  // SQLite's list preview counts Unicode code points, not UTF-16 units.
  const listPreview = value => Array.from(value.slice(0, 320)).slice(0, 160).join("");
  const savedKeys = [...fields, "generated", "model", "gear", "variant"];

  function validEditorMaterial(material, id) {
    return material && Number.isSafeInteger(material.id) && material.id > 0 &&
      (id === undefined || material.id === id) && material.kind === kind && typeof material.source_text === "string" &&
      Number.isSafeInteger(material.current_version) && material.current_version > 0 &&
      Array.isArray(material.versions) && material.versions[0]?.version === material.current_version &&
      typeof material.versions[0].content === "string";
  }

  function show(material, proposal, message, backend, keepVersions = false) {
    el("verify").hidden = true;
    el("verify").onclick = null;
    editorBinding = validEditorMaterial(material) && instanceId(backend) && revisionToken(material.revision_token)
      ? { generation: backend, base_token: material.revision_token } : null;
    const readOnly = material.current_version !== 0 && !editorBinding;
    lockEditorWrites(editorWriteBlocked = readOnly);
    el("export").disabled = readOnly;
    editedFields.clear();
    current = material;
    candidate = proposal;
    const version = material.current_version;
    el("study-word").hidden = kind !== "word" || !version;
    const draft = proposal || material.versions[0];
    library.hidden = true;
    setEditorVisible(true);
    el("back").hidden = false;
    const [title, name, label] = books[kind];
    el("title").textContent = version ? title + " · V" + version : "新建" + name;
    el("meta").textContent = isFinal() ? [direction(material), draft.gear + " 档", draft.variant, draft.model].filter(Boolean).join(" · ") :
      [material.topic, version ? "最近修改 · " + date(material.updated_at) : ""].filter(Boolean).join(" · ") || "英文原文";
    el("source").textContent = material.source_text;
    book("vocabulary").replaceChildren();
    appendVocabulary(book("vocabulary"), material.vocabulary);
    if (material.origins?.length) el("meta").textContent += " · " + origins(material.origins);
    book("ai").hidden = !study() || !draft.generated;
    book("ai-body").replaceChildren();
    if (!book("ai").hidden) {
      book("ai-title").textContent = ["AI 中文讲解", draft.model].filter(Boolean).join(" · ");
      renderMarkdown(book("ai-body"), draft.generated);
    }
    el("label").textContent = label;
    field.rows = isFinal() || kind === "grammar" ? 5 : 2;
    book("fields").hidden = book("speak").hidden = isFinal();
    book("ipa").hidden = kind !== "word";
    book("extract").hidden = kind !== "sentence" || !version;
    book("context-label").textContent = contextName();
    el("context").rows = study() ? 4 : 2;
    book("collect").hidden = !isFinal() || !version || Boolean(proposal);
    versions.hidden = !isFinal() && !version;
    if (!keepVersions || versions.hidden) {
      versions.open = false;
      el("before").textContent = el("after").textContent = el("diff-note").textContent = "";
      el("restore").hidden = true;
    }
    el("version-summary").textContent = version ? "版本历史与导出" : "与原始生成稿对比";
    el("copy").textContent = isFinal() ? "复制译文" : "复制英文";
    el("delete").textContent = "删除" + name;
    for (const key of fields) input(key).value = draft[key] || "";
    initial = snapshot();
    el("draft-state").hidden = version > 0;
    el("save").textContent = version ? "保存新版本" : "保存" + name;
    el("delete").hidden = el("export").hidden = !version;
    left.replaceChildren(new Option("原始生成稿", "generated"));
    if (!isFinal()) left.replaceChildren();
    right.replaceChildren(new Option("当前编辑内容", "edit"));
    for (const v of material.version_index || material.versions) {
      const title = "V" + v.version + " · " + date(v.created_at) + " · " + v.variant +
        (v.restored_from ? " · 恢复自 V" + v.restored_from : "");
      left.add(new Option(title, v.version));
      right.add(new Option(title, v.version));
    }
    if (version && proposal) left.value = String(version);
    status(readOnly ? (message ? message + " " : "") + editorUpgrade :
      message || (version && proposal ? "此原文已有定稿。保存将追加版本，旧稿仍可恢复。" :
      "保存在本机，与模型缓存和互译记录分开管理。"), readOnly);
    compare();
    dialog.scrollTop = 0;
    el("title").focus({preventScroll: true});
  }
  const revision = select => current.versions.find(v => v.version === Number(select.value));
  const draftValues = () => ({ ...values(), generated: (candidate || current.versions[0])?.generated });
  // Comparison reads must not cancel an export or change the draft's conflict base.
  async function loadRevision(version) {
    const material = current, binding = editorBinding;
    if (!binding) {
      el("diff-note").textContent = editorUpgrade;
      return;
    }
    const controller = comparison = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 15000);
    try {
      const response = await fetch("/api/materials/edit", {
        method: "POST", headers: { "Content-Type": "application/json" }, signal: controller.signal,
        body: JSON.stringify({ action: "revision", kind, id: material.id, version,
          base: material.current_version, ...binding }),
        credentials: "omit", redirect: "error",
      });
      if (!response.ok) throw new Error("历史版本读取失败");
      const data = await response.json();
      const item = data.revision;
      controller.signal.throwIfAborted();
      if (current !== material || comparison !== controller || editor.hidden || !dialog.open || !versions.open) return;
      if (data.generation !== binding.generation || item?.material_id !== material.id || item.version !== version ||
          typeof item.content !== "string" || typeof item.generated !== "string") throw new Error("历史版本不匹配");
      material.versions.push(item);
      compare();
    } catch {
      if (comparison === controller && current === material) {
        el("diff-note").textContent = "读取失败，请重新选择版本或重新打开材料。";
      }
    } finally {
      clearTimeout(timeout);
    }
  }
  function stopComparison() {
    clearTimeout(diffTimer);
    comparison?.abort();
    comparison = null;
  }
  function compare() {
    stopComparison();
    if (editor.hidden || !dialog.open) return;
    book("correction").hidden = kind !== "mistake" || !field.value;
    if (!book("correction").hidden) {
      renderMaterialDiff(document.getElementById("mistake-before"), document.getElementById("mistake-after"),
        current.source_text, field.value);
    }
    if (!versions.open || versions.hidden) return;
    if (current.version_index) {
      // Retain only the latest revision and the two selected for comparison.
      const selected = [Number(left.value), Number(right.value)].filter(Boolean);
      current.versions = current.versions.filter(v => v.version === current.current_version || selected.includes(v.version));
      const missing = selected.find(n => !current.versions.some(v => v.version === n));
      if (missing) {
        el("restore").hidden = true;
        el("before").textContent = el("after").textContent = "";
        el("diff-note").textContent = "正在读取历史版本…";
        loadRevision(missing);
        return;
      }
    }
    const target = revision(right);
    if (isFinal()) left.options[0].textContent = target ? "V" + target.version + " 的生成稿" : "原始生成稿";
    const before = revision(left) ? describe(revision(left)) : (target || candidate || current.versions[0]).generated;
    const after = describe(target || draftValues());
    el("restore").hidden = !target || target.version === current.current_version;
    if (target) el("restore").textContent = "恢复 V" + target.version + " 为新版本";
    el("diff-note").textContent = renderMaterialDiff(el("before"), el("after"), before, after);
  }
  versions.ontoggle = compare;
  left.onchange = right.onchange = compare;
  for (const key of fields) input(key).oninput = () => {
    editedFields.add(key);
    el("draft-state").hidden = current.current_version > 0 && !dirty();
    clearTimeout(diffTimer);
    right.value = "edit";
    if (versions.open || kind === "mistake") diffTimer = setTimeout(compare, 140);
  };
  function write(action) {
    if (busy || editor.hidden || editorWriteBlocked || !current ||
        (!editorBinding && (current.current_version !== 0 || !candidate))) return;
    const identity = editorBinding ? { id: current.id } :
      { source_text: current.source_text, direction: current.direction, topic: current.topic || "" };
    const binding = editorBinding;
    const base = { base: current.current_version, ...binding };
    const payload = { action, ...identity, ...base, editor_view: true };
    let restoredVersion;
    if (action === "save") {
      if (isFinal() && !field.value.trim()) return status("请输入最终译文。", true);
      if (isFinal()) Object.assign(payload, candidate, { content: field.value });
      else Object.assign(payload, values());
      if (study() && candidate?.generated) Object.assign(payload, { generated: candidate.generated, model: candidate.model || "" });
    } else if (action === "restore") {
      const selected = revision(right);
      if (!selected || !confirm("将 V" + selected.version + " 恢复为新版本，保留全部历史。" +
             (dirty() ? "未保存的编辑将丢失。" : ""))) return;
      payload.version = selected.version;
      restoredVersion = selected;
    } else if (!confirm("永久删除本条" + books[kind][1] + "及全部版本？原互译记录不受影响。")) return;
    const draft = snapshot();
    const matchesFields = latest => action === "restore"
      ? savedKeys.every(key => latest[key] === restoredVersion[key])
      : savedKeys.every(key => !(key in payload) || latest[key] === payload[key]);
    el("verify").hidden = true;
    request(payload, data => {
      if (binding) {
        const material = data.material;
        const latest = material?.versions?.[0];
        const version = material?.current_version;
        const sameBase = version === base.base && material?.revision_token === base.base_token;
        const newBase = version === base.base + 1 && instanceId(material?.revision_token) &&
          material.revision_token !== base.base_token && (action !== "restore" || latest?.restored_from === payload.version);
        const confirmed = action === "delete" ? data.deleted === true : validEditorMaterial(material, identity.id) &&
          (data.unchanged === true ? sameBase : newBase) && matchesFields(latest);
        if (data.generation !== binding.generation || !confirmed) throw new Error("材料操作回执未确认");
      }
      if (action === "delete" && data.deleted === true) {
        queueMicrotask(() => search());
        return;
      }
      const message = data.unchanged ? "内容与最新版本相同，未重复保存。" :
        (action === "restore" ? "已恢复为 " : "已保存 ") + "V" + data.material.current_version;
      show(data.material, null, message, data.generation, true);
    }, true, (uncertain, code) => {
      if (binding && (uncertain || code === 409 || code === 404 || code === 405)) {
        lockEditorWrites(editorWriteBlocked = true);
      }
      if (!uncertain) return;
      el("verify").textContent = action === "delete" ? "核对删除结果" : "核对保存结果";
      status((action === "delete" ? "删除" : "保存") + "结果未确认，请先核对本机记录。", true);
      el("verify").hidden = false;
      el("verify").onclick = () => {
        request({ action: "get", ...identity, ...base, ...(binding ? {} : { editor_view: true }) }, data => {
          const { material } = data;
          if (binding && (data.generation !== binding.generation ||
              (material !== null && (!validEditorMaterial(material, identity.id) || !revisionToken(material.revision_token)))))
            throw new Error("无法确认材料状态，请重新打开材料。");
          if (action === "delete") {
            if (material) {
              status("该材料仍在本机，最新为 V" + material.current_version + "。已保留编辑内容，请按需复制后重新打开。");
            } else {
              el("verify").hidden = el("delete").hidden = el("export").hidden = true;
              lockEditorWrites(editorWriteBlocked = true);
              status("该材料已不存在。已保留编辑内容，请按需复制后返回材料库。");
            }
            return;
          }
          const latest = material?.versions[0];
          // Identical saves and restores intentionally keep the current version.
          const unchanged = latest && latest.version === payload.base &&
            (!binding || material.revision_token === binding.base_token);
          const advanced = latest && latest.version === payload.base + 1 &&
            (!binding || (instanceId(material.revision_token) && material.revision_token !== binding.base_token));
          const restored = action === "restore" && material?.versions.find(v => v.version === payload.version);
          const matches = latest && (unchanged || advanced) &&
            (action !== "restore" || (restored && (unchanged || latest.restored_from === payload.version))) &&
            matchesFields(latest);
          if (!matches || snapshot() !== draft) {
            status("未能核对保存结果或编辑内容已变化。已保留草稿，请复制后再重新打开。", true);
            return;
          }
          show(material, null, "已核对本机保存版本 V" + latest.version, data.generation, true);
        });
      };
    });
  }
  for (const action of ["save", "restore", "delete"]) el(action).onclick = () => write(action);
  el("copy").onclick = async () => {
    try {
      await navigator.clipboard.writeText(isFinal() ? field.value : current.source_text);
      status(isFinal() ? "已复制当前编辑内容。" : "已复制英文。");
    } catch {
      if (isFinal()) field.select();
      else window.getSelection().selectAllChildren(el("source"));
      status("已选中内容，请按 Ctrl+C 复制。");
    }
  };
  el("export").onclick = () => {
    // Export the saved history without changing the editor's draft or conflict base.
    if (editor.hidden || !dialog.open || !editorBinding || el("export").hidden) return;
    const source = current, binding = editorBinding;
    request({ action: "get", id: source.id, base: source.current_version, ...binding }, data => {
      if (current !== source || editor.hidden || !dialog.open) return;
      const { material } = data;
      if (data.generation !== binding.generation)
        throw new Error("无法确认导出内容所属的材料，请重新打开材料。");
      if (material === null) return status("材料已被删除，无法导出。已保留编辑内容。", true);
      if (!validEditorMaterial(material, source.id) || material.source_text !== source.source_text ||
          material.current_version < source.current_version ||
          (material.current_version === source.current_version
            ? material.revision_token !== binding.base_token
            : !instanceId(material.revision_token) || material.revision_token === binding.base_token))
        throw new Error("导出内容与当前材料不匹配，请重新打开材料。");
      if (material.versions.length !== material.current_version ||
          material.versions.some((version, index) => version?.material_id !== source.id ||
            version.version !== material.current_version - index ||
            typeof version.content !== "string" || typeof version.generated !== "string"))
        throw new Error("历史记录不完整，无法导出。请重新打开材料。");
      const a = document.createElement("a");
      a.href = URL.createObjectURL(new Blob([JSON.stringify(material, null, 2)], { type: "application/json" }));
      a.download = "translatecraft-" + material.kind + "-" + material.id + ".json";
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 1000);
      status("已导出本条材料的所有已保存版本，最新为 V" + material.current_version + "。");
    });
  };

  function fromResult(res, variant) {
    kind = "final";
    openEditor({ source_text: res.source_text, direction: res.direction }, {
      content: variant?.text ?? res.translation, generated: originals.get(variant || res),
      gear: res.gear, model: res.model || "", variant: variant ? variant.index + " · " + variant.label : "快速译文",
    });
  }
  return {
    collect,
    reset() { el("create").hidden = false; el("create").disabled = true; el("create").onclick = null; },
    bind(res) {
      if (!originals.has(res)) originals.set(res, res.translation);
      for (const v of res.variants || []) if (!originals.has(v)) originals.set(v, v.text);
      const multi = res.gear === 2 && res.variants?.length;
      el("create").hidden = Boolean(multi);
      el("create").disabled = !res.translation;
      el("create").onclick = () => fromResult(res);
    },
    variantButton(res, variant) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "btn-subtle final-variant";
      button.textContent = "保存此版";
      button.onclick = () => fromResult(res, variant);
      return button;
    },
  };
}

// Word / CJK character diff with a bounded matrix for large Markdown documents.
function renderMaterialDiff(left, right, a, b) {
  left.textContent = a;
  right.textContent = b;
  if (a === b) return "两侧内容一致";
  const split = s => s.match(/[a-zA-Z0-9_]+|\s+|./gu) || [];
  const x = split(a), y = split(b);
  let start = 0, m = x.length, n = y.length;
  while (start < m && start < n && x[start] === y[start]) start++;
  while (m > start && n > start && x[m - 1] === y[n - 1]) { m--; n--; }
  if ((m - start + 1) * (n - start + 1) > 1200000) {
    return "长文差异较多，已切换为全文并排对照";
  }
  const width = n - start + 1;
  const lengths = new Uint32Array((m - start + 1) * width);
  const at = (i, j) => (i - start) * width + j - start;
  for (let i = m - 1; i >= start; i--) for (let j = n - 1; j >= start; j--) {
    const k = at(i, j);
    lengths[k] = x[i] === y[j] ? lengths[k + width + 1] + 1 : Math.max(lengths[k + width], lengths[k + 1]);
  }
  left.textContent = right.textContent = x.slice(0, start).join("");
  function append(parent, tag, word) {
    const last = parent.lastChild;
    if (last && last.nodeName === tag.toUpperCase()) last.firstChild.appendData(word);
    else {
      const part = document.createElement(tag);
      part.textContent = word;
      parent.append(part);
    }
  }
  let i = start, j = start;
  while (i < m || j < n) {
    if (i < m && j < n && x[i] === y[j]) {
      append(left, "span", x[i++]);
      append(right, "span", y[j++]);
    } else if (j === n || (i < m && lengths[at(i + 1, j)] >= lengths[at(i, j + 1)])) {
      append(left, "del", x[i++]);
    } else append(right, "ins", y[j++]);
  }
  const suffix = x.slice(m).join("");
  left.append(suffix);
  right.append(suffix);
  return "左侧删除 · 右侧新增";
}
