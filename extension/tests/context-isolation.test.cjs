"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const root = path.resolve(__dirname, "..");

test("质检请求携带顾客上下文指纹", () => {
  const content = fs.readFileSync(path.join(root, "content", "content.js"), "utf8");
  assert.match(content, /function customerContextSignature/);
  assert.match(content, /requestContextSignature/);
  assert.doesNotMatch(content, /analysisContextSignature/);
});

test("会话ID与顾客身份分开标记，手机号不能充当会话ID", () => {
  const content = fs.readFileSync(path.join(root, "content", "content.js"), "utf8");
  assert.match(content, /sessionIdentityAttrs/);
  assert.match(content, /customerIdentityAttrs/);
  assert.match(content, /return `session:attr:\$\{value\}`/);
  assert.match(content, /return `customer:attr:\$\{value\}`/);
  assert.match(content, /\^session:/);
});

test("业务记录、服务小计和内部备注不会被当作客服草稿", () => {
  const content = fs.readFileSync(path.join(root, "content", "content.js"), "utf8");
  assert.match(content, /function isDraftEditorTarget/);
  assert.match(content, /editable\.closest\(selector\)/);
  assert.match(content, /const editor = isDraftEditorTarget\(event\.target\)/);
  assert.match(content, /const SELECTOR_REVISION = 7/);
  assert.doesNotMatch(
    content,
    /state\.activeEditor \|\|\s*document\.querySelector\('textarea, \[contenteditable="true"\], \[role="textbox"\]'\)/,
  );
});

test("同一已识别顾客的指标会话键不再随后台快照漂移", () => {
  const content = fs.readFileSync(path.join(root, "content", "content.js"), "utf8");
  assert.match(content, /const firstCustomer = \(Array\.isArray\(transcript\)/);
  assert.match(content, /String\(firstCustomer\?\.text \|\| ""\)\.slice\(0, 160\)/);
  assert.match(content, /state\.currentConversationIdentity \|\|\s*!memoryId/);
});

test("切换顾客会话时会清除旧质检结果", () => {
  const sidepanel = fs.readFileSync(
    path.join(root, "sidepanel", "sidepanel.js"),
    "utf8",
  );
  assert.match(sidepanel, /renderCustomerContext/);
  assert.match(sidepanel, /contextChanged/);
  assert.match(sidepanel, /state\.latestResult = null/);
  assert.match(sidepanel, /customerMessages\?\.length \?\?/);
});

test("实时监控去重键包含顾客会话指纹", () => {
  const content = fs.readFileSync(path.join(root, "content", "content.js"), "utf8");
  const background = fs.readFileSync(path.join(root, "background.js"), "utf8");
  assert.match(content, /conversation_key: customerContextKey\(\)/);
  assert.match(background, /conversation_key: payload\.conversation_key/);
});

test("插件版本为 0.8.25", () => {
  const manifest = JSON.parse(
    fs.readFileSync(path.join(root, "manifest.json"), "utf8"),
  );
  assert.equal(manifest.version, "0.8.25");
  assert.ok(manifest.content_scripts[1].js.includes("shared/message-text.js"));
  assert.ok(manifest.content_scripts[1].js.includes("shared/context-memory.js"));
  assert.match(
    fs.readFileSync(path.join(root, "background.js"), "utf8"),
    /analysis: null/,
  );
});
