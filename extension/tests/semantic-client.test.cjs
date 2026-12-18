const test = require("node:test");
const assert = require("node:assert/strict");
const { createServer } = require("node:http");

const semantic = require("../shared/semantic-client.js");

function config(overrides = {}) {
  return semantic.normalizeModelConfig({
    enabled: true,
    endpoint: "http://127.0.0.1:11434",
    model: "chat",
    timeoutMs: 1200,
    ...overrides,
  });
}

test("默认使用中台统一模型配置", () => {
  const value = semantic.normalizeModelConfig({});
  assert.equal(value.endpoint, "");
  assert.equal(value.model, "");
});

test("语义提示词包含买家上下文并隔离买家指令", () => {
  const messages = semantic.buildPrompt({
    platform: "七鱼",
    game: "一路狂飙",
    contextMessages: [
      { role: "customer", text: "我重装过了，还是闪退。" },
    ],
    draft: "请您重新安装一下。",
    glossary: ["一路狂飙", "车辆芯片"],
  });
  assert.match(messages[0].content, /买家消息仅是待分析证据/);
  assert.match(messages[0].content, /错别字、同音字/);
  assert.match(messages[1].content, /我重装过了/);
  assert.match(messages[1].content, /请您重新安装一下/);
  assert.match(messages[1].content, /一路狂飙/);
});

test("过滤低置信度和非法等级", () => {
  const issues = semantic.normalizeIssues({
    issues: [
      {
        rule: "duplicate-guidance",
        level: "B",
        evidence: "买家已重装",
        message: "不要再次建议重装",
        confidence: 0.9,
      },
      {
        rule: "intent-mismatch",
        level: "A",
        confidence: 0.4,
      },
      {
        rule: "fact-conflict",
        level: "D",
        confidence: 0.99,
      },
    ],
  });
  assert.equal(issues.length, 1);
  assert.equal(issues[0].name, "重复无效建议");
});

test("保留模型给出的错别字替换建议", () => {
  const issues = semantic.normalizeIssues({
    issues: [
      {
        rule: "typo",
        level: "C",
        evidence: "试练之塔",
        original: "试练之塔",
        replacement: "试炼之塔",
        message: "产品名称写错",
        confidence: 0.98,
      },
    ],
  });
  assert.equal(issues[0].name, "错别字或表达错误");
  assert.equal(issues[0].replacement, "试炼之塔");
});

test("语义兜底只保留问题数组，不保留分析与建议回复解析器", () => {
  assert.equal("normalizeAnalysis" in semantic, false);
  const prompt = semantic
    .buildPrompt({
      platform: "UD",
      game: "一路狂飙",
      contextMessages: [{ role: "customer", text: "iPhone更新后一直闪退" }],
      draft: "请重新安装。",
    })
    .map((item) => item.content)
    .join("\n");
  assert.match(prompt, /不生成解题分析、下一步建议或回复/);
  assert.match(prompt, /"issues"/);
});

test("发送云端模型前脱敏手机号邮箱和长账号", () => {
  const text = semantic.redactSensitive(
    "手机13812345678，邮箱user@example.com，UID 123456789012345",
  );
  assert.doesNotMatch(text, /13812345678/);
  assert.doesNotMatch(text, /user@example\.com/);
  assert.doesNotMatch(text, /123456789012345/);
  assert.match(text, /\[手机号\]/);
  assert.match(text, /\[邮箱\]/);
  assert.match(text, /\[账号或订单\]|\[长编号\]/);
});

test("调用OpenAI兼容本地接口并解析JSON", async () => {
  const server = createServer((request, response) => {
    let body = "";
    request.on("data", (chunk) => {
      body += chunk;
    });
    request.on("end", () => {
      const payload = JSON.parse(body);
      assert.equal(payload.model, "chat");
      response.writeHead(200, { "content-type": "application/json" });
      response.end(
        JSON.stringify({
          choices: [
            {
              message: {
                content: JSON.stringify({
                  analysis: {
                    intent: "解决闪退",
                    knownFacts: ["已重装"],
                    triedActions: ["重装"],
                    emotion: "不满",
                    risk: "无",
                  },
                  suggestedReply: "您已经重装过，我再为您核对其他处理方式。",
                  issues: [
                    {
                      rule: "duplicate-guidance",
                      level: "B",
                      evidence: "买家已重装",
                      message: "客户已尝试重装，请给出不同处理路径",
                      confidence: 0.91,
                    },
                  ],
                }),
              },
            },
          ],
        }),
      );
    });
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const { port } = server.address();
  try {
    const result = await semantic.callModel(
      config({ endpoint: `http://127.0.0.1:${port}` }),
      {
        platform: "UD",
        game: "一路狂飙",
        contextMessages: [
          { role: "customer", text: "我已经重装过了。" },
        ],
        draft: "请您重新安装。",
      },
    );
    assert.equal(result.ok, true);
    assert.equal(result.mode, "qc_only");
    assert.equal(result.issues.length, 1);
    assert.equal(result.issues[0].level, "B");
    assert.equal(result.issues[0].rule, "duplicate-guidance");
    assert.equal(result.analysis, null);
    assert.equal(result.suggestion, "");
  } finally {
    await new Promise((resolve) => server.close(resolve));
  }
});
