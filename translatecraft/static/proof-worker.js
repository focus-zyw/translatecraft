import { binary, Dialect, LocalLinter, SuggestionKind } from "./harper.js";

const linter = new LocalLinter({ binary });
let activePreferences;

async function configure(dialect, words) {
  const key = JSON.stringify([dialect, words]);
  if (activePreferences === key) return;
  // Harper recreates its dictionary when switching dialects.
  activePreferences = undefined;
  await linter.setDialect(dialect === "uk" ? Dialect.British : Dialect.American);
  await linter.clearWords();
  if (words.length) await linter.importWords(words);
  activePreferences = key;
}

// Keep the original offsets and reject even partial edits to protected phrases.
function protectedRanges(text, terms) {
  const ranges = [];
  const technical = /\x60+[^\x60\n]*\x60+|(?:https?:\/\/|www\.)\S+|(?:[A-Za-z]:\\|\.{0,2}\/)[^\s]+|--[\w-]+|\b\w*_\w+\b|\b[a-z]+[A-Z]\w*\b/g;
  for (const match of text.matchAll(technical)) ranges.push([match.index, match.index + match[0].length]);
  for (const term of terms) {
    if (!term || !/[a-z]/i.test(term)) continue;
    const pattern = term.replace(/[.*+?^$(){}|[\]\\]/g, "\\$&");
    const exact = new RegExp("(?<![a-z0-9_])" + pattern + "(?![a-z0-9_])", "gi");
    for (const match of text.matchAll(exact)) ranges.push([match.index, match.index + match[0].length]);
  }
  return ranges.sort((a, b) => a[0] - b[0]);
}

async function check(text, terms) {
  const ranges = protectedRanges(text, terms);
  const issues = [];
  const lints = await linter.lint(text, { language: "markdown" });
  let range = 0;
  try {
    const locations = lints.map(lint => {
      const span = lint.span();
      const { start, end } = span;
      span.free();
      return { lint, start, end };
    });
    for (const { lint, start, end } of locations.sort((a, b) => a.start - b.start)) {
      while (ranges[range]?.[1] <= start) range++;
      if (ranges[range]?.[0] < end || text.slice(start, end) !== lint.get_problem_text()) continue;
      const fixes = lint.suggestions().map(suggestion => {
        const prefix = suggestion.kind() === SuggestionKind.InsertAfter ? text.slice(start, end) : "";
        const replacement = prefix + suggestion.get_replacement_text();
        suggestion.free();
        return replacement;
      });
      issues.push({ start, end, kind: lint.lint_kind(), message: lint.message(), fixes });
    }
  } finally {
    lints.forEach(lint => lint.free());
  }
  return issues;
}

async function run({ id, text, terms, dialect, words }) {
  try {
    await configure(dialect, words);
    self.postMessage({ id, issues: await check(text, terms) });
  } catch (error) {
    self.postMessage({ id, error: String(error) });
  }
}

// Never replace the WASM dictionary while another variant is being checked.
let queue = Promise.resolve();
self.onmessage = ({ data }) => {
  queue = queue.then(() => run(data));
};
