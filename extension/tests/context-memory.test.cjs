"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");

const {
  ConversationMemory,
  normalizeRole,
  normalizeMessages,
  detectAppendedAgentMessages,
} = require("../shared/context-memory.js");

test("有明确会话ID时 DOM 只保留最近一条仍保留此前顾客诉求", () => {
  const memory = new ConversationMemory();
  const sessionIdentity = "session:ud:chat-memory-test";
  memory.observe([
    { role: "customer", text: "今天更新完，卡的动不了啊~光哥" },
  ], { now: 1000, identity: sessionIdentity });
  memory.observe([
    { role: "customer", text: "今天更新完，卡的动不了啊~光哥" },
    { role: "agent", text: "在的宝子" },
    { role: "agent", text: "您这边尝试清理下缓存试试呢" },
    { role: "customer", text: "试过了" },
  ], { now: 2000, identity: sessionIdentity });
  const result = memory.observe(
    [{ role: "customer", text: "嗯嗯" }],
    { now: 3000, identity: sessionIdentity },
  );
  assert.equal(result.isNew, false);
  assert.deepEqual(
    result.messages.map((item) => item.text),
    [
      "今天更新完，卡的动不了啊~光哥",
      "在的宝子",
      "您这边尝试清理下缓存试试呢",
      "试过了",
      "嗯嗯",
    ],
  );
});

test("切换客服窗口后即使新玩家只发一句也不会并入上一玩家", () => {
  const memory = new ConversationMemory();
  const first = memory.observe(
    [
      { role: "customer", text: "每日签到有问题" },
      { role: "customer", text: "12-14文件损坏" },
    ],
    { now: 1000, identity: "玩家A(1797108198837)" },
  );
  const second = memory.observe(
    [{ role: "customer", text: "可以绑定身份证吗" }],
    { now: 2000, identity: "玩家B(1797261486286)" },
  );
  assert.notEqual(second.id, first.id);
  assert.deepEqual(second.messages, [
    { role: "customer", text: "可以绑定身份证吗" },
  ]);
});

test("无法识别会话身份时宁可不续接，也不跨玩家污染", () => {
  const memory = new ConversationMemory();
  memory.observe(
    [{ role: "customer", text: "上一个玩家的问题" }],
    { now: 1000, identity: "玩家A" },
  );
  const result = memory.observe(
    [{ role: "customer", text: "可以绑定身份证吗" }],
    { now: 2000, identity: "" },
  );
  assert.deepEqual(result.messages, [
    { role: "customer", text: "可以绑定身份证吗" },
  ]);

  const secondAnonymous = memory.observe(
    [{ role: "customer", text: "另一个匿名窗口的问题" }],
    { now: 3000, identity: "" },
  );
  assert.notEqual(secondAnonymous.id, result.id);
  assert.deepEqual(secondAnonymous.messages, [
    { role: "customer", text: "另一个匿名窗口的问题" },
  ]);
});

test("有明确会话ID时虚拟化快照可以恢复同一场会话", () => {
  const memory = new ConversationMemory();
  const playerA = memory.observe(
    [{ role: "customer", text: "玩家A：登录后闪退" }],
    { now: 1000, identity: "session:ud:chat-A" },
  );
  const playerB = memory.observe(
    [{ role: "customer", text: "玩家B：礼包未到账" }],
    { now: 2000, identity: "session:ud:chat-B" },
  );
  const playerAAgain = memory.observe(
    [{ role: "customer", text: "补充：安卓 14" }],
    { now: 3000, identity: "session:ud:chat-A" },
  );
  assert.notEqual(playerA.id, playerB.id);
  assert.equal(playerAAgain.id, playerA.id);
  assert.deepEqual(
    playerAAgain.messages.map((item) => item.text),
    ["玩家A：登录后闪退", "补充：安卓 14"],
  );
  assert.ok(!playerAAgain.messages.some((item) => item.text.includes("玩家B")));

  const playerBAgain = memory.observe(
    [{ role: "customer", text: "补充：订单号 123" }],
    { now: 4000, identity: "session:ud:chat-B" },
  );
  assert.equal(playerBAgain.id, playerB.id);
  assert.deepEqual(
    playerBAgain.messages.map((item) => item.text),
    ["玩家B：礼包未到账", "补充：订单号 123"],
  );
});

