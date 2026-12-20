const test = require("node:test");
const assert = require("node:assert/strict");

const config = require("../data/qa-config.js");
const { QAEngine, normalizeText } = require("../shared/qa-engine.js");

const engine = new QAEngine(config);

function analyze(text, overrides = {}) {
  return engine.analyze({
    text,
    platform: "qiyu",
    game: "auto",
    previousMessages: [],
    previousReplies: [],
    manualState: {},
    ...overrides,
  });
}

function issueIds(result) {
  return result.issues.map((issue) => issue.id);
}

test("A级禁用词会被拦截", () => {
  const result = analyze("这个可以给您返利。");
  assert.equal(result.action, "block");
  assert.ok(issueIds(result).includes("forbidden:返利"));
});

test("七鱼外部链接会被拦截，工单链接豁免", () => {
  const blocked = analyze("请打开 https://example.com/help 查看。");
  assert.ok(issueIds(blocked).includes("qiyu:external-link"));

  const allowed = analyze("工单链接：https://support.example.com/ticket/123");
  assert.ok(!issueIds(allowed).includes("qiyu:external-link"));
});

test("UD不受七鱼链接限制", () => {
  const result = analyze("请打开 https://example.com/help 查看。", {
    platform: "ud",
  });
  assert.ok(!issueIds(result).includes("qiyu:external-link"));
});

test("极限词返回C类建议", () => {
  const result = analyze("这是目前最好的处理方式。");
  const issue = result.issues.find((item) => item.id === "extreme:最好");
  assert.equal(issue?.level, "C");
  assert.equal(issue?.action, "suggest");
});

test("产品术语错写可给出一键替换建议", () => {
  const result = analyze("您可以从试练之塔进入。", { game: "chaoneng" });
  const issue = result.issues.find((item) => item.id.includes("typo:chaoneng"));
  assert.equal(issue?.replacement, "试炼之塔");
});

test("用户表达不满且回复无安抚时提醒", () => {
  const result = analyze("我们会继续核实。", {
    previousMessages: [{ role: "customer", text: "你们这个处理让我很失望。" }],
  });
  assert.ok(issueIds(result).includes("empathy:missing"));
});

test("回复已有有效安抚时不重复提醒", () => {
  const result = analyze("非常抱歉给您带来不便，我们会继续核实。", {
    previousMessages: [{ role: "customer", text: "你们这个处理让我很失望。" }],
  });
  assert.ok(!issueIds(result).includes("empathy:missing"));
});

test("未成年人风险场景缺少合规立场时拦截", () => {
  const result = analyze("可以的。", {
    previousMessages: [{ role: "customer", text: "我是未成年，可以充值吗？" }],
  });
  assert.ok(issueIds(result).includes("risk:minor-recharge"));
  assert.equal(result.action, "block");
});

test("风险场景已有官方立场时不误报", () => {
  const result = analyze("未成年人充值需要按官方流程核验，请联系家长并按风险提示处理。", {
    previousMessages: [{ role: "customer", text: "我是未成年，可以充值吗？" }],
  });
  assert.ok(!issueIds(result).includes("risk:minor-recharge"));
});

test("投诉场景提醒确认内部报备", () => {
  const result = analyze("这个问题会继续处理。", {
    previousMessages: [{ role: "customer", text: "我要投诉你们。" }],
  });
  assert.ok(issueIds(result).includes("complaint:report"));

  const reported = analyze("这个问题会继续处理。", {
    previousMessages: [{ role: "customer", text: "我要投诉你们。" }],
    manualState: { reportCompleted: true },
  });
  assert.ok(!issueIds(reported).includes("complaint:report"));
});

test("重复话术按次数升级", () => {
  const firstRepeat = analyze("请您耐心等待处理结果。", {
    previousReplies: ["请您耐心等待处理结果！"],
  });
  assert.ok(issueIds(firstRepeat).includes("repeat:once"));

  const multipleRepeat = analyze("请您耐心等待处理结果。", {
    previousReplies: [
      "请您耐心等待处理结果！",
      "请您耐心等待处理结果。",
    ],
  });
  assert.ok(issueIds(multipleRepeat).includes("repeat:multiple"));
});

test("自动识别两款游戏", () => {
  const chaoneng = analyze("您的幻兽目前可以觉醒。");
  assert.equal(chaoneng.game.gameId, "chaoneng");

  const yilu = analyze("请在车辆芯片界面查看属性。");
  assert.equal(yilu.game.gameId, "yilu");
});

test("保底仅在明确配置的爆炒场景触发", () => {
  const normal = analyze("这个卡池有保底机制。", { game: "chaoneng" });
  assert.ok(!issueIds(normal).includes("forbidden:保底"));

  const baochao = analyze("这个卡池有保底机制。", { context: "baochao" });
  assert.ok(issueIds(baochao).includes("forbidden:保底"));
});

test("远程协助场景允许索要QQ号", () => {
  const allowed = analyze("可以加QQ号，我远程协助您处理。");
  assert.ok(!issueIds(allowed).includes("forbidden:加QQ"));
});

test("重复标点不会导致重复话术误判", () => {
  assert.equal(
    normalizeText("请稍等！！！"),
    normalizeText("请稍等。"),
  );
});

