"use strict";
const assert = require("node:assert/strict");
const { localReader } = require("../extension/content.js");

const lines = [];
let canceled = 0;
const synth = {
  getVoices: () => [
    { lang: "en-US", localService: false },
    { lang: "en-US", localService: true },
    { lang: "zh-CN", localService: true },
  ],
  speak: line => lines.push(line),
  cancel: () => { canceled++; },
};
class Line {
  constructor(text) { this.text = text; }
}
const reader = localReader(synth, Line);
let status;
const report = value => { status = value; };
reader.read("Hello. ".repeat(80), "en-US", 1.25, report);
assert.equal(lines[0].voice.localService, true);
assert.equal(lines[0].rate, 1.25);
lines[0].onend();
assert.equal(lines.length, 2);
reader.read("你好", "zh-CN", 0.75, report);
assert.equal(canceled, 1);
lines[1].onend();
lines[1].onerror();
assert.equal(lines.length, 3);
assert.equal(lines[2].lang, "zh-CN");
assert.equal(status, "朗读中");
reader.stop();
lines[2].onend();
assert.equal(status, "");
const practice = [
  { text: "你好", lang: "zh-CN", name: "译文" },
  { text: "Hello", lang: "en-US", name: "原文" },
];
reader.play(practice, 1, report, 2, 0);
for (const expected of ["你好", "Hello", "你好", "Hello"]) {
  assert.equal(lines.at(-1).text, expected);
  lines.at(-1).onend();
}
assert.equal(status, "训练完成 · 共 2 轮");
reader.play(practice, 1, report, 2, "auto");
const stale = lines.at(-1);
stale.onend();
assert.match(status, /请跟读/);
reader.pauseGap();
assert.match(status, /已暂停/);
reader.skip();
assert.equal(lines.at(-1).text, "Hello");
stale.onerror();
assert.match(status, /原文 · 朗读中/);
lines.at(-1).onend();
reader.stop();
reader.skip();
assert.equal(status, "");
const beforeMissing = lines.length;
synth.getVoices = () => [{ lang: "en-US", localService: false }];
reader.read("Private", "en-US", 1, report);
assert.match(status, /未找到/);
assert.equal(lines.length, beforeMissing);
console.log("Extension speech tests passed");