test("同一玩家没有重叠消息时新进线不会继承旧会话", () => {
  const memory = new ConversationMemory();
  const first = memory.observe(
    [
      { role: "customer", text: "12月2日旧活动的问题" },
      { role: "agent", text: "旧活动已经结束" },
    ],
    { now: 1000, identity: "customer:玩家A(1797108198837)" },
  );
  const second = memory.observe(
    [
      { role: "customer", text: "12月16日新的账号登录问题" },
      { role: "agent", text: "请尝试重新登录" },
    ],
    { now: 2000, identity: "customer:玩家A(1797108198837)" },
  );
  assert.notEqual(second.id, first.id);
  assert.deepEqual(
    second.messages.map((item) => item.text),
    ["12月16日新的账号登录问题", "请尝试重新登录"],
  );
});

test("同一玩家新会话只重复通用问候时也不会接回旧历史", () => {
  const memory = new ConversationMemory();
  const first = memory.observe(
    [
      { role: "customer", text: "你好" },
      { role: "agent", text: "您好，请问有什么可以帮您" },
    ],
    { now: 1000, identity: "customer:玩家A(1797108198837)" },
  );
  const second = memory.observe(
    [{ role: "customer", text: "你好" }],
    { now: 2000, identity: "customer:玩家A(1797108198837)" },
  );
  assert.notEqual(second.id, first.id);
  assert.deepEqual(second.messages, [{ role: "customer", text: "你好" }]);
});

test("即使页面误复用同一个会话ID，超过八小时也不会带入旧日期消息", () => {
  const memory = new ConversationMemory();
  const first = memory.observe(
    [{ role: "customer", text: "12月2日旧活动问题" }],
    { now: 1_000, identity: "session:ud:stale-page-id" },
  );
  const nextDay = memory.observe(
    [{ role: "customer", text: "12月16日新问题" }],
    {
      now: 14 * 24 * 60 * 60 * 1000,
      identity: "session:ud:stale-page-id",
    },
  );
  assert.notEqual(nextDay.id, first.id);
  assert.deepEqual(nextDay.messages, [
    { role: "customer", text: "12月16日新问题" },
  ]);
});

test("切换到无重叠的新会话时不会带入上一会话历史", () => {
  const memory = new ConversationMemory();
  const first = memory.observe(
    [
      { role: "customer", text: "我要投诉你们" },
      { role: "agent", text: "非常抱歉给您带来不便" },
    ],
    { now: 1000 },
  );
  const second = memory.observe(
    [
      { role: "customer", text: "我一开始是在小程序玩的，现在申请转APP了" },
      { role: "customer", text: "小程序和APP都进不去" },
    ],
    { now: 2000 },
  );
  assert.notEqual(second.id, first.id);
  assert.equal(second.messages.length, 2);
  assert.ok(second.messages.every((item) => !item.text.includes("投诉")));
});

test("页面根节点更换并明确 forceNew 时开启新会话", () => {
  const memory = new ConversationMemory();
  const first = memory.observe([{ role: "customer", text: "你好" }], { now: 1000 });
  const second = memory.observe([{ role: "customer", text: "你好" }], {
    now: 2000,
    forceNew: true,
  });
  assert.notEqual(second.id, first.id);
});

test("消息规范化会丢弃播放器噪声和未知角色", () => {
  const normalized = normalizeMessages([
    {
      role: "customer",
      text: "兑换码已过期Video Player is loading.Play VideoLoaded: 100.00%",
    },
    { role: "system", text: "系统消息" },
    { role: "客服", text: "  " },
  ]);
  assert.deepEqual(normalized, [{ role: "customer", text: "兑换码已过期" }]);
  assert.equal(normalizeRole("玩家"), "customer");
  assert.equal(normalizeRole("坐席"), "agent");
  assert.equal(normalizeRole("system"), "");
});

