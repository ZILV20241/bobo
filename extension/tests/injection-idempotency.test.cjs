"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const root = path.resolve(__dirname, "..");

test("重复执行配置脚本不会因顶层常量重复声明而中断注入", () => {
  const code = fs.readFileSync(
    path.join(root, "data", "qa-config.js"),
    "utf8",
  );
  const context = vm.createContext({});
  assert.doesNotThrow(() => vm.runInContext(code, context));
  const firstVersion = vm.runInContext("globalThis.QA_CONFIG.version", context);
  assert.doesNotThrow(() => vm.runInContext(code, context));
  assert.equal(
    vm.runInContext("globalThis.QA_CONFIG.version", context),
    firstVersion,
  );
});

test("后台注入前检查插件是否已经加载，避免二次执行", () => {
  const background = fs.readFileSync(
    path.join(root, "background.js"),
    "utf8",
  );
  assert.match(background, /async function tabAlreadyInjected\(tabId\)/);
  assert.match(background, /__QA_ASSISTANT_LOADED__/);
  assert.match(background, /if \(await tabAlreadyInjected\(tabId\)\)/);
});

test("内容脚本处理更新消息时会明确回应，侧边栏不会误判未加载", () => {
  const content = fs.readFileSync(
    path.join(root, "content", "content.js"),
    "utf8",
  );
  assert.match(
    content,
    /message\?\.type === "QA_CONFIG_UPDATE"[\s\S]{0,260}sendResponse\(\{ ok: true \}\)[\s\S]{0,180}return true;/,
  );
});

test("UD 纯图片顾客消息不会被文字为空的条件丢弃", () => {
  const content = fs.readFileSync(
    path.join(root, "content", "content.js"),
    "utf8",
  );
  assert.match(
    content,
    /const images = role === "customer" \? messageImageUrls\(node\) : \[\];[\s\S]{0,160}if \(!text && !images\.length\)/,
  );
});

test("草稿阶段调用守卫时明确禁止写入已发送质检事件", () => {
  const background = fs.readFileSync(
    path.join(root, "background.js"),
    "utf8",
  );
  assert.match(
    background,
    /callBpo\("\/api\/guard\/check",\s*\{\s*\/\/[\s\S]{0,220}persist: false/,
  );
});

test("中台分析预留足够超时并在空草稿时跳过守卫请求", () => {
  const background = fs.readFileSync(
    path.join(root, "background.js"),
    "utf8",
  );
  assert.match(
    background,
    /callBpo\(\s*"\/api\/copilot\/analyze",\s*\{[\s\S]{0,500}\},\s*60000,\s*\)/,
  );
  assert.match(
    background,
    /if \(String\(input\.draft \|\| ""\)\.trim\(\)\) \{\s*try \{\s*guard = await callBpo\("\/api\/guard\/check"/,
  );
});

test("草稿质检事件单独上报，不混入已发送播报", () => {
  const content = fs.readFileSync(
    path.join(root, "content", "content.js"),
    "utf8",
  );
  const background = fs.readFileSync(
    path.join(root, "background.js"),
    "utf8",
  );
  assert.match(content, /function reportDraftQc\(/);
  assert.match(content, /type: "QA_DRAFT_QC_EVENT"/);
  assert.match(background, /message\?\.type === "QA_DRAFT_QC_EVENT"/);
  assert.match(background, /\/api\/monitor\/draft-events/);
});
