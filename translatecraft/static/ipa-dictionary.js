"use strict";

// Resolve personal readings at display time. The cached model results stay
// untouched, so editing one accent or deleting a word needs no re-analysis.
function createIpaDictionary(onChange) {
  const storageKey = "tc_ipa_dictionary_v1";
  const byId = id => document.getElementById(id);
  const dialog = byId("ipa-dictionary"), form = byId("ipa-edit");
  const entry = byId("ipa-entry"), us = byId("ipa-us"), uk = byId("ipa-uk");
  const status = byId("ipa-save-status"), list = byId("ipa-entries");
  const key = word => word.replaceAll("’", "'").toLowerCase();
  const entries = new Map();
  const clean = value => value.trim().replace(/^\/([^/]+)\/$/, "$1").trim().normalize("NFC");
  const valid = value => !value || (/^[\p{Script=Latin}\p{M}ˈˌːˑ. ᵊʰʷʲ̃-]+$/u.test(value)
    && /\p{Script=Latin}/u.test(value) && value.length <= 160);

  function read() {
    try {
      const saved = JSON.parse(localStorage.getItem(storageKey) || "[]");
      entries.clear();
      for (const item of saved) {
        if (typeof item?.word === "string" && typeof item.us === "string" && typeof item.uk === "string") {
          entries.set(key(item.word), item);
        }
      }
    } catch { /* Storage may be unavailable. Report a failure on explicit save. */ }
  }
  read();

  function fill(word) {
    entry.value = word;
    const item = entries.get(key(word));
    us.value = item?.us || "";
    uk.value = item?.uk || "";
    status.textContent = "";
  }

  function change(word, item) {
    const next = new Map(entries);
    if (item) next.set(key(word), item);
    else next.delete(key(word));
    try {
      localStorage.setItem(storageKey, JSON.stringify(Array.from(next.values())));
    } catch {
      status.textContent = "保存失败，请检查浏览器的本地存储权限或剩余空间。";
      return;
    }
    read();
    fill("");
    renderList();
    status.textContent = word + (item ? " 已保存" : " 已移除，恢复自动选音");
    onChange();
  }

  function renderList() {
    list.replaceChildren();
    if (!entries.size) list.textContent = "暂无词条。可以从单词卡片添加自定义音标。";
    for (const item of entries.values()) {
      const row = document.createElement("div");
      row.className = "sheet-controls";
      const name = document.createElement("strong");
      name.textContent = item.word;
      const label = document.createElement("span");
      label.textContent = "美 " + (item.us || "自动") + " · 英 " + (item.uk || "自动");
      const edit = document.createElement("button");
      edit.className = "btn-subtle";
      edit.textContent = "编辑";
      edit.onclick = () => { fill(item.word); us.focus(); };
      const remove = document.createElement("button");
      remove.className = "btn-ghost";
      remove.textContent = "移除";
      remove.onclick = () => change(item.word, null);
      row.append(name, label, edit, remove);
      list.append(row);
    }
  }

  function open(word = "") {
    fill(word);
    renderList();
    dialog.showModal();
    (word ? us : entry).focus();
  }
  byId("ipa-dictionary-btn").onclick = () => open();
  byId("ipa-dictionary-close").onclick = () => dialog.close();
  entry.onchange = () => fill(entry.value.trim());
  form.onreset = () => { status.textContent = ""; };
  form.onsubmit = event => {
    event.preventDefault();
    const word = entry.value.trim();
    const item = { word, us: clean(us.value), uk: clean(uk.value) };
    if (!/^[a-z][a-z0-9]*(?:['’-][a-z0-9]+)*$/i.test(word)) {
      status.textContent = "请输入一个英文单词或技术词，可含数字、撇号和连字符。";
    } else if ((!item.us && !item.uk) || !valid(item.us) || !valid(item.uk)) {
      status.textContent = "请至少填写一种口音的 IPA，可带一对斜线。";
    } else {
      change(word, item);
    }
  };
  window.addEventListener("storage", event => {
    if (event.key !== storageKey && event.key !== null) return;
    read();
    renderList();
    onChange();
  });

  function resolve(token, dialect) {
    const personal = entries.get(key(token.text))?.[dialect];
    if (personal) return { ipa: personal, source: "个人词典" };
    if (token.parts) {
      const parts = token.parts.map(part => resolve(part, dialect));
      if (parts.every(part => part.ipa)) {
        return {
          ipa: parts.map(part => part.ipa).join(" "),
          source: [...new Set(parts.map(part => part.source))].join(" + "),
        };
      }
    }
    return { ipa: token[dialect], source: token.sources?.[dialect] || "未收录" };
  }

  return { open, resolve, has: word => entries.has(key(word)) };
}
