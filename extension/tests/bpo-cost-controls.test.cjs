const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");

const root = path.resolve(__dirname, "..");

test("中台模式不受独立模型开关阻断", () => {
  const source = fs.readFileSync(path.join(root, "content/content.js"), "utf8");
  assert.match(source, /!useBpo && !state\.modelConfig/);
});

test("草稿分析有防抖和短期缓存", () => {
  const source = fs.readFileSync(path.join(root, "content/content.js"), "utf8");
  assert.match(source, /SEMANTIC_DEBOUNCE_MS = 3000/);
  assert.match(source, /semanticCache: new Map\(\)/);
  assert.match(source, /SEMANTIC_CACHE_TTL_MS = 5 \* 60 \* 1000/);
});

test("中台分析只调用一次结构化分析接口", () => {
  const source = fs.readFileSync(path.join(root, "background.js"), "utf8");
  const block = source.slice(
    source.indexOf('message?.type === "QA_BPO_ANALYZE"'),
    source.indexOf('message?.type === "QA_MONITOR_EVENT"'),
  );
  assert.match(block, /callBpo\(\s*"\/api\/copilot\/analyze"/);
  assert.doesNotMatch(block, /callBpo\("\/api\/reply"/);
});

test("实时播报只由已发送消息触发，草稿分析不再上报", () => {
  const content = fs.readFileSync(path.join(root, "content/content.js"), "utf8");
  const renderBlock = content.slice(
    content.indexOf("function renderResult"),
    content.indexOf("function renderEmpty", content.indexOf("function renderResult")),
  );
  assert.doesNotMatch(renderBlock, /queueRealtimeMonitor/);
  assert.doesNotMatch(content, /queueRealtimeMonitor/);
  assert.match(content, /message_state: "sent"/);
  assert.match(content, /enqueueSentMessageChecks\(sentAgentMessages/);
  assert.match(content, /await reportSentMessage\(message\.text, history, snapshot\)/);
});

test("实时播报按会话、已发送内容和问题去重，重复话术可逐条计数", () => {
  const source = fs.readFileSync(path.join(root, "background.js"), "utf8");
  const start = source.indexOf("function monitorEventId");
  const block = source.slice(start, source.indexOf("chrome.runtime.onMessage", start));
  assert.match(block, /issueSignature/);
  assert.match(block, /issues: issueSignature/);
  assert.match(block, /message_state: payload\.message_state \|\| "sent"/);
  assert.match(block, /sent_occurrence: Number\(payload\.sent_occurrence \|\| 1\)/);
  assert.match(block, /sent_text: String\(payload\.draft/);
  assert.match(source, /MONITOR_DEDUPE_MS = 10 \* 60 \* 1000/);
});
