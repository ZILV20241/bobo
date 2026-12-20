"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const root = path.resolve(__dirname, "..");

test("侧边栏只保留纯质检监控，不再包含分析或建议回复界面", () => {
  const html = fs.readFileSync(path.join(root, "sidepanel/sidepanel.html"), "utf8");
  const js = fs.readFileSync(path.join(root, "sidepanel/sidepanel.js"), "utf8");
  assert.match(html, /质检证据 · 顾客消息只读/);
  assert.match(html, /发送前检查 · 草稿风险同步中台/);
  assert.match(js, /纯质检|质检监控/);
  assert.doesNotMatch(js, /QA_FRONTLINE_BRIEF/);
  assert.doesNotMatch(html, /今日客户之声|一线重点/);
  assert.match(js, /shared\/message-text\.js/);
  assert.match(js, /shared\/context-memory\.js/);
  assert.doesNotMatch(
    html,
    /suggestionCard|copyHandoff|nextActions|missingInfo|factsSection|建议回复|下一步/,
  );
  assert.doesNotMatch(
    js,
    /insertSuggestion|renderAnalysis|submitFeedback|buildHandoffSummary|suggestedReply/,
  );
});

test("后端纯质检模式不返回上下文分析、下一步或建议回复", () => {
  const background = fs.readFileSync(path.join(root, "background.js"), "utf8");
  const content = fs.readFileSync(path.join(root, "content/content.js"), "utf8");
  assert.match(background, /QC-only evaluator/);
  assert.match(background, /mode: "qc_only"/);
  assert.match(background, /analysis: null/);
  assert.match(background, /suggestion: ""/);
  assert.match(background, /\/api\/frontline\/brief/);
  assert.match(background, /profile: input\.profile/);
  assert.match(content, /conversationKey: currentStableConversationKey\(\)/);
  assert.match(content, /agentIdentity: detectAgentIdentity\(\)/);
  assert.match(content, /function collectPageProfile\(\)/);
  assert.match(content, /function detectConversationIdentity\(root\)/);
  assert.match(content, /identity: conversationIdentity/);
  assert.doesNotMatch(
    fs.readFileSync(path.join(root, "shared/context-memory.js"), "utf8"),
    /bestOverlap === 0 && snapshot\.length === 1/,
  );
  assert.match(content, /type: "adoption"/);
  assert.match(content, /similarity: Number\(similarity\.toFixed\(3\)\)/);
  assert.doesNotMatch(background, /需转人工/);
  const config = fs.readFileSync(path.join(root, "data/qa-config.js"), "utf8");
  assert.match(config, /redlinePatterns/);
});