test("纯图片顾客消息会保留，不会被空文字检查丢弃", () => {
  const image = { url: "data:image/png;base64,AA==", url_hash: "img-1" };
  const normalized = normalizeMessages([
    { role: "customer", text: "", images: [image] },
    { role: "agent", text: "", images: [image] },
  ]);
  assert.deepEqual(normalized, [
    { role: "customer", text: "", images: [image] },
  ]);
});

test("系统自动消息不会进入客服历史或被识别为已发送回复", () => {
  const normalized = normalizeMessages([
    { role: "customer", text: "还在吗" },
    { role: "agent", text: "我在的哦，很高兴为您服务。" },
    {
      role: "agent",
      text: "系统发送未响应超时提醒 系统 已经很久没有收到您的消息，系统将在两分钟后关闭对话！",
    },
    {
      role: "agent",
      text: "系统 由于长时间未收到您的消息，系统已主动关闭该对话。客户超时未响应，系统关闭对话",
    },
  ]);
  assert.deepEqual(
    normalized.map((item) => item.text),
    ["还在吗", "我在的哦，很高兴为您服务。"],
  );
});

test("会话记忆只保留配置范围内的最近消息", () => {
  const memory = new ConversationMemory({ maxMessages: 8 });
  const transcript = [];
  for (let index = 1; index <= 12; index += 1) {
    transcript.push(
      { role: "customer", text: `问题${index}` },
      { role: "agent", text: `回复${index}` },
    );
    memory.observe(transcript, { now: 1000 + index });
  }
  const messages = memory.active().messages;
  assert.equal(messages.length, 8);
  assert.equal(messages[0].text, "问题9");
  assert.equal(messages.at(-1).text, "回复12");
});

test("只把顾客消息后新出现的客服消息识别为已发送", () => {
  const previous = [
    { role: "customer", text: "今天更新完卡的动不了" },
    { role: "agent", text: "您清理一下缓存试试" },
    { role: "customer", text: "试过了还是卡" },
  ];
  const current = [
    ...previous,
    { role: "agent", text: "请您耐心等待处理结果" },
  ];
  const appended = detectAppendedAgentMessages(previous, current);
  assert.equal(appended.overlap, 3);
  assert.deepEqual(appended.messages, [
    { role: "agent", text: "请您耐心等待处理结果" },
  ]);
});

test("连续发送两条完全相同的重复话术也能逐条识别", () => {
  const first = [
    { role: "customer", text: "什么时候到账" },
    { role: "agent", text: "请您耐心等待处理结果" },
  ];
  const second = [
    ...first,
    { role: "agent", text: "请您耐心等待处理结果" },
  ];
  const appended = detectAppendedAgentMessages(first, second);
  assert.equal(appended.messages.length, 1);
  assert.equal(appended.messages[0].text, "请您耐心等待处理结果");
  assert.deepEqual(normalizeMessages(second).slice(-2), [
    { role: "agent", text: "请您耐心等待处理结果" },
    { role: "agent", text: "请您耐心等待处理结果" },
  ]);
});

test("滚动窗口达到上限后仍能识别窗口末尾新发送的消息", () => {
  const previous = Array.from({ length: 8 }, (_, index) => ({
    role: index % 2 ? "agent" : "customer",
    text: `消息${index}`,
  }));
  const shifted = [
    ...previous.slice(1),
    { role: "agent", text: "新发送的问题回复" },
  ];
  const appended = detectAppendedAgentMessages(previous, shifted);
  assert.equal(appended.overlap, 7);
  assert.deepEqual(appended.messages, [
    { role: "agent", text: "新发送的问题回复" },
  ]);
});
