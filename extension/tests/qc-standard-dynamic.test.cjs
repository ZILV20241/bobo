const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const config = require("../data/qa-config.js");
const { QAEngine } = require("../shared/qa-engine.js");

const root = path.resolve(__dirname, "..");

function standard(rules) {
  return {
    sheets: {
      服务能力: { rules },
      业务能力: { rules: [] },
      红线: { rules: [] },
    },
  };
}

function analyze(engine, text, overrides = {}) {
  return engine.analyze({
    text,
    platform: "qiyu",
    game: "chaoneng",
    previousMessages: [],
    previousReplies: [],
    manualState: {},
    ...overrides,
  });
}

test("中台禁用规则后插件本地命中立即移除", () => {
  const engine = new QAEngine(
    config,
    standard([
      { id: "服务能力-13", enabled: false, level: "C类/A类", item: "禁用词/极限词" },
      { id: "服务能力-14", enabled: true, level: "C类", item: "极限词" },
    ]),
  );
  const result = analyze(engine, "这个可以给您返利。");
  assert.equal(
    result.issues.some((issue) => issue.id === "forbidden:返利"),
    false,
  );
});

test("中台修改规则级别后插件结果与动作同步变化", () => {
  const engine = new QAEngine(config);
  assert.equal(
    analyze(engine, "这是目前最好的处理方式。").issues.find(
      (issue) => issue.id === "extreme:最好",
    )?.level,
    "C",
  );
  const changed = engine.setQcStandard(
    standard([
      {
        id: "服务能力-14",
        enabled: true,
        level: "B类",
        item: "禁用词/极限词",
      },
    ]),
    { revision: "rev-level-b" },
  );
  assert.equal(changed, true);
  const issue = analyze(engine, "这是目前最好的处理方式。").issues.find(
    (item) => item.id === "extreme:最好",
  );
  assert.equal(issue?.level, "B");
  assert.equal(issue?.action, "confirm");
  assert.equal(issue?.standard_revision, "rev-level-b");
});

test("语义模型问题同样受中台启停和级别约束", () => {
  const engine = new QAEngine(config);
  engine.setQcStandard(
    standard([
      { id: "服务能力-8", enabled: false, level: "C类/B类" },
      { id: "服务能力-15", enabled: true, level: "B类" },
    ]),
  );
  const governed = engine.applyStandardRules([
    {
      id: "semantic:empathy-missing:0",
      rule: "empathy-missing",
      name: "缺少有效安抚",
      level: "C",
      action: "suggest",
    },
    {
      id: "semantic:typo:1",
      rule: "typo",
      name: "错别字",
      level: "C",
      action: "suggest",
    },
  ]);
  assert.equal(governed.length, 1);
  assert.equal(governed[0].rule, "typo");
  assert.equal(governed[0].level, "B");
  assert.equal(governed[0].standard_rule_id, "服务能力-15");
});

test("插件具备标准热拉取、缓存和断开回退链路", () => {
  const background = fs.readFileSync(path.join(root, "background.js"), "utf8");
  const content = fs.readFileSync(path.join(root, "content/content.js"), "utf8");
  assert.match(background, /\/api\/extension\/qc-standard/);
  assert.match(background, /x-bpo-extension/);
  assert.match(background, /QC_STANDARD_STORAGE_KEY/);
  assert.match(background, /stale: true/);
  assert.match(background, /QA_QC_STANDARD_GET/);
  assert.match(content, /QC_STANDARD_REFRESH_MS = 20 \* 1000/);
  assert.match(content, /engine\.setQcStandard/);
  assert.match(content, /setInterval\(\(\) =>/);
});