test("对客不使用车手或少侠作为统一称呼", () => {
  const driver = analyze("车手您好，这边帮您核实。");
  const swordsman = analyze("少侠您好，这边帮您核实。");
  assert.ok(issueIds(driver).includes("attitude:车手"));
  assert.ok(issueIds(swordsman).includes("attitude:少侠"));
  assert.equal(driver.issues.find((item) => item.id === "attitude:车手")?.level, "C");
});

test("客服历史消息和草稿中出现风险词，不会当作顾客风险", () => {
  const result = analyze("请您不要投诉，我们会按未成年人保护要求处理。", {
    previousMessages: [
      { role: "customer", text: "APP和小程序都无法登录。" },
      { role: "agent", text: "先前已说明投诉渠道和未成年人退款流程。" },
    ],
  });
  assert.ok(!issueIds(result).some((id) => id.startsWith("risk:")));
  assert.ok(!issueIds(result).includes("complaint:report"));
});

test("顾客否定未成年或投诉意图时不会触发风险", () => {
  const minor = analyze("好的，我继续帮您核实。", {
    previousMessages: [
      { role: "customer", text: "我不是未成年，也没有小孩充值，请别乱说。" },
    ],
  });
  assert.ok(!issueIds(minor).includes("risk:minor-recharge"));

  const complaint = analyze("好的，我继续帮您核实。", {
    previousMessages: [
      { role: "customer", text: "我不是要投诉你们，只是问下怎么处理。" },
    ],
  });
  assert.ok(!issueIds(complaint).includes("complaint:report"));

  const thirdParty = analyze("好的，我继续帮您核实。", {
    previousMessages: [
      { role: "customer", text: "我朋友说可以投诉你们，但我只是问一下规则。" },
    ],
  });
  assert.ok(!issueIds(thirdParty).includes("complaint:report"));
});

test("顾客举报游戏内违规玩家属于玩法反馈，不当作投诉公司", () => {
  const result = analyze("好的，我继续帮您核实。", {
    previousMessages: [
      { role: "customer", text: "我要举报一个外挂玩家，他在竞技场开挂。" },
    ],
  });
  assert.ok(!issueIds(result).includes("complaint:report"));
});

test("顾客真实陈述未成年充值风险时仍会拦截", () => {
  const result = analyze("好的，我帮您看看。", {
    previousMessages: [
      { role: "customer", text: "孩子偷偷用我的手机充值了，能退款吗？" },
    ],
  });
  assert.ok(issueIds(result).includes("risk:minor-recharge"));
  assert.equal(result.action, "block");
});

test("转端截图中的正常客户历史不会误报未成年和投诉风险", () => {
  const result = analyze("辛苦提供下之前提交转端申请时填写的邮箱", {
    previousMessages: [
      {
        role: "customer",
        text: "我一开始是在小程序玩的，现在我已经申请转APP了，小程序和APP都玩不了。",
      },
      { role: "agent", text: "在的哦大大，稍等我看一下您的问题哦" },
      {
        role: "customer",
        text: "抖音小程序数据被清除了，但APP上还没有我的数据，昨天晚上到现在都登录不了。",
      },
      { role: "agent", text: "两个渠道都截图我看下哦 大大~" },
    ],
  });
  assert.ok(!issueIds(result).some((id) => id.startsWith("risk:")));
  assert.ok(!issueIds(result).includes("complaint:report"));
});

test("安慰鼓励中的肯定和一定不当作极限词", () => {
  const result = analyze("您别担心呀，您心里肯定不好受，以后一定会好起来的。", {
    previousMessages: [{ role: "customer", text: "我真的很失望。" }],
  });
  assert.ok(!issueIds(result).includes("extreme:肯定"));
  assert.ok(!issueIds(result).includes("extreme:一定"));

  const absoluteClaim = analyze("这是绝对没问题的。");
  assert.ok(issueIds(absoluteClaim).includes("extreme:绝对"));
});

test("明确致歉和理解心情时不再判无安抚", () => {
  const result = analyze("非常抱歉给您带来困扰，这边理解您的心情，马上帮您核实。", {
    previousMessages: [
      { role: "customer", text: "我很生气，这个充值一直没有到账。" },
    ],
  });
  assert.ok(!issueIds(result).includes("empathy:missing"));
});

test("安抚语境中的肯定和可惜不当作极限词或无安抚", () => {
  const result = analyze(
    "看到您在游戏里有不好的感受，我就知道您肯定遇到了让人无奈的情况，好好的游玩兴致被影响，我心里也特别愧疚。",
    {
      previousMessages: [{ role: "customer", text: "这游戏真的很垃圾。" }],
    },
  );
  assert.ok(!issueIds(result).includes("extreme:肯定"));
  assert.ok(!issueIds(result).includes("empathy:missing"));

  const gentle = analyze(
    "账号也是您花费了心血和精力的，如果放弃也是比较可惜的，希望您可以再多多游玩呢。",
    {
      previousMessages: [{ role: "customer", text: "垃圾游戏，不想玩了。" }],
    },
  );
  assert.ok(!issueIds(gentle).includes("empathy:missing"));
});
