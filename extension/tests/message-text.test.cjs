"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const {
  sanitizeMessageText,
  stripMediaPlayerText,
  isSystemGeneratedMessage,
} = require("../shared/message-text.js");

test("清除视频播放器可访问性文案并保留真实顾客文字", () => {
  const polluted =
    "已过期Video Player is loading.Play VideoLoaded: 100.00%This is a modal window." +
    "Beginning of dialog window.Escape will cancel and close the window.";
  assert.equal(stripMediaPlayerText(polluted), "已过期");
  assert.equal(sanitizeMessageText(polluted), "已过期");
});

test("只有播放器噪声时不会生成虚假的顾客消息", () => {
  assert.equal(
    sanitizeMessageText(
      "Play VideoLoaded: 100.00%This is a modal window.Beginning of dialog window.",
    ),
    "",
  );
});

test("普通英文聊天不会被播放器过滤规则误删", () => {
  const message = "The video player is loading slowly, please help.";
  assert.equal(sanitizeMessageText(message), message);
});

test("清除零宽字符和控制字符", () => {
  assert.equal(sanitizeMessageText("\ufeff您\u200b好\u0007，请稍等"), "您好，请稍等");
});

test("系统超时提醒、自动关单不会当成客服消息", () => {
  assert.equal(
    isSystemGeneratedMessage(
      "系统发送未响应超时提醒 系统 已经很久没有收到您的消息，请问您还在对话框前吗？如果您不在，系统将在两分钟后关闭对话！",
    ),
    true,
  );
  assert.equal(
    isSystemGeneratedMessage(
      "系统 由于长时间未收到您的消息，系统已主动关闭该对话。客户超时未响应，系统关闭对话",
    ),
    true,
  );
  assert.equal(
    isSystemGeneratedMessage("我在的哦，很高兴为您服务，请问遇到什么问题？"),
    false,
  );
  assert.equal(
    isSystemGeneratedMessage(
      "对话开始 12-17 小助手 您好，请问有什么可以帮助您？ 如果下列问题无法解决您想咨询的，辛苦您输入转人工哦 常见咨询",
    ),
    true,
  );
});

test("消息采集直接遍历可见文本节点，不再读取克隆节点", () => {
  const source = fs.readFileSync(
    path.join(__dirname, "..", "content", "content.js"),
    "utf8",
  );
  const start = source.indexOf("function messageElementText");
  const block = source.slice(start, source.indexOf("function hashText", start));
  assert.match(block, /createTreeWalker/);
  assert.match(block, /getClientRects\(\)\.length > 0/);
  assert.doesNotMatch(block, /cloneNode/);
  assert.match(block, /QAMessageText\?\.sanitizeMessageText/);
});
