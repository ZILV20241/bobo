"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const root = path.resolve(__dirname, "..");

test("草稿停止输入并稳定后才会上报，不记录打字中间片段", () => {
  const content = fs.readFileSync(path.join(root, "content", "content.js"), "utf8");
  assert.match(content, /const DRAFT_REPORT_STABLE_MS = 4000/);
  assert.match(content, /clearTimeout\(state\.draftReportTimer\)/);
  assert.match(content, /readEditorText\(state\.activeEditor\)\.trim\(\) !== snapshotText/);
  assert.match(content, /DRAFT_REPORT_DEDUPE_MS = 10 \* 60 \* 1000/);
  assert.match(content, /state\.lastDraftReportKey/);
});
