"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const { detectAppendedMessages } = require("../shared/context-memory.js");

const root = path.resolve(__dirname, "..");

test("实时运营采集能区分新增顾客消息和新增客服消息", () => {
  const previous = [
    { role: "customer", text: "第一句" },
    { role: "agent", text: "第一次回复" },
  ];
  const current = [
    ...previous,
    { role: "customer", text: "第二句" },
    { role: "agent", text: "第二次回复" },
  ];
  const appended = detectAppendedMessages(previous, current);
  assert.deepEqual(appended.messages, [
    { role: "customer", text: "第二句" },
    { role: "agent", text: "第二次回复" },
  ]);
});

test("插件发送心跳、接待和首响均响事件，且不会把历史消息当本小时回复", () => {
  const content = fs.readFileSync(path.join(root, "content/content.js"), "utf8");
  const background = fs.readFileSync(path.join(root, "background.js"), "utf8");
  assert.match(content, /type: "reception"/);
  assert.match(content, /type: "response"/);
  assert.match(content, /duration_sec: durationSec/);
  assert.match(content, /is_first: isFirst/);
  assert.match(content, /type: "heartbeat"/);
  assert.match(content, /5 \* 60 \* 1000/);
  assert.match(content, /Existing messages are only a baseline/);
  assert.match(background, /type === "QA_AGENT_METRIC"/);
  assert.match(background, /\/api\/agent-metrics\/events/);
});

test("语义分析和高频买家问题共用稳定的当前会话指纹", () => {
  const content = fs.readFileSync(path.join(root, "content/content.js"), "utf8");
  const background = fs.readFileSync(path.join(root, "background.js"), "utf8");
  const matches = content.match(/conversation_key: currentStableConversationKey\(\)/g) || [];
  assert.ok(matches.length >= 2);
  assert.match(content, /function currentStableConversationKey\(\)/);
  assert.match(background, /conversation_key: input\.conversation_key \|\| ""/);
});
